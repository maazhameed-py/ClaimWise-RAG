from unittest.mock import Mock

import pytest
from claimwise_common.collection import DENSE, SPARSE, ensure_collection, wait_for_peers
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
    assert fields == ["doc_id", "doc_hash", "policy_type"] * 2


def test_shards_and_replicas_are_passed_to_qdrant() -> None:
    client = Mock()
    client.collection_exists.return_value = False
    ensure_collection(client, "policies", 384, shards=3, replicas=2)
    kwargs = client.create_collection.call_args.kwargs
    assert (kwargs["shard_number"], kwargs["replication_factor"]) == (3, 2)
    assert kwargs["write_consistency_factor"] == 1


def test_wait_for_peers_times_out_when_cluster_is_too_small() -> None:
    client = Mock()
    client.http.distributed_api.cluster_status.return_value.result.peers = {"a": 1}
    with pytest.raises(TimeoutError):
        wait_for_peers(client, peers=3, timeout_s=0)


def test_wait_for_peers_returns_when_cluster_is_complete() -> None:
    client = Mock()
    client.http.distributed_api.cluster_status.return_value.result.peers = {"a": 1, "b": 2, "c": 3}
    wait_for_peers(client, peers=3, timeout_s=5)
