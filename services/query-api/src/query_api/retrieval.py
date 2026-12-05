from dataclasses import dataclass

import httpx
from claimwise_common import request_id
from qdrant_client import AsyncQdrantClient
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)


class RetryableStatus(Exception):
    """Embedder answered 429 or 5xx."""


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    page: int
    section: str | None
    text: str
    score: float


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential_jitter(multiplier=0.2, max=1),
    retry=retry_if_exception_type((httpx.TransportError, RetryableStatus)),
    reraise=True,
)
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


async def search(
    qdrant: AsyncQdrantClient, collection: str, vector: list[float], top_k: int
) -> list[Chunk]:
    result = await qdrant.query_points(
        collection, query=vector, using="dense", limit=top_k, with_payload=True
    )
    return [
        Chunk(
            doc_id=p.payload["doc_id"],
            page=p.payload["page"],
            section=p.payload.get("section"),
            text=p.payload["text"],
            score=p.score,
        )
        for p in result.points
        if p.payload
    ]
