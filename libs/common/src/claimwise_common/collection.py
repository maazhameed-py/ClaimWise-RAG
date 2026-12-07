"""Qdrant collection shared by ingestion and query. Run: python -m claimwise_common.collection"""

from pydantic_settings import BaseSettings
from qdrant_client import QdrantClient, models

from claimwise_common.logging import configure_logging, get_logger

DENSE = "dense"
SPARSE = "sparse"
KEYWORD_FIELDS = ("doc_id", "doc_hash", "policy_type")


class CollectionSettings(BaseSettings):
    qdrant_url: str = "http://qdrant:6333"
    qdrant_timeout_s: int = 5
    qdrant_collection: str = "policies"
    embed_dim: int = 384


def ensure_collection(client: QdrantClient, name: str, dim: int) -> bool:
    """Create the collection if missing and ensure its payload indexes; True if it was created."""
    created = not client.collection_exists(name)
    if created:
        client.create_collection(
            name,
            vectors_config={DENSE: models.VectorParams(size=dim, distance=models.Distance.COSINE)},
            sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
    for field in KEYWORD_FIELDS:
        client.create_payload_index(name, field, models.PayloadSchemaType.KEYWORD)
    return created


def main() -> None:
    settings = CollectionSettings()
    configure_logging("qdrant-init")
    client = QdrantClient(url=settings.qdrant_url, timeout=settings.qdrant_timeout_s)
    created = ensure_collection(client, settings.qdrant_collection, settings.embed_dim)
    get_logger().info("collection_ready", collection=settings.qdrant_collection, created=created)


if __name__ == "__main__":
    main()
