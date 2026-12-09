from collections.abc import Iterator
from pathlib import Path

import pytest
from claimwise_common.jobs import DEAD_KEY, QUEUE_KEY
from fakeredis import FakeRedis
from fastapi.testclient import TestClient
from ingestion_api.main import create_app
from ingestion_api.settings import Settings

PDF = b"%PDF-1.7\n" + b"x" * 100


@pytest.fixture
def redis() -> "FakeRedis":
    return FakeRedis(decode_responses=True)


@pytest.fixture
def client(tmp_path: Path, redis: "FakeRedis") -> Iterator[TestClient]:
    settings = Settings(uploads_dir=tmp_path, max_upload_mb=1)
    with TestClient(create_app(settings, redis)) as c:
        yield c


def test_upload_queues_job_and_status_is_queued(
    client: TestClient, redis: "FakeRedis", tmp_path: Path
) -> None:
    resp = client.post(
        "/ingest", files={"file": ("Motor Policy.pdf", PDF)}, data={"policy_type": "motor"}
    )
    assert resp.status_code == 202
    job_id = resp.json()["job_id"]
    assert resp.json()["status"] == "queued"
    assert redis.lrange(QUEUE_KEY, 0, -1) == [job_id]
    assert (tmp_path / f"{job_id}.pdf").read_bytes() == PDF

    status = client.get(f"/ingest/{job_id}")
    assert status.status_code == 200
    assert status.json() == {"job_id": job_id, "status": "queued", "doc_id": "Motor-Policy"}
    assert redis.hget(f"ingest:job:{job_id}", "policy_type") == "motor"


def test_explicit_doc_id_is_used(client: TestClient) -> None:
    resp = client.post("/ingest", files={"file": ("a.pdf", PDF)}, data={"doc_id": "motor-2026"})
    assert client.get(f"/ingest/{resp.json()['job_id']}").json()["doc_id"] == "motor-2026"


@pytest.mark.parametrize("body", [b"hello, not a pdf", b"", b"\x89PNG\r\n" + b"x" * 50])
def test_non_pdf_is_415_and_nothing_is_stored(
    client: TestClient, redis: "FakeRedis", tmp_path: Path, body: bytes
) -> None:
    resp = client.post("/ingest", files={"file": ("a.pdf", body)})
    assert resp.status_code == 415
    assert resp.json()["error"]["code"] == "unsupported_media_type"
    assert redis.llen(QUEUE_KEY) == 0
    assert list(tmp_path.iterdir()) == []


def test_oversized_file_is_413_and_removed(
    client: TestClient, redis: "FakeRedis", tmp_path: Path
) -> None:
    resp = client.post("/ingest", files={"file": ("a.pdf", PDF + b"x" * 1024 * 1024)})
    assert resp.status_code == 413
    assert redis.llen(QUEUE_KEY) == 0
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("doc_id", ["../etc/passwd", "a b", "x" * 129])
def test_bad_doc_id_is_422(client: TestClient, doc_id: str) -> None:
    resp = client.post("/ingest", files={"file": ("a.pdf", PDF)}, data={"doc_id": doc_id})
    assert resp.status_code == 422


def test_unknown_job_is_404(client: TestClient) -> None:
    resp = client.get("/ingest/nope")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "not_found"


def test_failed_job_reports_error(client: TestClient, redis: "FakeRedis") -> None:
    redis.hset("ingest:job:j1", mapping={"status": "failed", "error": "encrypted", "doc_id": "d"})
    body = client.get("/ingest/j1").json()
    assert body == {"job_id": "j1", "status": "failed", "doc_id": "d", "error": "encrypted"}
    assert redis.llen(DEAD_KEY) == 0


def test_ready_checks_redis(client: TestClient) -> None:
    assert client.get("/health/ready").status_code == 200
