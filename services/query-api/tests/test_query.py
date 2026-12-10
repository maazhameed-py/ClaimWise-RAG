import asyncio
import itertools
import json
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
import respx
from claimwise_common.chunk import ChunkPayload
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from qdrant_client import AsyncQdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException
from query_api.answer import ABSTAIN_ANSWER, build_messages, resolve_citations
from query_api.main import create_app, get_http, get_llm_http, get_llm_keys, get_qdrant
from query_api.retrieval import Chunk, detect_policy_types, fuse, search
from query_api.settings import Settings

COLLECTION = "policies"
LLM_URL = "https://api.groq.com/openai/v1/chat/completions"


def settings(**overrides: object) -> Settings:
    values = {"embedder_url": "http://embedder", "groq_api_keys": "key-a,key-b"}
    return Settings.model_validate(values | overrides)


def llm_ok(content: str = "Flood is covered [1].", finish: str = "stop") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": content}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20},
        },
    )


@pytest.fixture
def qdrant() -> AsyncQdrantClient:
    client = AsyncQdrantClient(":memory:")
    asyncio.run(populate(client))
    return client


def chunk_payload(doc: str, page: int, section: str | None, text: str) -> dict[str, object]:
    return ChunkPayload(
        doc_id=doc,
        doc_hash="h",
        doc_version=1,
        policy_type="other",
        page=page,
        section=section,
        chunk_index=0,
        text=text,
    ).model_dump()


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
                payload=chunk_payload(doc, page, section, f"text {i}"),
            )
            for i, (doc, page, section, vec) in enumerate(rows, start=1)
        ],
    )


def use_llm(app: FastAPI) -> None:
    keys = itertools.cycle(["key-a", "key-b"])
    app.dependency_overrides[get_llm_keys] = lambda: keys
    app.dependency_overrides[get_llm_http] = lambda: httpx.AsyncClient(
        base_url="https://api.groq.com/openai/v1"
    )


@pytest.fixture
def client(qdrant: AsyncQdrantClient) -> TestClient:
    app = create_app(settings(top_k=2))
    app.dependency_overrides[get_qdrant] = lambda: qdrant
    app.dependency_overrides[get_http] = lambda: httpx.AsyncClient(
        base_url="http://embedder", timeout=1
    )
    use_llm(app)
    return TestClient(app, raise_server_exceptions=False)


def embed_ok() -> httpx.Response:
    return httpx.Response(200, json={"model": "m", "dim": 3, "vectors": [[1, 0, 0]]})


@respx.mock
def test_query_returns_top_k_sources_in_score_order(client: TestClient) -> None:
    route = respx.post("http://embedder/embed").mock(return_value=embed_ok())
    respx.post(LLM_URL).mock(return_value=llm_ok("Covered [1]. Excluded [2]."))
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
        "snippet": "text 1",
    }
    sent = route.calls.last.request
    assert sent.headers["X-Request-ID"] == "rid-1"
    assert b'"kind":"query"' in sent.content.replace(b" ", b"")
    assert b"Does motor cover flood?" in sent.content


@respx.mock
def test_embedder_5xx_is_retried_then_succeeds(client: TestClient) -> None:
    route = respx.post("http://embedder/embed").mock(side_effect=[httpx.Response(503), embed_ok()])
    respx.post(LLM_URL).mock(return_value=llm_ok())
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
    app = create_app(settings(embedder_budget_s=0.1))
    app.dependency_overrides[get_qdrant] = lambda: qdrant
    app.dependency_overrides[get_http] = lambda: httpx.AsyncClient(base_url="http://embedder")
    use_llm(app)
    resp = TestClient(app).post("/query", json={"question": "q"})
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "embedder_unavailable"


@respx.mock
def test_points_with_bad_payload_are_skipped(client: TestClient, qdrant: AsyncQdrantClient) -> None:
    respx.post("http://embedder/embed").mock(return_value=embed_ok())
    respx.post(LLM_URL).mock(return_value=llm_ok())
    asyncio.run(qdrant.set_payload(COLLECTION, payload={"page": "n/a"}, points=[1]))
    resp = client.post("/query", json={"question": "q"})
    assert resp.status_code == 200
    assert [s["doc_id"] for s in resp.json()["sources"]] == ["travel-medical"]


def ask(client: TestClient, question: str = "Does motor cover flood?") -> httpx.Response:
    respx.post("http://embedder/embed").mock(return_value=embed_ok())
    return client.post("/query", json={"question": question})


