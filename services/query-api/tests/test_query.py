import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from qdrant_client import AsyncQdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException
from query_api.main import create_app, get_http, get_qdrant
from query_api.settings import Settings

COLLECTION = "policies"


@pytest.fixture
def qdrant() -> AsyncQdrantClient:
    client = AsyncQdrantClient(":memory:")
    asyncio.run(populate(client))
    return client


async def populate(sync: AsyncQdrantClient) -> None:
    await sync.create_collection(
        COLLECTION,
        vectors_config={"dense": models.VectorParams(size=3, distance=models.Distance.COSINE)},
    )
    rows: list[tuple[str, int, str | None, list[float]]] = [
        ("motor-private-car", 7, "Perils covered", [1, 0, 0]),
        ("home-fire", 3, None, [0, 1, 0]),
        ("travel-medical", 9, "Exclusions", [0.9, 0.1, 0]),
    ]
    await sync.upsert(
        COLLECTION,
        points=[
            models.PointStruct(
                id=i,
                vector={"dense": vec},
                payload={"doc_id": doc, "page": page, "section": section, "text": f"text {i}"},
            )
            for i, (doc, page, section, vec) in enumerate(rows, start=1)
        ],
    )


@pytest.fixture
def client(qdrant: AsyncQdrantClient) -> TestClient:
    app = create_app(Settings(top_k=2, embedder_url="http://embedder"))
    app.dependency_overrides[get_qdrant] = lambda: qdrant
    app.dependency_overrides[get_http] = lambda: httpx.AsyncClient(
        base_url="http://embedder", timeout=1
    )
    return TestClient(app, raise_server_exceptions=False)


def embed_ok() -> httpx.Response:
    return httpx.Response(200, json={"model": "m", "dim": 3, "vectors": [[1, 0, 0]]})


@respx.mock
def test_query_returns_top_k_sources_in_score_order(client: TestClient) -> None:
    route = respx.post("http://embedder/embed").mock(return_value=embed_ok())
    resp = client.post(
        "/query",
        json={"question": "  Does motor  cover flood? "},
        headers={"X-Request-ID": "rid-1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["request_id"] == "rid-1"
    assert [s["doc_id"] for s in body["sources"]] == ["motor-private-car", "travel-medical"]
    assert body["sources"][0] == {
        "ref": 1,
        "doc_id": "motor-private-car",
        "page": 7,
        "section": "Perils covered",
        "score": pytest.approx(1.0),
    }
    sent = route.calls.last.request
    assert sent.headers["X-Request-ID"] == "rid-1"
    assert b'"kind":"query"' in sent.content.replace(b" ", b"")
    assert b"Does motor cover flood?" in sent.content


@respx.mock
def test_embedder_5xx_is_retried_then_succeeds(client: TestClient) -> None:
    route = respx.post("http://embedder/embed").mock(side_effect=[httpx.Response(503), embed_ok()])
    assert client.post("/query", json={"question": "q"}).status_code == 200
    assert route.call_count == 2


@respx.mock
def test_embedder_down_gives_503_after_three_attempts(client: TestClient) -> None:
    route = respx.post("http://embedder/embed").mock(side_effect=httpx.ConnectTimeout("t"))
    resp = client.post("/query", json={"question": "q"})
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "embedder_unavailable"
    assert route.call_count == 3


@respx.mock
def test_vector_db_failure_gives_503(client: TestClient, qdrant: AsyncQdrantClient) -> None:
    respx.post("http://embedder/embed").mock(return_value=embed_ok())
    qdrant.query_points = AsyncMock(side_effect=ResponseHandlingException(OSError("down")))  # type: ignore[method-assign]
    resp = client.post("/query", json={"question": "q"})
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "vector_db_unavailable"


def test_empty_question_is_rejected(client: TestClient) -> None:
    resp = client.post("/query", json={"question": ""})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"


@respx.mock
def test_ready_reports_dependencies(client: TestClient) -> None:
    respx.get("http://embedder/health/ready").mock(return_value=httpx.Response(503))
    resp = client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json()["checks"] == {"qdrant": "ok", "embedder": "unavailable"}
    assert client.get("/health/live").status_code == 200


@respx.mock
def test_not_ready_without_collection(client: TestClient, qdrant: AsyncQdrantClient) -> None:
    respx.get("http://embedder/health/ready").mock(return_value=httpx.Response(200))
    assert client.get("/health/ready").status_code == 200
    asyncio.run(qdrant.delete_collection(COLLECTION))
    resp = client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json()["checks"]["qdrant"] == "collection_missing"


@respx.mock
def test_slow_embedder_is_cut_off_by_the_budget(qdrant: AsyncQdrantClient) -> None:
    async def hang(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return embed_ok()

    respx.post("http://embedder/embed").mock(side_effect=hang)
    app = create_app(Settings(embedder_url="http://embedder", embedder_budget_s=0.1))
    app.dependency_overrides[get_qdrant] = lambda: qdrant
    app.dependency_overrides[get_http] = lambda: httpx.AsyncClient(base_url="http://embedder")
    resp = TestClient(app).post("/query", json={"question": "q"})
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "embedder_unavailable"


@respx.mock
def test_points_with_bad_payload_are_skipped(client: TestClient, qdrant: AsyncQdrantClient) -> None:
    respx.post("http://embedder/embed").mock(return_value=embed_ok())
    asyncio.run(qdrant.set_payload(COLLECTION, payload={"page": "n/a"}, points=[1]))
    resp = client.post("/query", json={"question": "q"})
    assert resp.status_code == 200
    assert [s["doc_id"] for s in resp.json()["sources"]] == ["travel-medical"]
