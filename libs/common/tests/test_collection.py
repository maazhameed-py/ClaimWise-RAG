from unittest.mock import Mock

from claimwise_common.collection import DENSE, SPARSE, ensure_collection
from qdrant_client import QdrantClient, models


def test_creates_named_vectors_once() -> None:
    client = QdrantClient(":memory:")
    assert ensure_collection(client, "policies", 384) is True
    assert ensure_collection(client, "policies", 384) is False

    params = client.get_collection("policies").config.params
    assert isinstance(params.vectors, dict)
    assert params.vectors[DENSE].size == 384
    assert params.vectors[DENSE].distance == models.Distance.COSINE
    assert params.sparse_vectors is not None
    assert params.sparse_vectors[SPARSE].modifier == models.Modifier.IDF


def test_payload_indexes_are_ensured_every_run() -> None:
    client = Mock(wraps=QdrantClient(":memory:"))
    ensure_collection(client, "policies", 384)
    ensure_collection(client, "policies", 384)
    fields = [c.args[1] for c in client.create_payload_index.call_args_list]
    assert fields == ["doc_id", "doc_hash", "doc_id", "doc_hash"]