@respx.mock
def test_answer_returns_only_cited_sources_and_records_usage(client: TestClient) -> None:
    route = respx.post(LLM_URL).mock(return_value=llm_ok("Medical is excluded 【2†x】 [9]."))
    body = ask(client).json()
    assert body["answer"] == "Medical is excluded [2]."
    assert body["abstained"] is False
    assert [(s["ref"], s["doc_id"]) for s in body["sources"]] == [(2, "travel-medical")]
    assert body["config"] == {
        "top_k": 2,
        "model": "openai/gpt-oss-120b",
        "retrieval": "dense",
    }
    sent = route.calls.last.request
    assert sent.headers["Authorization"] == "Bearer key-a"
    assert b"[1] (motor-private-car, p. 7, Perils covered) text 1" in sent.content
    metrics = client.get("/metrics").text
    for name in ("llm_tokens_total", "llm_cost_usd_total", "retrieval_top_score", 'stage="llm"'):
        assert name in metrics
    assert 'rag_queries_total{outcome="answered"}' in metrics


@pytest.mark.parametrize(
    "question", ["Does my policy cover a spacecraft launch?", "What is the price of Bitcoin?"]
)
@pytest.mark.parametrize("reply", ["NOT_FOUND", "NOT_FOUND.", "Bitcoin costs a lot."])
@respx.mock
def test_unanswerable_questions_abstain(client: TestClient, question: str, reply: str) -> None:
    respx.post(LLM_URL).mock(return_value=llm_ok(reply))
    body = ask(client, question).json()
    assert (body["abstained"], body["answer"], body["sources"]) == (True, ABSTAIN_ANSWER, [])
    assert 'rag_queries_total{outcome="abstained"}' in client.get("/metrics").text


@respx.mock
def test_low_score_abstains_without_calling_the_llm(qdrant: AsyncQdrantClient) -> None:
    llm = respx.post(LLM_URL).mock(return_value=llm_ok())
    app = create_app(settings(abstain_score_threshold=1.01))
    app.dependency_overrides[get_qdrant] = lambda: qdrant
    app.dependency_overrides[get_http] = lambda: httpx.AsyncClient(base_url="http://embedder")
    use_llm(app)
    assert ask(TestClient(app)).json()["abstained"] is True
    assert llm.call_count == 0


@respx.mock
def test_rate_limited_key_is_replaced_by_the_next(client: TestClient) -> None:
    route = respx.post(LLM_URL).mock(side_effect=[httpx.Response(429), llm_ok()])
    assert ask(client).status_code == 200
    used = [c.request.headers["Authorization"] for c in route.calls]
    assert used == ["Bearer key-a", "Bearer key-b"]


@pytest.mark.parametrize(
    ("reply", "attempts"),
    [
        (httpx.Response(429), 6),
        (httpx.Response(500), 6),
        (httpx.Response(401), 2),
        (httpx.Response(200, json={}), 2),
        (llm_ok("Covered [1], but", finish="length"), 2),
        (llm_ok("  "), 2),
    ],
)
@respx.mock
def test_llm_failures_give_a_clear_503(
    client: TestClient, reply: httpx.Response, attempts: int
) -> None:
    route = respx.post(LLM_URL).mock(return_value=reply)
    resp = ask(client)
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "llm_unavailable"
    assert route.call_count == attempts


def test_blank_question_is_rejected(client: TestClient) -> None:
    assert client.post("/query", json={"question": "   "}).status_code == 422


@pytest.mark.parametrize("keys", ["", " , "])
def test_settings_require_a_key(keys: str) -> None:
    with pytest.raises(ValidationError):
        settings(groq_api_keys=keys)


def test_policy_types_are_detected_as_whole_words() -> None:
    assert detect_policy_types("Compare Motor and home policies") == ["motor", "home"]
    assert detect_policy_types("personal accident while on trips") == [
        "travel",
        "personal_accident",
    ]
    assert detect_policy_types("Is a carpet or a homeowner's accident covered?") == []


@respx.mock
def test_two_policy_types_retrieve_from_each(client: TestClient, qdrant: AsyncQdrantClient) -> None:
    for point, policy_type in ((1, "motor"), (2, "home"), (3, "travel")):
        payload = {"policy_type": policy_type}
        asyncio.run(qdrant.set_payload(COLLECTION, payload=payload, points=[point]))
    llm = respx.post(LLM_URL).mock(return_value=llm_ok("Both [1] [2]."))
    body = ask(client, "Compare motor and home cover").json()
    assert [s["doc_id"] for s in body["sources"]] == ["motor-private-car", "home-fire"]
    assert b"travel-medical" not in llm.calls.last.request.content


