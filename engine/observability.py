"""Structured JSON logging & FastAPI request observability middleware (Request-ID + latency)."""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON for log aggregators."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in ("request_id", "method", "path", "status", "elapsed_ms"):
            val = getattr(record, key, None)
            if val is not None:
                payload[key] = val
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str | None = None, json_logs: bool | None = None) -> None:
    lvl = (level or os.environ.get("DATASPIRE_LOG_LEVEL", "INFO")).upper()
    use_json = json_logs if json_logs is not None else os.environ.get("DATASPIRE_JSON_LOGS", "0") == "1"
    root = logging.getLogger()
    root.setLevel(getattr(logging, lvl, logging.INFO))
    if not root.handlers:
        handler = logging.StreamHandler()
        root.addHandler(handler)
    fmt = JsonLogFormatter() if use_json else logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    for h in root.handlers:
        h.setFormatter(fmt)


class RequestObservabilityMiddleware(BaseHTTPMiddleware):
    """Attaches X-Request-ID & X-Elapsed-Ms headers and emits structured access logs."""

    def __init__(self, app) -> None:
        super().__init__(app)
        self._log = logging.getLogger("dataspire.http")

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        t0 = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        response.headers["X-Request-ID"] = req_id
        response.headers["X-Elapsed-Ms"] = str(elapsed_ms)
        self._log.info(
            "%s %s -> %s (%.2fms)",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            extra={
                "request_id": req_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "elapsed_ms": elapsed_ms,
            },
        )
        return response
