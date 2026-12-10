import asyncio
import collections
import itertools
import re
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from importlib.resources import files
from typing import Annotated

import httpx
from claimwise_common import AppError, get_logger, install, request_id, timed_stage
from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from prometheus_client import Counter
from pydantic import BaseModel, ConfigDict, Field
from qdrant_client import AsyncQdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from query_api.answer import ABSTAIN_ANSWER, NOT_FOUND, build_messages, resolve_citations
from query_api.llm import LLMError, complete
from query_api.retrieval import Chunk, RetryableStatus, embed_query, search
from query_api.settings import Settings

GREETING = re.compile(
    r"(hi+|hello+|hey+|salam|assalam[ -]?o[ -]?alaikum"
    r"|good (morning|afternoon|evening)|thanks?( you)?)(\s+there)?",
    re.IGNORECASE,
)
GREETING_REPLY = (
    "Hello! Ask me about motor, home, travel or personal accident insurance policies, "
    "for example what is covered, what is excluded, or how to make a claim."
)

SUGGEST_PROMPT = (
    "Write 4 short questions that a policyholder could ask about the document excerpt below and "
    "that the excerpt answers directly. One question per line, no numbering, no extra text."
)
MAX_DOCS = 3
SNIPPET_CHARS = 240
SUGGEST_CHUNKS = 10
SUGGEST_MAX_CHARS = 5000

QUERIES = Counter(
    "rag_queries_total", "Queries by outcome (answered, abstained or greeting)", ["outcome"]
)


class SuggestRequest(BaseModel):
    doc_id: str = Field(min_length=1, max_length=128)


class SuggestResponse(BaseModel):
    questions: list[str]


class QueryRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=1000)
    doc_id: str | None = Field(
        default=None, max_length=128, description="Search only this document"
    )
    doc_ids: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        default_factory=list, max_length=MAX_DOCS, description="Search only these documents"
    )
    include_contexts: bool = Field(
        default=False, description="Also return every retrieved chunk (used by evaluation)"
    )


class Context(BaseModel):
    doc_id: str
    page: int
    text: str


class Source(BaseModel):
    ref: int
    doc_id: str
    page: int
    section: str | None
    score: float
    snippet: str


class DocumentInfo(BaseModel):
    doc_id: str
    policy_type: str
    pages: int
    chunks: int
    system: bool


class QueryResponse(BaseModel):
    request_id: str
    answer: str
    abstained: bool
    sources: list[Source]
    latency_ms: int
    config: dict[str, str | int]
    contexts: list[Context] | None = None


DEMO_PAGE = files("query_api").joinpath("static/index.html").read_text(encoding="utf-8")


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_http(request: Request) -> httpx.AsyncClient:
    client: httpx.AsyncClient = request.app.state.http
    return client


def get_llm_http(request: Request) -> httpx.AsyncClient:
    client: httpx.AsyncClient = request.app.state.llm_http
    return client


def get_llm_keys(request: Request) -> Iterator[str]:
    keys: Iterator[str] = request.app.state.llm_keys
    return keys


def get_qdrant(request: Request) -> AsyncQdrantClient:
    client: AsyncQdrantClient = request.app.state.qdrant
    return client


SettingsDep = Annotated[Settings, Depends(get_settings)]
HttpDep = Annotated[httpx.AsyncClient, Depends(get_http)]
QdrantDep = Annotated[AsyncQdrantClient, Depends(get_qdrant)]
LlmHttpDep = Annotated[httpx.AsyncClient, Depends(get_llm_http)]
LlmKeysDep = Annotated[Iterator[str], Depends(get_llm_keys)]


async def ask_llm(
    messages: list[dict[str, str]],
    http: httpx.AsyncClient,
    keys: Iterator[str],
    settings: Settings,
) -> tuple[str, str]:
    """Reply and the model that gave it: the main model first, then the smaller fallback."""
    attempts = (
        (settings.llm_model, settings.llm_budget_s),
        (settings.llm_fallback_model, settings.llm_fallback_budget_s),
    )
    failure: Exception | None = None
    for model, budget_s in attempts:
        try:
            async with asyncio.timeout(budget_s):
                return await complete(http, keys, messages, model, settings), model
        except (httpx.HTTPError, RetryableStatus, LLMError, TimeoutError) as exc:
            get_logger().error("llm_failed", model=model, error=type(exc).__name__, detail=str(exc))
            failure = exc
    message = "The answer service is busy or unavailable. Please try again shortly."
    raise AppError("llm_unavailable", message, 503) from failure


