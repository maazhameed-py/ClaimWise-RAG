import asyncio
import re

import httpx
from claimwise_common import get_logger, request_id
from claimwise_common.chunk import ChunkPayload
from prometheus_client import Histogram
from pydantic import ValidationError
from qdrant_client import AsyncQdrantClient, models
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)


class RetryableStatus(Exception):
    """A dependency answered 429 or 5xx."""


class Chunk(ChunkPayload):
    score: float


upstream_retry = retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential_jitter(multiplier=0.2, max=1),
    retry=retry_if_exception_type((httpx.TransportError, RetryableStatus)),
    reraise=True,
)

TOP_SCORE = Histogram(
    "retrieval_top_score",
    "Best similarity score per query",
    buckets=(0.3, 0.4, 0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.9, 1),
)
HITS = Histogram("retrieval_hits", "Chunks retrieved per query", buckets=(0, 1, 3, 5, 10, 20))

# Values must match the `policy_type` payload written at ingestion.
_POLICY_TYPES = {
    "motor": r"motor|car|vehicle|motorcycle",
    "home": r"home|house|household",
    "travel": r"travel|trip|flight|journey",
    "personal_accident": r"personal accident",
}


def detect_policy_types(question: str) -> list[str]:
    return [
        name
        for name, words in _POLICY_TYPES.items()
        if re.search(rf"\b(?:{words})s?\b", question, re.IGNORECASE)
    ]


@upstream_retry
async def embed_query(
    http: httpx.AsyncClient, question: str, sparse: bool = False
) -> tuple[list[float], models.SparseVector | None]:
    resp = await http.post(
        "/embed",
        json={"texts": [question], "kind": "query", "sparse": sparse},
        headers={"X-Request-ID": request_id()},
    )
    if resp.status_code == 429 or resp.status_code >= 500:
        raise RetryableStatus(str(resp.status_code))
    resp.raise_for_status()
    body = resp.json()
    vector: list[float] = body["vectors"][0]
    bm25 = body.get("sparse")
    return vector, models.SparseVector(**bm25[0]) if bm25 else None


RRF_K = 60


def fuse(
    dense: list[models.ScoredPoint], sparse: list[models.ScoredPoint], limit: int
) -> list[models.ScoredPoint]:
    """Reciprocal rank fusion. Each point keeps its dense cosine score (0 if the dense list
    missed it), because the abstain threshold is defined on that score."""
    rrf: dict[models.ExtendedPointId, float] = {}
    for ranking in (dense, sparse):
        for rank, point in enumerate(ranking):
            rrf[point.id] = rrf.get(point.id, 0.0) + 1 / (RRF_K + rank + 1)
    cosine = {p.id: p.score for p in dense}
    by_id = {p.id: p for p in [*sparse, *dense]}
    best = sorted(rrf, key=lambda i: rrf[i], reverse=True)[:limit]
    return [by_id[i].model_copy(update={"score": cosine.get(i, 0.0)}) for i in best]


async def _hybrid(
    qdrant: AsyncQdrantClient,
    collection: str,
    vector: list[float],
    bm25: models.SparseVector,
    flt: models.Filter | None,
    limit: int,
    pool: int,
) -> list[models.ScoredPoint]:
    dense, sparse = await qdrant.query_batch_points(
        collection,
        requests=[
            models.QueryRequest(query=query, using=using, limit=pool, with_payload=True, filter=flt)
            for query, using in ((vector, "dense"), (bm25, "sparse"))
        ],
    )
    return fuse(dense.points, sparse.points, limit)


def _type_filter(policy_type: str) -> models.Filter:
    return models.Filter(
        must=[models.FieldCondition(key="policy_type", match=models.MatchValue(value=policy_type))]
    )


async def _search_per_type(
    qdrant: AsyncQdrantClient,
    collection: str,
    vector: list[float],
    types: list[str],
    limit: int,
    bm25: models.SparseVector | None,
    pool: int,
) -> list[models.ScoredPoint]:
    if bm25:
        fused = await asyncio.gather(
            *(
                _hybrid(qdrant, collection, vector, bm25, _type_filter(t), limit, pool)
                for t in types
            )
        )
        return sorted((p for points in fused for p in points), key=lambda p: p.score, reverse=True)
    responses = await qdrant.query_batch_points(
        collection,
        requests=[
            models.QueryRequest(
                query=vector,
                using="dense",
                limit=limit,
                with_payload=True,
                filter=_type_filter(t),
            )
            for t in types
        ],
    )
    return sorted((p for r in responses for p in r.points), key=lambda p: p.score, reverse=True)


async def search(
    qdrant: AsyncQdrantClient,
    collection: str,
    vector: list[float],
    question: str,
    top_k: int,
    per_type_k: int,
    doc_ids: list[str] | None = None,
    bm25: models.SparseVector | None = None,
    pool: int = 20,
) -> list[Chunk]:
    """Best chunks first; a question naming several policy types gets chunks from each.

    With doc_ids, only those documents are searched. With bm25, dense and BM25 results are fused.
    """
    types = detect_policy_types(question) if not doc_ids else []
    points: list[models.ScoredPoint] = []
    if len(types) > 1:
        points = await _search_per_type(qdrant, collection, vector, types, per_type_k, bm25, pool)
    if not points:
        only_docs = (
            models.Filter(
                must=[models.FieldCondition(key="doc_id", match=models.MatchAny(any=doc_ids))]
            )
            if doc_ids
            else None
        )
        if bm25:
            points = await _hybrid(qdrant, collection, vector, bm25, only_docs, top_k, pool)
        else:
            result = await qdrant.query_points(
                collection,
                query=vector,
                using="dense",
                limit=top_k,
                with_payload=True,
                query_filter=only_docs,
            )
            points = result.points
    chunks = []
    for point in points:
        try:
            chunks.append(Chunk.model_validate({**(point.payload or {}), "score": point.score}))
        except ValidationError:
            get_logger().warning("invalid_payload_skipped", point_id=point.id)
    HITS.observe(len(chunks))
    if chunks:
        TOP_SCORE.observe(chunks[0].score)
    return chunks