def test_context_is_capped_but_keeps_the_best_block() -> None:
    chunks = [Chunk.model_validate(chunk_payload("d", 1, None, "x" * 100) | {"score": 1})] * 3
    assert build_messages("q", chunks, max_chars=10)[1] == 1
    assert build_messages("q", chunks, max_chars=250)[1] == 2


def test_citation_lists_are_split_and_invalid_numbers_dropped() -> None:
    assert resolve_citations("A [1, 3]. B [0].", blocks=3) == ("A [1][3]. B.", [1, 3])


@respx.mock
def test_fallback_model_answers_when_the_main_model_fails(client: TestClient) -> None:
    route = respx.post(LLM_URL).mock(side_effect=[httpx.Response(429)] * 3 + [llm_ok()])
    body = ask(client).json()
    assert body["config"]["model"] == "openai/gpt-oss-20b"
    sent = [json.loads(c.request.content)["model"] for c in route.calls]
    assert sent == ["openai/gpt-oss-120b"] * 3 + ["openai/gpt-oss-20b"]


@respx.mock
def test_slow_main_model_leaves_time_for_the_fallback(qdrant: AsyncQdrantClient) -> None:
    async def hang_on_main(request: httpx.Request) -> httpx.Response:
        if b"gpt-oss-120b" in request.content:
            await asyncio.sleep(5)
        return llm_ok()

    respx.post(LLM_URL).mock(side_effect=hang_on_main)
    app = create_app(settings(llm_budget_s=0.1))
    app.dependency_overrides[get_qdrant] = lambda: qdrant
    app.dependency_overrides[get_http] = lambda: httpx.AsyncClient(base_url="http://embedder")
    use_llm(app)
    body = ask(TestClient(app)).json()
    assert body["config"]["model"] == "openai/gpt-oss-20b"


@pytest.mark.parametrize("text", ["hi", "Hello!", "hey there", "Good morning", "thanks"])
def test_greetings_get_a_friendly_reply_without_any_backend_call(
    client: TestClient, text: str
) -> None:
    with respx.mock(assert_all_called=False) as router:
        resp = client.post("/query", json={"question": text})
    assert resp.status_code == 200 and router.calls.call_count == 0
    body = resp.json()
    assert body["abstained"] is False and body["sources"] == []
    assert "insurance" in body["answer"]


@pytest.mark.parametrize(
    "text", ["hi, is flood covered?", "hello motor claim documents", "price of bitcoin"]
)
def test_real_questions_are_not_treated_as_greetings(client: TestClient, text: str) -> None:
    from query_api.main import GREETING

    assert GREETING.fullmatch(text.strip(" !.?")) is None


def test_documents_are_served_and_unknown_or_escaping_ids_are_404(
    tmp_path: Path,
) -> None:
    (tmp_path / "Motor-Policy.pdf").write_bytes(b"%PDF-1.4 test")
    (tmp_path.parent / "secret.pdf").write_bytes(b"%PDF-1.4 secret")
    client = TestClient(create_app(settings(documents_dir=tmp_path)))
    ok = client.get("/documents/Motor-Policy")
    assert ok.status_code == 200 and ok.headers["content-type"] == "application/pdf"
    for bad in ("Missing", "..%2Fsecret", "%2e%2e/secret"):
        assert client.get(f"/documents/{bad}").status_code == 404


@respx.mock
def test_doc_id_limits_the_search_to_that_document(client: TestClient) -> None:
    respx.post("http://embedder/embed").mock(return_value=embed_ok())
    respx.post(LLM_URL).mock(return_value=llm_ok())
    everything = client.post("/query", json={"question": "flood"}).json()
    one = client.post("/query", json={"question": "flood", "doc_id": "no-such-doc"}).json()
    assert everything["sources"] and one["abstained"] and one["sources"] == []


@respx.mock
def test_contexts_are_returned_only_when_requested(client: TestClient) -> None:
    respx.post("http://embedder/embed").mock(return_value=embed_ok())
    respx.post(LLM_URL).mock(return_value=llm_ok())
    plain = client.post("/query", json={"question": "flood"}).json()
    full = client.post("/query", json={"question": "flood", "include_contexts": True}).json()
    assert plain["contexts"] is None
    assert full["contexts"] and {"doc_id", "page", "text"} <= full["contexts"][0].keys()


