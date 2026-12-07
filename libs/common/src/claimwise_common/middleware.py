import re
import time
import uuid

import structlog
from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from claimwise_common.errors import install_error_handlers
from claimwise_common.logging import configure_logging, get_logger
from claimwise_common.metrics import ERRORS, LATENCY, REQUESTS
from claimwise_common.settings import ServiceSettings

_VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")


class ObservabilityMiddleware:
    """Request ID, metrics and one JSON access-log line per request."""

    def __init__(self, app: ASGIApp, service: str) -> None:
        self.app = app
        self.service = service

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        rid = Headers(scope=scope).get("x-request-id", "")
        if not _VALID_REQUEST_ID.fullmatch(rid):
            rid = uuid.uuid4().hex
        structlog.contextvars.bind_contextvars(request_id=rid)
        status = 500
        start = time.perf_counter()

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = rid
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            elapsed = time.perf_counter() - start
            route = scope.get("route")
            path = route.path if route else "unmatched"
            method = scope["method"]
            REQUESTS.labels(self.service, method, path, str(status)).inc()
            LATENCY.labels(self.service, method, path).observe(elapsed)
            if status >= 500:
                ERRORS.labels(self.service, method, path).inc()
            get_logger().info(
                "request", method=method, path=path, status=status, latency_ms=round(elapsed * 1000)
            )


def install(app: FastAPI, settings: ServiceSettings) -> None:
    """Wire logging, request ID, metrics, error handlers and /metrics into a service."""
    configure_logging(settings.service_name, settings.log_level)
    install_error_handlers(app)
    app.add_middleware(ObservabilityMiddleware, service=settings.service_name)

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
