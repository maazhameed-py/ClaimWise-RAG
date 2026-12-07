from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from claimwise_common import install, timed_stage
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastembed import TextEmbedding
from prometheus_client import Histogram
from pydantic import BaseModel, Field

from embedder.embedding import Kind, Model, embed
from embedder.settings import Settings

BATCH_SIZE = Histogram(
    "embed_batch_size", "Texts per /embed request", buckets=(1, 2, 4, 8, 16, 32, 64)
)


class EmbedRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=64)
    kind: Kind = "document"


class EmbedResponse(BaseModel):
    model: str
    dim: int
    vectors: list[list[float]]


def load_model(settings: Settings) -> Model:
    return TextEmbedding(
        settings.embed_model, cache_dir=settings.model_cache_dir, threads=settings.embed_threads
    )


def get_model(request: Request) -> Model:
    model: Model = request.app.state.model
    return model


ModelDep = Annotated[Model, Depends(get_model)]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.model = load_model(settings)
        yield

    app = FastAPI(title="embedder", lifespan=lifespan)
    install(app, settings)

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready(request: Request) -> JSONResponse:
        loaded = getattr(request.app.state, "model", None) is not None
        return JSONResponse(
            {
                "status": "ok" if loaded else "unavailable",
                "checks": {"model": "ok" if loaded else "loading"},
            },
            status_code=200 if loaded else 503,
        )

    # Sync handler: FastAPI runs it in a threadpool, so inference doesn't block the event loop.
    @app.post("/embed", response_model=EmbedResponse)
    def embed_texts(body: EmbedRequest, model: ModelDep) -> EmbedResponse:
        BATCH_SIZE.observe(len(body.texts))
        with timed_stage(settings.service_name, "embed"):
            vectors = embed(model, body.texts, body.kind, settings.embed_batch_size)
        return EmbedResponse(model=settings.embed_model, dim=len(vectors[0]), vectors=vectors)

    return app
