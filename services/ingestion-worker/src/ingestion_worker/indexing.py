"""Embedding and Qdrant writes: deterministic point IDs, dense + BM25 sparse vectors."""

import uuid
from collections.abc import Iterable
from typing import Any, Protocol

import httpx
from claimwise_common.chunk import ChunkPayload
from claimwise_common.collection import DENSE, SPARSE
from qdrant_client import QdrantClient, models
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

from ingestion_worker.chunking import TextChunk

# Fixed namespace: the same file and chunk always map to the same point, so retries upsert.
POINT_NAMESPACE = uuid.UUID("6f3c1f0e-5b9a-4c53-9a37-0c1d6e2a8b41")


class RetryableStatus(Exception):
    """The embedder answered 429 or 5xx."""


class SparseModel(Protocol):
    def embed(self, documents: list[str]) -> Iterable[Any]: ...


def point_id(doc_hash: str, chunk_index: int) -> str:
    return str(uuid.uuid5(POINT_NAMESPACE, f"{doc_hash}:{chunk_index}"))


class DenseEmbedder:
    def __init__(self, client: httpx.Client, batch_size: int) -> None:
        self.client = client
        self.batch_size = batch_size

    @retry(
        stop=stop_after_attempt(4),
        wait=wait_exponential_jitter(initial=1, max=8),
        retry=retry_if_exception_type((httpx.TransportError, RetryableStatus)),
        reraise=True,
    )
    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        resp = self.client.post("/embed", json={"texts": texts, "kind": "document"})
        if resp.status_code == 429 or resp.status_code >= 500:
            raise RetryableStatus(f"embedder returned {resp.status_code}")
        resp.raise_for_status()
        vectors: list[list[float]] = resp.json()["vectors"]
        if len(vectors) != len(texts):
            raise ValueError(f"embedder returned {len(vectors)} vectors for {len(texts)} texts")
        return vectors

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            out += self._embed_batch(texts[start : start + self.batch_size])
        return out


def is_indexed(client: QdrantClient, collection: str, doc_hash: str) -> bool:
    flt = models.Filter(
        must=[models.FieldCondition(key="doc_hash", match=models.MatchValue(value=doc_hash))]
    )
    return client.count(collection, count_filter=flt, exact=True).count > 0


def build_points(
    chunks: list[TextChunk],
    dense: list[list[float]],
    sparse: list[Any],
    doc_id: str,
    doc_hash: str,
    policy_type: str,
    doc_version: int = 1,
) -> list[models.PointStruct]:
    points = []
    for chunk, vec, sp in zip(chunks, dense, sparse, strict=True):
        payload = ChunkPayload(
            doc_id=doc_id,
            doc_hash=doc_hash,
            doc_version=doc_version,
            policy_type=policy_type,
            page=chunk.page,
            section=chunk.section,
            chunk_index=chunk.chunk_index,
            text=chunk.text,
        )
        points.append(
            models.PointStruct(
                id=point_id(doc_hash, chunk.chunk_index),
                vector={
                    DENSE: vec,
                    SPARSE: models.SparseVector(
                        indices=[int(i) for i in sp.indices], values=[float(v) for v in sp.values]
                    ),
                },
                payload=payload.model_dump(),
            )
        )
    return points
