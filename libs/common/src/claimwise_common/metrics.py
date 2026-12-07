import time
from collections.abc import Iterator
from contextlib import contextmanager

from prometheus_client import Counter, Histogram

REQUESTS = Counter("http_requests_total", "HTTP requests", ["service", "method", "path", "status"])
ERRORS = Counter("http_errors_total", "HTTP 5xx responses", ["service", "method", "path"])
LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency",
    ["service", "method", "path"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 10, 20),
)
STAGE_LATENCY = Histogram(
    "stage_duration_seconds",
    "Latency of a pipeline stage (embed, retrieve, rerank, llm)",
    ["service", "stage"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 20),
)


@contextmanager
def timed_stage(service: str, stage: str) -> Iterator[None]:
    start = time.perf_counter()
    try:
        yield
    finally:
        STAGE_LATENCY.labels(service, stage).observe(time.perf_counter() - start)
