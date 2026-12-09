import logging
import re
from typing import Any

import structlog
from structlog.typing import EventDict, WrappedLogger

# Anchored at the end of the name, so prompt_tokens and cache_key stay visible.
_SENSITIVE = re.compile(
    r"(api[-_]?keys?|(secret|private|access)[-_]?key|token|secret|password|authorization)$",
    re.IGNORECASE,
)
REDACTED = "[REDACTED]"


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: REDACTED if _SENSITIVE.search(str(k)) else _redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    return value


def redact_processor(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    return dict(_redact(event_dict))


def configure_logging(service: str, level: str = "INFO") -> None:
    """JSON logs to stdout with service, request_id (when bound) and secrets redacted."""

    def add_service(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
        event_dict["service"] = service
        return event_dict

    # The middleware already logs each request as JSON.
    logging.getLogger("uvicorn.access").disabled = True

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            add_service,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True, key="timestamp"),
            structlog.processors.format_exc_info,
            redact_processor,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level.upper())),
        cache_logger_on_first_use=False,
    )


def get_logger() -> structlog.typing.FilteringBoundLogger:
    return structlog.get_logger()  # type: ignore[no-any-return]  # structlog returns Any
