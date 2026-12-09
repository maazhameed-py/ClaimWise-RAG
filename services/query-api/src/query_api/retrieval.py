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
async def embed_query(http: httpx.AsyncClient, question: str) -> list[float]:
    resp = await http.post(
        "/embed",
        json={"texts": [question], "kind": "query"},
        headers={"X-Request-ID": request_id()},
    )
    if resp.status_code == 429 or resp.status_code >= 500:
        raise RetryableStatus(str(resp.status_code))
    resp.raise_for_status()
    vector: list[float] = resp.json()["vectors"][0]
    return vector


async def _search_per_type(
    qdrant: AsyncQdrantClient, collection: str, vector: list[float], types: list[str], limit: int
) -> list[models.ScoredPoint]:
    responses = await qdrant.query_batch_points(
        collection,
        requests=[
            models.QueryRequest(
                query=vector,
                using="dense",
                limit=limit,
                with_payload=True,
                filter=models.Filter(
                    must=[
                        models.FieldCondition(key="policy_type", match=models.MatchValue(value=t))
                    ]
                ),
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
) -> list[Chunk]:
    """Best chunks first; a question naming several policy types gets chunks from each.

    With doc_ids, only those documents are searched.
    """
    types = detect_policy_types(question) if not doc_ids else []
    points: list[models.ScoredPoint] = []
    if len(types) > 1:
        points = await _search_per_type(qdrant, collection, vector, types, per_type_k)
    if not points:
        only_docs = (
            models.Filter(
                must=[models.FieldCondition(key="doc_id", match=models.MatchAny(any=doc_ids))]
            )
            if doc_ids
            else None
        )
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
