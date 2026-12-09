"""Stands in for the LLM API so infrastructure load tests do not spend tokens or hit rate limits."""

import asyncio
import random
import time
from typing import Any

from claimwise_common import ServiceSettings, install
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class Settings(ServiceSettings):
    service_name: str = "llm-mock"
    latency_ms: int = 800  # typical LLM generation time
    jitter_ms: int = 300
    error_rate: float = 0.0  # share of requests answered with 429, to test retries
    completion_tokens: int = 120
    chars_per_token: int = 4


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="llm-mock")
    install(app, settings)

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/chat/completions", response_model=None)
    async def chat_completions(request: Request) -> Any:
        body = await request.json()
        if random.random() < settings.error_rate:  # noqa: S311 simulated noise, not security
            return JSONResponse({"error": {"message": "simulated rate limit"}}, status_code=429)
        jitter_ms = random.randint(-settings.jitter_ms, settings.jitter_ms)  # noqa: S311
        delay_ms = max(0, settings.latency_ms + jitter_ms)
        await asyncio.sleep(delay_ms / 1000)
        prompt_chars = sum(len(str(m.get("content", ""))) for m in body.get("messages", []))
        return {
            "id": f"mock-{time.time_ns()}",
            "object": "chat.completion",
            "model": body.get("model", "mock"),
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": "This is a simulated answer based on the policy text [1].",
                    },
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": prompt_chars // settings.chars_per_token,
                "completion_tokens": settings.completion_tokens,
            },
        }

    return app
