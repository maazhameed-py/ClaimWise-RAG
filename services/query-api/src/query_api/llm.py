from collections.abc import Iterator

import httpx
from claimwise_common import get_logger
from prometheus_client import Counter
from pydantic import BaseModel, ValidationError

from query_api.retrieval import RetryableStatus, upstream_retry
from query_api.settings import Settings

TOKENS = Counter("llm_tokens_total", "LLM tokens used", ["direction"])
COST = Counter("llm_cost_usd_total", "Estimated LLM cost in USD")


class LLMError(Exception):
    """The LLM replied with something that is not a usable answer."""


class _Message(BaseModel):
    content: str


class _Choice(BaseModel):
    message: _Message
    finish_reason: str


class _Usage(BaseModel):
    prompt_tokens: int
    completion_tokens: int


class _Completion(BaseModel):
    choices: list[_Choice]
    usage: _Usage


def _record_usage(usage: _Usage, model: str, settings: Settings) -> None:
    TOKENS.labels("input").inc(usage.prompt_tokens)
    TOKENS.labels("output").inc(usage.completion_tokens)
    price_in, price_out = settings.llm_prices_usd_per_m[model]
    COST.inc((usage.prompt_tokens * price_in + usage.completion_tokens * price_out) / 1_000_000)
    get_logger().info("llm_usage", model=model, **usage.model_dump())


@upstream_retry
async def complete(
    http: httpx.AsyncClient,
    keys: Iterator[str],
    messages: list[dict[str, str]],
    model: str,
    settings: Settings,
) -> str:
    """One chat completion. Every attempt takes the next key, so a retry avoids a limited one."""
    resp = await http.post(
        "/chat/completions",
        headers={"Authorization": f"Bearer {next(keys)}"},
        json={
            "model": model,
            "messages": messages,
            "temperature": 0,
            "max_completion_tokens": settings.llm_max_tokens,
            "reasoning_effort": settings.llm_reasoning_effort,
            "include_reasoning": False,
        },
    )
    if resp.status_code == 429 or resp.status_code >= 500:
        get_logger().warning("llm_retryable_status", status=resp.status_code)
        raise RetryableStatus(str(resp.status_code))
    resp.raise_for_status()
    try:
        completion = _Completion.model_validate_json(resp.content)
        choice = completion.choices[0]
    except (ValidationError, IndexError) as exc:
        raise LLMError("malformed completion") from exc
    _record_usage(completion.usage, model, settings)
    # A cut-off answer may be missing the exclusions that apply, so it is not served.
    if choice.finish_reason != "stop" or not choice.message.content.strip():
        raise LLMError(f"incomplete completion: {choice.finish_reason}")
    return choice.message.content
