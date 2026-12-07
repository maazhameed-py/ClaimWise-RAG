from collections.abc import Mapping

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from claimwise_common.logging import get_logger


class AppError(Exception):
    """Expected failure with a stable `code`; rendered as the contract's error body."""

    def __init__(self, code: str, message: str, status_code: int = 500) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def request_id() -> str:
    return str(structlog.contextvars.get_contextvars().get("request_id", ""))


def error_response(
    code: str, message: str, status_code: int, headers: Mapping[str, str] | None = None
) -> JSONResponse:
    rid = request_id()
    return JSONResponse(
        {"error": {"code": code, "message": message, "request_id": rid}},
        status_code=status_code,
        headers={**(headers or {}), "X-Request-ID": rid},
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return error_response(exc.code, exc.message, exc.status_code)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return error_response(
            f"http_{exc.status_code}", str(exc.detail), exc.status_code, exc.headers
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        return error_response("validation_error", f"{where}: {first['msg']}", 422)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        get_logger().error("unhandled_exception", error=repr(exc), exc_info=exc)
        return error_response("internal_error", "Internal server error", 500)
