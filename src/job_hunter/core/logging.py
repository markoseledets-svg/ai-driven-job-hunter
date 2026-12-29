import contextvars
import json
import logging
import sys
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Literal

ServiceName = Literal["web", "worker", "mcp", "app"]
LogCategory = Literal["auth", "health", "http", "worker", "app"]

_EXTRA_FIELDS = ("method", "path", "status_code", "duration_ms", "client_ip")

run_id_ctx_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("run_id", default=None)
request_id_ctx_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id",
    default=None,
)


@contextmanager
def bind_run_id(run_id: str | None) -> Generator[None]:
    token = run_id_ctx_var.set(run_id)
    try:
        yield
    finally:
        run_id_ctx_var.reset(token)


@contextmanager
def bind_request_id(request_id: str | None) -> Generator[None]:
    token = request_id_ctx_var.set(request_id)
    try:
        yield
    finally:
        request_id_ctx_var.reset(token)


class ContextFilter(logging.Filter):
    def __init__(self, service: ServiceName = "app") -> None:
        super().__init__()
        self._service = service

    def filter(self, record: logging.LogRecord) -> bool:
        run_id = run_id_ctx_var.get()
        request_id = request_id_ctx_var.get()
        record.service = self._service
        record.run_id = run_id
        record.request_id = request_id
        record.run_id_display = run_id or "-"
        record.request_id_display = request_id or "-"
        if getattr(record, "category", None) is None:
            record.category = "worker" if self._service == "worker" else "app"
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "dt": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "service": getattr(record, "service", "app"),
            "category": getattr(record, "category", "app"),
            "logger": record.name,
            "message": record.getMessage(),
        }
        run_id = getattr(record, "run_id", None)
        if run_id is not None:
            payload["run_id"] = str(run_id)
        request_id = getattr(record, "request_id", None)
        if request_id is not None:
            payload["request_id"] = str(request_id)

        for field in _EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(
    level: str = "INFO",
    log_format: Literal["console", "json"] = "console",
    *,
    service: ServiceName = "app",
) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(ContextFilter(service=service))
    if log_format == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter(
                fmt=(
                    "%(asctime)s | %(levelname)-8s | %(service)s | %(category)s | "
                    "run=%(run_id_display)s | req=%(request_id_display)s | "
                    "%(name)s | %(message)s"
                ),
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(level.upper())

    for noisy_logger in ("httpx", "httpcore", "sqlalchemy.engine", "uvicorn.access"):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)
