import json
import threading
from collections.abc import Iterable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pymupdf
import pytest
from claimwise_common.collection import DENSE, ensure_collection
from claimwise_common.jobs import DEAD_KEY, JobStore
from fakeredis import FakeRedis
from ingestion_worker import worker
from ingestion_worker.indexing import DenseEmbedder, point_id
from ingestion_worker.metrics import DOCUMENTS
from ingestion_worker.pipeline import BadInput, Indexer, index_pdf, infer_policy_type
from ingestion_worker.settings import Settings
from ingestion_worker.worker import handle_job
from qdrant_client import QdrantClient
from redis import exceptions as redis_errors

DIM = 384
BODY = "The Company will pay for loss or damage to the insured vehicle caused by flood."


class WordTokenizer:
    def __init__(self) -> None:
        self.vocab: list[str] = []

    def encode(self, text: str) -> list[int]:
        ids = []
        for word in text.split():
            self.vocab.append(word)
            ids.append(len(self.vocab) - 1)
        return ids

    def decode(self, tokens: list[int]) -> str:
        return " ".join(self.vocab[t] for t in tokens)


class FakeSparse:
    def embed(self, documents: list[str]) -> Iterable[Any]:
        return [SimpleNamespace(indices=[1, 2], values=[0.5, 0.25]) for _ in documents]


class FakeEmbedderServer:
    """Stands in for the embedder service; `fail` makes the next N calls answer 503."""

    def __init__(self) -> None:
        self.calls = 0
        self.fail = 0
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("embedder is down")
        self.calls += 1
        if self.fail > 0:
            self.fail -= 1
            return httpx.Response(503)
        texts = json.loads(request.read())["texts"]
        return httpx.Response(200, json={"vectors": [[0.1] * DIM for _ in texts]})


def write_pdf(path: Path, pages: int = 2) -> None:
    doc = pymupdf.open()
    for n in range(1, pages + 1):
        page = doc.new_page()
        page.insert_text((72, 100), f"SECTION {n} - LOSS OR DAMAGE", fontsize=11)
        for i in range(8):
            page.insert_text((72, 130 + 20 * i), f"{BODY} Clause {n}.{i}.", fontsize=10)
    doc.save(path)


@pytest.fixture
def embedder_server() -> FakeEmbedderServer:
    return FakeEmbedderServer()


@pytest.fixture
def ix(tmp_path: Path, embedder_server: FakeEmbedderServer) -> Indexer:
    settings = Settings(
        ocr_enabled=False, uploads_dir=tmp_path, documents_dir=tmp_path / "docs", chunk_size=40
    )
    qdrant = QdrantClient(":memory:")
    ensure_collection(qdrant, settings.qdrant_collection, DIM)
    http = httpx.Client(base_url="http://embedder", transport=httpx.MockTransport(embedder_server))
    return Indexer(settings, qdrant, DenseEmbedder(http, 4), FakeSparse(), WordTokenizer())


@pytest.fixture
def jobs() -> JobStore:
    return JobStore(FakeRedis(decode_responses=True))


def submit(jobs: JobStore, ix: Indexer, job_id: str, body: bytes | None, **fields: str) -> None:
    if body is not None:
        (ix.settings.uploads_dir / f"{job_id}.pdf").write_bytes(body)
    jobs.submit(job_id, {"doc_id": fields.pop("doc_id", job_id), "policy_type": "", **fields})


def pdf_bytes(tmp_path: Path, name: str = "ok.pdf", pages: int = 2) -> bytes:
    write_pdf(tmp_path / name, pages)
    return (tmp_path / name).read_bytes()


def count(ix: Indexer) -> int:
    return ix.qdrant.count(ix.settings.qdrant_collection, exact=True).count


def test_pdf_is_indexed_with_payload_and_deterministic_ids(tmp_path: Path, ix: Indexer) -> None:
    write_pdf(tmp_path / "Motor-Policy.pdf")
    out = index_pdf(tmp_path / "Motor-Policy.pdf", "Motor-Policy", "", ix)

    assert out.status == "done" and out.chunks > 1
    assert count(ix) == out.chunks
    points, _ = ix.qdrant.scroll(ix.settings.qdrant_collection, limit=100, with_vectors=True)
    payload = points[0].payload
    assert payload is not None
    assert payload["doc_id"] == "Motor-Policy" and payload["policy_type"] == "motor"
    assert payload["doc_version"] == 1 and payload["page"] in (1, 2)
    assert {str(p.id) for p in points} == {
        point_id(payload["doc_hash"], i) for i in range(out.chunks)
    }
    vectors = points[0].vector
    assert isinstance(vectors, dict) and DENSE in vectors and "sparse" in vectors


