"""Qdrant collection shared by ingestion and query. Run: python -m claimwise_common.collection"""

import time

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
    qdrant_peers: int = 1
    shard_number: int = 1
    replication_factor: int = 1
    peers_wait_s: int = 60


def wait_for_peers(client: QdrantClient, peers: int, timeout_s: int) -> None:
    """Block until the cluster has `peers` nodes; shards cannot be placed before that."""
    deadline = time.monotonic() + timeout_s
    while peers > 1:
        status = client.http.distributed_api.cluster_status().result
        if len(getattr(status, "peers", None) or {}) >= peers:
            return
        if time.monotonic() > deadline:
            raise TimeoutError(f"cluster has fewer than {peers} peers after {timeout_s}s")
        time.sleep(2)


def ensure_collection(
    client: QdrantClient, name: str, dim: int, shards: int = 1, replicas: int = 1
) -> bool:
    """Create the collection if missing and ensure its payload indexes; True if it was created."""
    created = not client.collection_exists(name)
    if created:
        client.create_collection(
            name,
            shard_number=shards,
            replication_factor=replicas,
            write_consistency_factor=1,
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
    wait_for_peers(client, settings.qdrant_peers, settings.peers_wait_s)
    created = ensure_collection(
        client,
        settings.qdrant_collection,
        settings.embed_dim,
        settings.shard_number,
        settings.replication_factor,
    )
    get_logger().info("collection_ready", collection=settings.qdrant_collection, created=created)


if __name__ == "__main__":
    main()
