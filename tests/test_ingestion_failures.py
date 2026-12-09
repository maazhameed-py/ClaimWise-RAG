"""Data failure tests (T9.3.2) against a running stack: docker compose up -d --build.

Run: INGEST_AUTH=user:password pytest tests/test_ingestion_failures.py -m e2e
(INGEST_API_URL is the gateway, default http://127.0.0.1:8080)
"""

import os
import time
import uuid
from collections.abc import Iterator

import httpx
import pymupdf
import pytest

pytestmark = pytest.mark.e2e

API = os.environ.get("INGEST_API_URL", "http://127.0.0.1:8080")
USER, _, PASSWORD = os.environ.get("INGEST_AUTH", "").partition(":")
FINAL = {"done", "duplicate_skipped", "failed"}


@pytest.fixture
def client() -> Iterator[httpx.Client]:
    with httpx.Client(base_url=API, timeout=30, auth=(USER, PASSWORD) if USER else None) as c:
        yield c


def unique_pdf() -> bytes:
    """A new document every run, so the first upload is never a duplicate of an old test."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "SECTION 1 - TEST COVER", fontsize=11)
    for i in range(6):
        page.insert_text((72, 130 + 20 * i), f"Reference {uuid.uuid4()} covers flood damage.")
    return bytes(doc.tobytes())


def wait_final(client: httpx.Client, job_id: str, timeout_s: float = 120) -> dict[str, object]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        body: dict[str, object] = client.get(f"/ingest/{job_id}").json()
        if body["status"] in FINAL:
            return body
        time.sleep(1)
    raise AssertionError(f"job {job_id} did not finish in {timeout_s}s")


@pytest.mark.parametrize("body", [b"plain text, not a pdf", b""])
def test_invalid_upload_is_rejected_with_415(client: httpx.Client, body: bytes) -> None:
    resp = client.post("/ingest", files={"file": ("bad.pdf", body)})
    assert resp.status_code == 415
    assert resp.json()["error"]["code"] == "unsupported_media_type"


def test_duplicate_upload_is_skipped_and_the_service_stays_up(client: httpx.Client) -> None:
    pdf = unique_pdf()
    first = client.post("/ingest", files={"file": ("dup.pdf", pdf)}).json()["job_id"]
    assert wait_final(client, first)["status"] == "done"

    second = client.post("/ingest", files={"file": ("dup-again.pdf", pdf)}).json()["job_id"]
    result = wait_final(client, second)
    assert result["status"] == "duplicate_skipped"
    assert client.get("/health/ready").status_code == 200


def test_encrypted_pdf_fails_cleanly_and_next_job_still_runs(client: httpx.Client) -> None:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 100), "secret " * 30)
    locked = bytes(doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u"))
    bad = client.post("/ingest", files={"file": ("locked.pdf", locked)}).json()["job_id"]
    good = client.post("/ingest", files={"file": ("ok.pdf", unique_pdf())}).json()["job_id"]

    failed = wait_final(client, bad)
    assert failed["status"] == "failed" and "password" in str(failed["error"])
    assert wait_final(client, good)["status"] == "done"