def test_same_file_is_skipped_as_duplicate_without_embedding(
    tmp_path: Path, ix: Indexer, embedder_server: FakeEmbedderServer
) -> None:
    write_pdf(tmp_path / "a.pdf")
    first = index_pdf(tmp_path / "a.pdf", "a", "motor", ix)
    calls = embedder_server.calls
    again = index_pdf(tmp_path / "a.pdf", "other-name", "motor", ix)

    assert again.status == "duplicate_skipped" and again.chunks == 0
    assert embedder_server.calls == calls
    assert count(ix) == first.chunks


def test_retry_after_transient_embedder_error_does_not_duplicate(
    tmp_path: Path, ix: Indexer, embedder_server: FakeEmbedderServer
) -> None:
    write_pdf(tmp_path / "a.pdf")
    embedder_server.fail = 2  # two 503s, then success: tenacity retries inside the call
    first = index_pdf(tmp_path / "a.pdf", "a", "motor", ix)
    assert count(ix) == first.chunks


def test_explicit_policy_type_wins_over_inference(tmp_path: Path, ix: Indexer) -> None:
    write_pdf(tmp_path / "a.pdf")
    index_pdf(tmp_path / "a.pdf", "Motor-Policy", "travel", ix)
    points, _ = ix.qdrant.scroll(ix.settings.qdrant_collection, limit=1)
    assert points[0].payload is not None and points[0].payload["policy_type"] == "travel"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Motor-Insurance-Policy-Wording", "motor"),
        ("Personal-Accident-Insurance", "personal_accident"),
        ("Domestic-Air-Travel-Policy", "travel"),
        ("Home-Insurance", "home"),
        ("Policy-Wording-ScheduleEx.-Countries", "other"),
    ],
)
def test_infer_policy_type(name: str, expected: str) -> None:
    assert infer_policy_type(name) == expected


def encrypted_pdf(path: Path) -> None:
    write_pdf(path)
    doc = pymupdf.open(path)
    doc.save(
        path.with_name("enc.pdf"), encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u"
    )


def blank_pdf(path: Path) -> None:
    doc = pymupdf.open()
    doc.new_page()
    doc.save(path)


@pytest.mark.parametrize(
    ("kind", "message"),
    [
        ("text", "not a readable PDF"),
        ("empty", "empty file"),
        ("truncated", "not a readable PDF"),
        ("encrypted", "password-protected"),
        ("blank", "no extractable text"),
    ],
)
def test_bad_files_raise_bad_input(tmp_path: Path, ix: Indexer, kind: str, message: str) -> None:
    path = tmp_path / "bad.pdf"
    if kind == "text":
        path.write_bytes(b"this is plain text, not a pdf")
    elif kind == "empty":
        path.write_bytes(b"")
    elif kind == "truncated":
        write_pdf(tmp_path / "good.pdf")
        path.write_bytes((tmp_path / "good.pdf").read_bytes()[:150])
    elif kind == "encrypted":
        encrypted_pdf(tmp_path / "src.pdf")
        path = tmp_path / "enc.pdf"
    else:
        blank_pdf(path)

    with pytest.raises(BadInput, match=message):
        index_pdf(path, "bad", "", ix)
    assert count(ix) == 0