@respx.mock
def test_suggest_returns_questions_for_one_document_and_caches_them(client: TestClient) -> None:
    route = respx.post(LLM_URL).mock(
        return_value=llm_ok(
            "1. Is fire covered?\n2) What is excluded?\nnot a question\n- Who pays?"
        )
    )
    first = client.post("/suggest", json={"doc_id": "home-fire"})
    assert first.status_code == 200
    assert first.json()["questions"] == ["Is fire covered?", "What is excluded?", "Who pays?"]
    assert b"text 2" in route.calls.last.request.content
    assert b"text 1" not in route.calls.last.request.content
    assert client.post("/suggest", json={"doc_id": "home-fire"}).json() == first.json()
    assert route.call_count == 1


def test_suggest_unknown_document_is_404(client: TestClient) -> None:
    assert client.post("/suggest", json={"doc_id": "nope"}).status_code == 404


def test_suggest_rejects_an_oversized_doc_id(client: TestClient) -> None:
    assert client.post("/suggest", json={"doc_id": "x" * 129}).status_code == 422


def test_documents_lists_each_indexed_document_with_counts(client: TestClient) -> None:
    resp = client.get("/documents")
    assert resp.status_code == 200
    by_id = {d["doc_id"]: d for d in resp.json()}
    assert set(by_id) == {"motor-private-car", "home-fire", "travel-medical"}
    assert by_id["motor-private-car"] == {
        "doc_id": "motor-private-car",
        "policy_type": "other",
        "pages": 7,
        "chunks": 1,
        "system": False,
    }


@respx.mock
def test_query_searches_only_the_selected_documents(client: TestClient) -> None:
    respx.post("http://embedder/embed").mock(return_value=embed_ok())
    respx.post(LLM_URL).mock(return_value=llm_ok("Covered [1]."))
    resp = client.post("/query", json={"question": "q", "doc_ids": ["home-fire", "travel-medical"]})
    assert {s["doc_id"] for s in resp.json()["sources"]} <= {"home-fire", "travel-medical"}


def test_query_rejects_more_than_three_documents(client: TestClient) -> None:
    resp = client.post("/query", json={"question": "q", "doc_ids": ["a", "b", "c", "d"]})
    assert resp.status_code == 422


def scored(point_id: int, score: float) -> models.ScoredPoint:
    return models.ScoredPoint(id=point_id, version=0, score=score, payload=None)


def test_fuse_ranks_by_agreement_and_keeps_dense_score() -> None:
    dense = [scored(1, 0.9), scored(2, 0.8), scored(3, 0.7)]
    sparse = [scored(3, 12.0), scored(4, 9.0), scored(2, 5.0)]
    fused = fuse(dense, sparse, limit=4)
    assert [p.id for p in fused] == [3, 2, 1, 4]
    assert [p.score for p in fused] == [0.7, 0.8, 0.9, 0.0]


@pytest.mark.asyncio
async def test_hybrid_search_finds_exact_term_dense_ranks_last() -> None:
    client = AsyncQdrantClient(":memory:")
    await client.create_collection(
        COLLECTION,
        vectors_config={"dense": models.VectorParams(size=2, distance=models.Distance.COSINE)},
        sparse_vectors_config={"sparse": models.SparseVectorParams()},
    )
    rows = [([1.0, 0.0], [5], "alpha"), ([0.9, 0.1], [6], "beta"), ([0.0, 1.0], [7], "clause 4.2")]
    await client.upsert(
        COLLECTION,
        points=[
            models.PointStruct(
                id=i,
                vector={"dense": dense, "sparse": models.SparseVector(indices=idx, values=[1.0])},
                payload=chunk_payload("motor-private-car", i, None, text),
            )
            for i, (dense, idx, text) in enumerate(rows, start=1)
        ],
    )
    query = models.SparseVector(indices=[7], values=[1.0])
    dense_only = await search(client, COLLECTION, [1.0, 0.0], "q", 2, 3)
    hybrid = await search(client, COLLECTION, [1.0, 0.0], "q", 2, 3, bm25=query, pool=3)
    assert "clause 4.2" not in [c.text for c in dense_only]
    assert "clause 4.2" in [c.text for c in hybrid]
    assert max(c.score for c in hybrid) == pytest.approx(1.0)
