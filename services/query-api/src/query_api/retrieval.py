import httpx
from claimwise_common import get_logger, request_id
from pydantic import BaseModel, ValidationError
from qdrant_client import AsyncQdrantClient
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)


class RetryableStatus(Exception):
    """Embedder answered 429 or 5xx."""


class Chunk(BaseModel):
    doc_id: str
    page: int
    section: str | None = None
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
    chunks = []
    for point in result.points:
        try:
            chunks.append(Chunk.model_validate({**(point.payload or {}), "score": point.score}))
        except ValidationError:
            get_logger().warning("invalid_payload_skipped", point_id=point.id)
    return chunks
