from fastapi.testclient import TestClient
from llm_mock.main import Settings, create_app


def client(**overrides: object) -> TestClient:
    return TestClient(
        create_app(Settings.model_validate({"latency_ms": 0, "jitter_ms": 0} | overrides))
    )


def test_returns_a_cited_completion_with_token_usage() -> None:
    resp = client().post(
        "/chat/completions",
        json={"model": "m", "messages": [{"role": "user", "content": "x" * 400}]},
    )
    body = resp.json()
    assert resp.status_code == 200
    assert body["choices"][0]["finish_reason"] == "stop"
    assert "[1]" in body["choices"][0]["message"]["content"]
    assert body["usage"] == {"prompt_tokens": 100, "completion_tokens": 120}


def test_error_rate_one_always_returns_429() -> None:
    resp = client(error_rate=1.0).post("/chat/completions", json={"messages": []})
    assert resp.status_code == 429


def test_health_endpoints() -> None:
    c = client()
    assert c.get("/health/live").status_code == 200
    assert c.get("/health/ready").status_code == 200
