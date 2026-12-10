from collections.abc import Iterator

import numpy as np
import pytest
from embedder import main
from embedder.embedding import QUERY_PREFIX
from embedder.settings import Settings
from fastapi.testclient import TestClient
from fastembed.sparse.sparse_embedding_base import SparseEmbedding
from numpy.typing import NDArray


class FakeModel:
    """Unnormalised vectors derived from text length, so order and normalisation are checkable."""

    def __init__(self) -> None:
        self.seen: list[str] = []
        self.batch_sizes: list[int] = []

    def embed(self, documents: list[str], batch_size: int) -> Iterator[NDArray[np.float32]]:
        self.seen.extend(documents)
        self.batch_sizes.append(batch_size)
        for text in documents:
            yield np.array([len(text), 2.0, 0.0], dtype=np.float32)


@pytest.fixture
def model() -> FakeModel:
    return FakeModel()


@pytest.fixture
def client(model: FakeModel, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(main, "load_model", lambda _: model)
    monkeypatch.setattr(main, "load_sparse_model", lambda _: FakeSparse())
    with TestClient(main.create_app(Settings())) as c:
        yield c


def test_documents_are_embedded_in_order_and_normalised(
    client: TestClient, model: FakeModel
) -> None:
    resp = client.post("/embed", json={"texts": ["a", "abcd"]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["model"] == "BAAI/bge-small-en-v1.5"
    assert body["dim"] == 3
    first, second = (np.array(v) for v in body["vectors"])
    assert np.linalg.norm(first) == pytest.approx(1.0)
    assert np.linalg.norm(second) == pytest.approx(1.0)
    assert first[0] < second[0]
    assert model.seen == ["a", "abcd"]


def test_inference_batch_size_comes_from_settings(
    model: FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "load_model", lambda _: model)
    with TestClient(main.create_app(Settings(embed_batch_size=4))) as c:
        c.post("/embed", json={"texts": ["x"] * 10})
    assert model.batch_sizes == [4]


def test_queries_get_the_bge_prefix(client: TestClient, model: FakeModel) -> None:
    client.post("/embed", json={"texts": ["Does motor cover flood?"], "kind": "query"})
    assert model.seen == [QUERY_PREFIX + "Does motor cover flood?"]


@pytest.mark.parametrize(
    "payload",
    [{"texts": []}, {"texts": ["x"] * 65}, {"texts": ["x"], "kind": "passage"}],
)
def test_invalid_requests_are_rejected(client: TestClient, payload: dict[str, object]) -> None:
    resp = client.post("/embed", json=payload)
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"


def test_ready_once_model_is_loaded(client: TestClient) -> None:
    assert client.get("/health/live").status_code == 200
    resp = client.get("/health/ready")
    assert resp.status_code == 200
    assert resp.json()["checks"] == {"model": "ok"}


def test_not_ready_before_model_is_loaded() -> None:
    resp = TestClient(main.create_app(Settings())).get("/health/ready")
    assert resp.status_code == 503


def test_metrics_record_batch_size_and_latency(client: TestClient) -> None:
    client.post("/embed", json={"texts": ["a", "b", "c"]})
    text = client.get("/metrics").text
    assert "embed_batch_size_count" in text
    assert 'stage_duration_seconds_count{service="embedder",stage="embed"}' in text


class FakeSparse:
    def query_embed(self, texts: list[str]) -> Iterator[SparseEmbedding]:
        for text in texts:
            yield SparseEmbedding(
                indices=np.array([len(text), 7]), values=np.array([1.0, 0.5], dtype=np.float32)
            )


def test_sparse_query_vectors_only_when_asked(client: TestClient) -> None:
    plain = client.post("/embed", json={"texts": ["abc"], "kind": "query"}).json()
    assert plain["sparse"] is None
    client.app.state.sparse_model = FakeSparse()  # type: ignore[attr-defined]
    body = client.post("/embed", json={"texts": ["abc"], "kind": "query", "sparse": True}).json()
    assert body["sparse"] == [{"indices": [3, 7], "values": [1.0, 0.5]}]
