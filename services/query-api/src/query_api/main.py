import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from claimwise_common import AppError, get_logger, install, request_id, timed_stage
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from qdrant_client import AsyncQdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from query_api.retrieval import RetryableStatus, embed_query, search
from query_api.settings import Settings


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class Source(BaseModel):
    ref: int
    doc_id: str
    page: int
    section: str | None
    score: float


class QueryResponse(BaseModel):
    request_id: str
    answer: str
    abstained: bool
    sources: list[Source]
    latency_ms: int


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_http(request: Request) -> httpx.AsyncClient:
    client: httpx.AsyncClient = request.app.state.http
    return client


def get_qdrant(request: Request) -> AsyncQdrantClient:
    client: AsyncQdrantClient = request.app.state.qdrant
    return client


SettingsDep = Annotated[Settings, Depends(get_settings)]
HttpDep = Annotated[httpx.AsyncClient, Depends(get_http)]
QdrantDep = Annotated[AsyncQdrantClient, Depends(get_qdrant)]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.http = httpx.AsyncClient(
            base_url=settings.embedder_url, timeout=settings.embedder_timeout_s
        )
        app.state.qdrant = AsyncQdrantClient(
            url=settings.qdrant_url, timeout=settings.qdrant_timeout_s
        )
        yield
        await app.state.http.aclose()
        await app.state.qdrant.close()

    app = FastAPI(title="query-api", lifespan=lifespan)
    app.state.settings = settings
    install(app, settings)

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    async def ready(http: HttpDep, qdrant: QdrantDep) -> JSONResponse:
        checks = {"qdrant": "ok", "embedder": "ok"}
        try:
            if not await qdrant.collection_exists(settings.qdrant_collection):
                checks["qdrant"] = "collection_missing"
        except (ResponseHandlingException, UnexpectedResponse):
            checks["qdrant"] = "unavailable"
        try:
            (await http.get("/health/ready")).raise_for_status()
        except httpx.HTTPError:
            checks["embedder"] = "unavailable"
        ok = all(v == "ok" for v in checks.values())
        return JSONResponse(
            {"status": "ok" if ok else "unavailable", "checks": checks},
            status_code=200 if ok else 503,
        )

    @app.post("/query", response_model=QueryResponse)
    async def query(
        body: QueryRequest, settings: SettingsDep, http: HttpDep, qdrant: QdrantDep
    ) -> QueryResponse:
        start = time.perf_counter()
        question = " ".join(body.question.split())
        try:
            with timed_stage(settings.service_name, "embed"):
                async with asyncio.timeout(settings.embedder_budget_s):
                    vector = await embed_query(http, question)
        except (httpx.HTTPError, RetryableStatus, TimeoutError) as exc:
            raise AppError("embedder_unavailable", "Embedding service unavailable", 503) from exc
        try:
            with timed_stage(settings.service_name, "retrieve"):
                chunks = await search(qdrant, settings.qdrant_collection, vector, settings.top_k)
        except (ResponseHandlingException, UnexpectedResponse) as exc:
            raise AppError("vector_db_unavailable", "Vector database unavailable", 503) from exc

        get_logger().info("retrieved", doc_ids=[c.doc_id for c in chunks], hits=len(chunks))
        return QueryResponse(
            request_id=request_id(),
            answer="",
            abstained=False,
            sources=[
                Source(ref=i, doc_id=c.doc_id, page=c.page, section=c.section, score=c.score)
                for i, c in enumerate(chunks, start=1)
            ],
            latency_ms=round((time.perf_counter() - start) * 1000),
        )

    return app