def test_bad_job_is_dead_lettered_and_the_next_job_still_runs(
    tmp_path: Path, ix: Indexer, jobs: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    submit(jobs, ix, "bad1", b"not a pdf at all")
    submit(jobs, ix, "good1", pdf_bytes(tmp_path))
    failed_before = DOCUMENTS.labels("failed")._value.get()

    stop = threading.Event()
    handled: list[str] = []
    original = worker.handle_job

    def stop_when_drained(job_id: str, store: JobStore, indexer: Indexer) -> None:
        original(job_id, store, indexer)
        handled.append(job_id)
        if store.queue_depth() == 0:
            stop.set()

    monkeypatch.setattr(worker, "handle_job", stop_when_drained)
    worker.run(jobs, ix, stop)

    assert handled == ["bad1", "good1"]
    bad = jobs.get("bad1")
    assert bad is not None and bad["status"] == "failed"
    assert bad["error"].startswith("not a readable PDF")
    good = jobs.get("good1")
    assert good is not None and good["status"] == "done" and int(good["chunks"]) > 0
    assert jobs.client.llen(DEAD_KEY) == 1
    assert DOCUMENTS.labels("failed")._value.get() == failed_before + 1


def test_uploaded_file_is_removed_after_the_job(
    tmp_path: Path, ix: Indexer, jobs: JobStore
) -> None:
    submit(jobs, ix, "j1", pdf_bytes(tmp_path, "src.pdf"))
    job_id = jobs.pop(1)
    assert job_id == "j1"
    handle_job(job_id, jobs, ix)
    assert not (ix.settings.uploads_dir / "j1.pdf").exists()


def test_duplicate_job_reports_duplicate_skipped(
    tmp_path: Path, ix: Indexer, jobs: JobStore
) -> None:
    body = pdf_bytes(tmp_path, "src.pdf")
    for job_id in ("j1", "j2"):
        submit(jobs, ix, job_id, body)
        handle_job(str(jobs.pop(1)), jobs, ix)
    first, second = jobs.get("j1"), jobs.get("j2")
    assert first is not None and second is not None
    assert first["status"] == "done" and second["status"] == "duplicate_skipped"
    assert count(ix) == int(first["chunks"])


def test_embedder_down_fails_the_job_but_not_the_worker(
    tmp_path: Path, ix: Indexer, jobs: JobStore, embedder_server: FakeEmbedderServer
) -> None:
    embedder_server.down = True
    submit(jobs, ix, "j1", pdf_bytes(tmp_path, "src.pdf"))
    handle_job(str(jobs.pop(1)), jobs, ix)
    rec = jobs.get("j1")
    assert rec is not None and rec["status"] == "failed" and rec["error"]
    assert count(ix) == 0

    embedder_server.down = False  # re-submitting the same file now succeeds (no partial state)
    submit(jobs, ix, "j2", pdf_bytes(tmp_path, "src.pdf"))
    handle_job(str(jobs.pop(1)), jobs, ix)
    rec2 = jobs.get("j2")
    assert rec2 is not None and rec2["status"] == "done"


def test_missing_upload_file_is_a_failed_job(ix: Indexer, jobs: JobStore) -> None:
    submit(jobs, ix, "ghost", None)
    handle_job(str(jobs.pop(1)), jobs, ix)
    rec = jobs.get("ghost")
    assert rec is not None and rec["status"] == "failed"


def test_loop_survives_redis_errors_and_keeps_working(
    tmp_path: Path, ix: Indexer, jobs: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    submit(jobs, ix, "j1", pdf_bytes(tmp_path, "src.pdf"))
    monkeypatch.setattr(worker, "RETRY_PAUSE_S", 0.01)
    real_pop = jobs.pop
    calls = {"n": 0}

    def flaky_pop(timeout_s: int) -> str | None:
        calls["n"] += 1
        if calls["n"] <= 2:
            raise redis_errors.TimeoutError("Timeout reading from redis:6379")
        return real_pop(timeout_s)

    stop = threading.Event()
    original = worker.handle_job

    def stop_after(job_id: str, store: JobStore, indexer: Indexer) -> None:
        original(job_id, store, indexer)
        stop.set()

    monkeypatch.setattr(jobs, "pop", flaky_pop)
    monkeypatch.setattr(worker, "handle_job", stop_after)
    worker.run(jobs, ix, stop)

    rec = jobs.get("j1")
    assert calls["n"] == 3 and rec is not None and rec["status"] == "done"


def test_indexed_pdf_is_kept_for_citations_and_failed_one_is_not(
    tmp_path: Path, ix: Indexer, jobs: JobStore
) -> None:
    body = pdf_bytes(tmp_path, "src.pdf")
    submit(jobs, ix, "ok", body, doc_id="Good-Doc")
    submit(jobs, ix, "bad", b"not a pdf", doc_id="Bad-Doc")
    for _ in range(2):
        handle_job(str(jobs.pop(1)), jobs, ix)
    assert (ix.settings.documents_dir / "Good-Doc.pdf").read_bytes() == body
    assert not (ix.settings.documents_dir / "Bad-Doc.pdf").exists()
