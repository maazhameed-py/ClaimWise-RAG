import json
import logging

import pytest
from claimwise_common import AppError, ServiceSettings, get_logger, install, timed_stage
from claimwise_common.logging import REDACTED, redact_processor
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError


class Body(BaseModel):
    question: str


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    install(app, ServiceSettings(service_name="test-svc"))

    @app.get("/items/{item_id}")
    def item(item_id: int) -> dict[str, int]:
        with timed_stage("test-svc", "embed"):
            return {"id": item_id}

    @app.post("/echo")
    def echo(body: Body) -> dict[str, str]:
        return {"q": body.question}

    @app.get("/app-error")
    def app_error() -> None:
        raise AppError("llm_unavailable", "LLM is down", 503)

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("secret internals")

    return TestClient(app, raise_server_exceptions=False)


def test_request_id_is_generated_and_echoed(client: TestClient) -> None:
    resp = client.get("/items/1")
    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"]


def test_request_id_is_forwarded(client: TestClient) -> None:
    resp = client.get("/items/1", headers={"X-Request-ID": "abc123"})
    assert resp.headers["X-Request-ID"] == "abc123"


def test_app_error_uses_contract_shape(client: TestClient) -> None:
    resp = client.get("/app-error", headers={"X-Request-ID": "rid-1"})
    assert resp.status_code == 503
    assert resp.json() == {
        "error": {"code": "llm_unavailable", "message": "LLM is down", "request_id": "rid-1"}
    }


def test_unknown_route_and_validation_errors(client: TestClient) -> None:
    assert client.get("/nope").json()["error"]["code"] == "http_404"
    resp = client.post("/echo", json={})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"


def test_unhandled_exception_hides_details_but_keeps_request_id(client: TestClient) -> None:
    resp = client.get("/boom", headers={"X-Request-ID": "rid-2"})
    assert resp.status_code == 500
    assert resp.headers["X-Request-ID"] == "rid-2"
    assert resp.json()["error"] == {
        "code": "internal_error",
        "message": "Internal server error",
        "request_id": "rid-2",
    }


def test_metrics_use_route_template_and_count_errors(client: TestClient) -> None:
    client.get("/items/1")
    client.get("/items/2")
    client.get("/boom")
    text = client.get("/metrics").text
    assert 'path="/items/{item_id}"' in text
    assert 'http_errors_total{method="GET",path="/boom",service="test-svc"}' in text
    assert 'stage_duration_seconds_count{service="test-svc",stage="embed"}' in text


def test_logs_are_json_with_request_id_and_redaction(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    client.get("/items/1", headers={"X-Request-ID": "rid-3"})
    get_logger().info("llm_call", api_key="sk-123", headers={"Authorization": "Bearer x"})
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines() if x.startswith("{")]
    access = next(x for x in lines if x["event"] == "request")
    assert access["service"] == "test-svc"
    assert access["request_id"] == "rid-3"
    assert access["status"] == 200
    assert "latency_ms" in access
    llm = next(x for x in lines if x["event"] == "llm_call")
    assert llm["api_key"] == REDACTED
    assert llm["headers"]["Authorization"] == REDACTED


def test_settings_read_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SERVICE_NAME", "svc")
    monkeypatch.setenv("INTERNAL_TIMEOUT_S", "2.5")
    settings = ServiceSettings()  # type: ignore[call-arg, unused-ignore]  # name comes from env
    assert settings.service_name == "svc"
    assert settings.internal_timeout_s == 2.5


@pytest.mark.parametrize(
    "name",
    ["groq_api_key", "groq_api_keys", "x-api-key", "client_secret", "db_password", "accessToken"],
)
def test_secret_fields_are_redacted(name: str) -> None:
    assert redact_processor(None, "info", {name: "s"})[name] == REDACTED


@pytest.mark.parametrize("name", ["prompt_tokens", "completion_tokens", "cache_key"])
def test_non_secret_fields_stay_visible(name: str) -> None:
    assert redact_processor(None, "info", {name: 7})[name] == 7


def test_http_error_keeps_its_headers(client: TestClient) -> None:
    resp = client.post("/app-error")
    assert resp.status_code == 405
    assert resp.headers["Allow"] == "GET"


@pytest.mark.parametrize("bad", ["a" * 129, "has space", "<script>"])
def test_invalid_request_id_is_replaced(client: TestClient, bad: str) -> None:
    resp = client.get("/items/1", headers={"X-Request-ID": bad})
    assert resp.headers["X-Request-ID"] != bad


def test_log_level_is_validated() -> None:
    assert (
        ServiceSettings.model_validate({"service_name": "s", "log_level": "debug"}).log_level
        == "DEBUG"
    )
    with pytest.raises(ValidationError):
        ServiceSettings.model_validate({"service_name": "s", "log_level": "verbose"})


def test_uvicorn_access_log_is_disabled(client: TestClient) -> None:
    assert logging.getLogger("uvicorn.access").disabled
