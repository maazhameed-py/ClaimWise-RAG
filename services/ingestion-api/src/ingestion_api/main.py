import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from claimwise_common import AppError, get_logger, install
from claimwise_common.collection import chunk_counts, delete_document
from claimwise_common.jobs import JobStore
from fastapi import Depends, FastAPI, Form, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from redis import Redis
from redis.exceptions import RedisError

from ingestion_api.settings import Settings

PDF_MAGIC = b"%PDF-"
ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,128}")
CHUNK_BYTES = 1024 * 1024


class IngestAccepted(BaseModel):
    job_id: str
    status: str = "queued"


class Deleted(BaseModel):
    doc_id: str
    chunks_removed: int


class IngestStatus(BaseModel):
    job_id: str
    status: str
    doc_id: str | None = None
    chunks: int | None = None
    error: str | None = None


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_jobs(request: Request) -> JobStore:
    jobs: JobStore = request.app.state.jobs
    return jobs


SettingsDep = Annotated[Settings, Depends(get_settings)]
JobsDep = Annotated[JobStore, Depends(get_jobs)]


def default_doc_id(filename: str | None) -> str:
    stem = Path(filename or "").stem
    return re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-")[:128]


async def save_pdf(file: UploadFile, dest: Path, max_bytes: int) -> int:
    """Stream the upload to dest; reject non-PDFs (by magic bytes) and files over max_bytes."""
    size = 0
    try:
        with dest.open("wb") as out:
            while chunk := await file.read(CHUNK_BYTES):
                if size == 0 and not chunk.startswith(PDF_MAGIC):
                    raise AppError("unsupported_media_type", "Only PDF files are accepted", 415)
                size += len(chunk)
                if size > max_bytes:
                    raise AppError("file_too_large", f"File is over {max_bytes} bytes", 413)
                out.write(chunk)
        if size == 0:
            raise AppError("unsupported_media_type", "The file is empty", 415)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return size


def get_qdrant(request: Request) -> QdrantClient:
    client: QdrantClient = request.app.state.qdrant
    return client


QdrantDep = Annotated[QdrantClient, Depends(get_qdrant)]


def create_app(
    settings: Settings | None = None,
    redis: Redis | None = None,
    qdrant: QdrantClient | None = None,
) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings.uploads_dir.mkdir(parents=True, exist_ok=True)
        yield

    app = FastAPI(title="ingestion-api", lifespan=lifespan)
    install(app, settings)
    app.state.settings = settings
    client = redis or Redis.from_url(settings.redis_url, decode_responses=True)
    app.state.jobs = JobStore(client)
    app.state.qdrant = qdrant or QdrantClient(
        url=settings.qdrant_url, timeout=settings.qdrant_timeout_s
    )

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready(jobs: JobsDep) -> JSONResponse:
        try:
            jobs.client.ping()
            ok = settings.uploads_dir.is_dir()
        except RedisError:
            ok = False
        return JSONResponse(
            {"status": "ok" if ok else "unavailable"}, status_code=200 if ok else 503
        )

    @app.post("/ingest", status_code=202, response_model=IngestAccepted)
    async def ingest(
        file: UploadFile,
        jobs: JobsDep,
        settings: SettingsDep,
        qdrant: QdrantDep,
        doc_id: Annotated[str | None, Form()] = None,
        policy_type: Annotated[str | None, Form()] = None,
    ) -> IngestAccepted:
        doc_id = doc_id or default_doc_id(file.filename)
        if not ID_PATTERN.fullmatch(doc_id):
            raise AppError("validation_error", "doc_id must match [A-Za-z0-9._-]{1,128}", 422)
        if policy_type is not None and not ID_PATTERN.fullmatch(policy_type):
            raise AppError("validation_error", "policy_type must match [A-Za-z0-9._-]", 422)

        try:
            counts = await run_in_threadpool(chunk_counts, qdrant, settings.qdrant_collection)
        except (ResponseHandlingException, UnexpectedResponse) as exc:
            raise AppError("vector_db_unavailable", "Vector database unavailable", 503) from exc
        uploaded = set(counts) - set(settings.system_doc_ids)
        if doc_id not in counts and len(uploaded) >= settings.max_uploaded_docs:
            raise AppError(
                "upload_limit",
                f"At most {settings.max_uploaded_docs} uploaded documents are kept. "
                "Delete one first.",
                409,
            )

        job_id = uuid.uuid4().hex
        dest = settings.uploads_dir / f"{job_id}.pdf"
        await save_pdf(file, dest, settings.max_upload_mb * 1024 * 1024)
        fields = {
            "doc_id": doc_id,
            "filename": file.filename or "",
            "policy_type": policy_type or "",
        }
        try:
            jobs.submit(job_id, fields)
        except RedisError as exc:
            dest.unlink(missing_ok=True)
            get_logger().error("queue_unavailable", error=repr(exc))
            raise AppError("queue_unavailable", "Ingestion queue is unavailable", 503) from exc
        get_logger().info("job_queued", job_id=job_id, doc_id=doc_id)
        return IngestAccepted(job_id=job_id)

    @app.delete("/ingest/documents/{doc_id}", response_model=Deleted)
    async def delete_upload(doc_id: str, settings: SettingsDep, qdrant: QdrantDep) -> Deleted:
        """Remove an uploaded document: its chunks and the PDF kept for citations."""
        if not ID_PATTERN.fullmatch(doc_id):
            raise AppError("validation_error", "doc_id must match [A-Za-z0-9._-]{1,128}", 422)
        if doc_id in settings.system_doc_ids:
            raise AppError("forbidden", "The policy documents cannot be deleted", 403)
        try:
            removed = await run_in_threadpool(
                delete_document, qdrant, settings.qdrant_collection, doc_id
            )
        except (ResponseHandlingException, UnexpectedResponse) as exc:
            raise AppError("vector_db_unavailable", "Vector database unavailable", 503) from exc
        pdf = settings.documents_dir / f"{doc_id}.pdf"
        had_pdf = pdf.is_file()
        pdf.unlink(missing_ok=True)
        if not removed and not had_pdf:
            raise AppError("not_found", "Unknown document", 404)
        get_logger().info("document_deleted", doc_id=doc_id, chunks=removed)
        return Deleted(doc_id=doc_id, chunks_removed=removed)

    @app.get("/ingest/{job_id}", response_model=IngestStatus, response_model_exclude_none=True)
    def ingest_status(job_id: str, jobs: JobsDep) -> IngestStatus:
        try:
            record = jobs.get(job_id)
        except RedisError as exc:
            raise AppError("queue_unavailable", "Ingestion queue is unavailable", 503) from exc
        if record is None:
            raise AppError("not_found", "Unknown job_id", 404)
        return IngestStatus(
            job_id=job_id,
            status=record["status"],
            doc_id=record.get("doc_id"),
            chunks=int(record["chunks"]) if "chunks" in record else None,
            error=record.get("error") or None,
        )

    return app
