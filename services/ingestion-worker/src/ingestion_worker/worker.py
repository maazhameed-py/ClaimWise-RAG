"""Queue consumer. Run: python -m ingestion_worker.worker (one process per replica)."""

import shutil
import signal
import threading
import time
from pathlib import Path

import httpx
import tiktoken
from claimwise_common import configure_logging, get_logger
from claimwise_common.jobs import JobStore
from fastembed import SparseTextEmbedding
from prometheus_client import start_http_server
from qdrant_client import QdrantClient
from redis import Redis
from redis.exceptions import RedisError

from ingestion_worker.indexing import DenseEmbedder
from ingestion_worker.metrics import CHUNKS, DOCUMENTS, JOB_SECONDS, QUEUE_DEPTH
from ingestion_worker.pipeline import BadInput, Indexer, index_pdf
from ingestion_worker.settings import Settings

MAX_ERROR_CHARS = 300
RETRY_PAUSE_S = 2.0


def keep_copy(path: Path, doc_id: str, documents_dir: Path) -> None:
    """Keep the PDF so citations can open it; a failure here must not fail an indexed job."""
    try:
        documents_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, documents_dir / f"{doc_id}.pdf")
    except OSError as exc:
        get_logger().warning("document_copy_failed", doc_id=doc_id, error=repr(exc))


def handle_job(job_id: str, jobs: JobStore, ix: Indexer) -> None:
    """Process one job and record the result. Never raises: one bad job must not stop the loop."""
    log = get_logger().bind(job_id=job_id)
    record = jobs.get(job_id)
    path = ix.settings.uploads_dir / f"{job_id}.pdf"
    if record is None or not path.is_file():
        DOCUMENTS.labels("failed").inc()
        jobs.update(job_id, status="failed", error="job record or uploaded file is missing")
        jobs.dead_letter(job_id, "job record or uploaded file is missing")
        log.error("job_failed", reason="missing_input")
        return

    doc_id = record.get("doc_id", job_id)
    jobs.update(job_id, status="running")
    start = time.perf_counter()
    try:
        outcome = index_pdf(path, doc_id, record.get("policy_type", ""), ix)
    except Exception as exc:  # BadInput, or Qdrant/embedder trouble: record it and move on
        reason = "bad_input" if isinstance(exc, BadInput) else "error"
        error = str(exc)[:MAX_ERROR_CHARS] or type(exc).__name__
        DOCUMENTS.labels("failed").inc()
        jobs.update(job_id, status="failed", error=error)
        jobs.dead_letter(job_id, error)
        log.error("job_failed", doc_id=doc_id, reason=reason, error=error)
    else:
        DOCUMENTS.labels("indexed" if outcome.status == "done" else outcome.status).inc()
        CHUNKS.inc(outcome.chunks)
        keep_copy(path, doc_id, ix.settings.documents_dir)
        jobs.update(job_id, status=outcome.status, chunks=outcome.chunks)
        log.info(
            "duplicate_skipped" if outcome.status == "duplicate_skipped" else "job_done",
            doc_id=doc_id,
            chunks=outcome.chunks,
        )
    finally:
        elapsed = time.perf_counter() - start
        JOB_SECONDS.observe(elapsed)
        path.unlink(missing_ok=True)
        log.info("job_finished", doc_id=doc_id, duration_ms=round(elapsed * 1000))


def run(jobs: JobStore, ix: Indexer, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            QUEUE_DEPTH.set(jobs.queue_depth())
            job_id = jobs.pop(ix.settings.queue_timeout_s)
        except RedisError as exc:  # Redis restarting or briefly unreachable: wait, don't crash
            get_logger().warning("queue_unavailable", error=type(exc).__name__)
            stop.wait(RETRY_PAUSE_S)
            continue
        if job_id is not None:
            handle_job(job_id, jobs, ix)


def main() -> None:
    settings = Settings()
    configure_logging(settings.service_name, settings.log_level)
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    ix = Indexer(
        settings=settings,
        qdrant=QdrantClient(url=settings.qdrant_url, timeout=settings.qdrant_timeout_s),
        embedder=DenseEmbedder(
            httpx.Client(base_url=settings.embedder_url, timeout=settings.embedder_timeout_s),
            settings.embed_request_size,
        ),
        sparse=SparseTextEmbedding(settings.sparse_model, cache_dir=settings.model_cache_dir),
        tokenizer=tiktoken.get_encoding(settings.encoding_name),
    )
    # The socket must wait longer than the blocking pop, or an idle queue raises a read timeout.
    redis = Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_timeout=settings.queue_timeout_s + 10,
        socket_connect_timeout=5,
    )
    jobs = JobStore(redis)
    Path(settings.uploads_dir).mkdir(parents=True, exist_ok=True)
    start_http_server(settings.metrics_port)
    get_logger().info("worker_started", queue_depth=jobs.queue_depth())
    run(jobs, ix, stop)
    get_logger().info("worker_stopped")


if __name__ == "__main__":
    main()