async def generate(
    question: str,
    chunks: list[Chunk],
    http: httpx.AsyncClient,
    keys: Iterator[str],
    settings: Settings,
) -> tuple[tuple[str, list[Source]] | None, str]:
    """(cited answer and sources, or None to abstain), and the model used."""
    if not chunks or max(c.score for c in chunks) < settings.abstain_score_threshold:
        get_logger().info("abstained", reason="low_score")
        return None, settings.llm_model
    messages, blocks = build_messages(question, chunks, settings.context_max_chars)
    with timed_stage(settings.service_name, "llm"):
        raw, model = await ask_llm(messages, http, keys, settings)
    if NOT_FOUND in raw:
        get_logger().info("abstained", reason="not_found")
        return None, model
    answer, refs = resolve_citations(raw, blocks)
    if not refs:
        get_logger().warning("abstained", reason="no_citation")
        return None, model
    sources = [
        Source(
            ref=n,
            snippet=" ".join(chunks[n - 1].text.split())[:SNIPPET_CHARS],
            **chunks[n - 1].model_dump(exclude={"text"}),
        )
        for n in refs
    ]
    return (answer, sources), model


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
        app.state.llm_http = httpx.AsyncClient(
            base_url=settings.llm_base_url, timeout=settings.llm_timeout_s
        )
        app.state.llm_keys = itertools.cycle(settings.groq_keys)
        yield
        await app.state.http.aclose()
        await app.state.llm_http.aclose()
        await app.state.qdrant.close()

    app = FastAPI(title="query-api", lifespan=lifespan)
    app.state.settings = settings
    install(app, settings)

    @app.get("/", include_in_schema=False)
    def demo_page() -> HTMLResponse:
        return HTMLResponse(DEMO_PAGE)

    @app.get("/documents", response_model=list[DocumentInfo])
    async def list_documents(settings: SettingsDep, qdrant: QdrantDep) -> list[DocumentInfo]:
        """Every indexed document with its page and chunk counts."""
        chunks: collections.Counter[str] = collections.Counter()
        pages: dict[str, int] = {}
        types: dict[str, str] = {}
        offset = None
        try:
            while True:
                points, offset = await qdrant.scroll(
                    settings.qdrant_collection,
                    limit=256,
                    offset=offset,
                    with_payload=["doc_id", "page", "policy_type"],
                )
                for point in points:
                    payload = point.payload or {}
                    doc_id = str(payload["doc_id"])
                    chunks[doc_id] += 1
                    pages[doc_id] = max(pages.get(doc_id, 0), int(payload["page"]))
                    types[doc_id] = str(payload.get("policy_type", "other"))
                if offset is None:
                    break
        except (ResponseHandlingException, UnexpectedResponse) as exc:
            raise AppError("vector_db_unavailable", "Vector database unavailable", 503) from exc
        docs = [
            DocumentInfo(
                doc_id=d,
                policy_type=types[d],
                pages=pages[d],
                chunks=n,
                system=d in settings.system_doc_ids,
            )
            for d, n in chunks.items()
        ]
        return sorted(docs, key=lambda d: (not d.system, d.doc_id))

    @app.get("/documents/{doc_id}", include_in_schema=False)
    def document(doc_id: str, settings: SettingsDep) -> FileResponse:
        root = settings.documents_dir.resolve()
        path = (root / f"{doc_id}.pdf").resolve()
        if path.parent != root or not path.is_file():
            raise AppError("not_found", "Unknown document", 404)
        return FileResponse(path, media_type="application/pdf")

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

    suggestions: dict[str, list[str]] = {}

    @app.post("/suggest", response_model=SuggestResponse)
    async def suggest(
        body: SuggestRequest,
        settings: SettingsDep,
        qdrant: QdrantDep,
        llm_http: LlmHttpDep,
        llm_keys: LlmKeysDep,
    ) -> SuggestResponse:
        """Starter questions generated from the opening chunks of one document, cached per doc."""
        if body.doc_id in suggestions:
            return SuggestResponse(questions=suggestions[body.doc_id])
        try:
            points, _ = await qdrant.scroll(
                settings.qdrant_collection,
                scroll_filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="doc_id", match=models.MatchValue(value=body.doc_id)
                        )
                    ]
                ),
                limit=SUGGEST_CHUNKS * 5,
                with_payload=True,
            )
        except (ResponseHandlingException, UnexpectedResponse) as exc:
            raise AppError("vector_db_unavailable", "Vector database unavailable", 503) from exc
        points.sort(key=lambda p: (p.payload or {}).get("chunk_index", 0))
        excerpt = "\n\n".join(
            str((p.payload or {}).get("text", "")) for p in points[:SUGGEST_CHUNKS]
        )
        if not excerpt.strip():
            raise AppError("not_found", "Document not found", 404)
        messages = [
            {"role": "system", "content": SUGGEST_PROMPT},
            {"role": "user", "content": excerpt[:SUGGEST_MAX_CHARS]},
        ]
        raw, _ = await ask_llm(messages, llm_http, llm_keys, settings)
        lines = (line.strip(" -*\t0123456789.)") for line in raw.splitlines())
        questions = [line for line in lines if line.endswith("?")][:4]
        if questions:
            suggestions[body.doc_id] = questions
        return SuggestResponse(questions=questions)

    @app.post("/query", response_model=QueryResponse)
    async def query(
        body: QueryRequest,
        settings: SettingsDep,
        http: HttpDep,
        qdrant: QdrantDep,
        llm_http: LlmHttpDep,
        llm_keys: LlmKeysDep,
    ) -> QueryResponse:
        start = time.perf_counter()
        question = " ".join(body.question.split())
        if GREETING.fullmatch(question.strip(" !.?")):
            QUERIES.labels("greeting").inc()
            return QueryResponse(
                request_id=request_id(),
                answer=GREETING_REPLY,
                abstained=False,
                sources=[],
                latency_ms=round((time.perf_counter() - start) * 1000),
                config={"top_k": settings.top_k, "model": "none"},
            )
        try:
            with timed_stage(settings.service_name, "embed"):
                async with asyncio.timeout(settings.embedder_budget_s):
                    vector, bm25 = await embed_query(http, question, settings.hybrid)
        except (httpx.HTTPError, RetryableStatus, TimeoutError) as exc:
            raise AppError("embedder_unavailable", "Embedding service unavailable", 503) from exc
        try:
            with timed_stage(settings.service_name, "retrieve"):
                chunks = await search(
                    qdrant,
                    settings.qdrant_collection,
                    vector,
                    question,
                    settings.top_k,
                    settings.per_type_k,
                    body.doc_ids or ([body.doc_id] if body.doc_id else None),
                    bm25,
                    settings.hybrid_pool,
                )
        except (ResponseHandlingException, UnexpectedResponse) as exc:
            raise AppError("vector_db_unavailable", "Vector database unavailable", 503) from exc

        get_logger().info("retrieved", doc_ids=[c.doc_id for c in chunks], hits=len(chunks))
        result, model = await generate(question, chunks, llm_http, llm_keys, settings)
        answer, sources = result or (ABSTAIN_ANSWER, [])
        QUERIES.labels("answered" if result else "abstained").inc()
        return QueryResponse(
            request_id=request_id(),
            answer=answer,
            abstained=result is None,
            sources=sources,
            latency_ms=round((time.perf_counter() - start) * 1000),
            config={
                "top_k": settings.top_k,
                "model": model,
                "retrieval": "hybrid" if settings.hybrid else "dense",
            },
            contexts=[Context(doc_id=c.doc_id, page=c.page, text=c.text) for c in chunks]
            if body.include_contexts
            else None,
        )

    return app
