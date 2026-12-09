"""One error shape for the whole core API (TR-INT-01, TR-SEC-03).

Every failure, whether raised by a router, by FastAPI's own validation or by an
unexpected exception, leaves the API as::

    {"error": {"code": "...", "message": "...", "details": {...}}}

Handlers never echo request bodies or internals back to the caller.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("petirpulse.core")

_STATUS_CODES = {
    status.HTTP_400_BAD_REQUEST: "bad_request",
    status.HTTP_403_FORBIDDEN: "forbidden",
    status.HTTP_404_NOT_FOUND: "not_found",
    status.HTTP_409_CONFLICT: "conflict",
    status.HTTP_422_UNPROCESSABLE_CONTENT: "validation_error",
    status.HTTP_429_TOO_MANY_REQUESTS: "rate_limited",
    status.HTTP_502_BAD_GATEWAY: "bad_gateway",
    status.HTTP_503_SERVICE_UNAVAILABLE: "service_unavailable",
}


class ApiError(Exception):
    """Raise this from a service or router to answer with the error object."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}
        self.headers = headers or {}


def error_response(
    status_code: int, code: str, message: str, details: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": details or {}}}


def _headers(exc: StarletteHTTPException) -> dict[str, str]:
    return {str(k): str(v) for k, v in (exc.headers or {}).items()}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_response(exc.status_code, exc.code, exc.message, exc.details),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
        # TR-SEC-03: the request was rejected by the pydantic schema. The detail
        # lists the offending fields, never the values that were sent.
        fields = [
            {
                "field": ".".join(str(part) for part in item["loc"][1:]) or str(item["loc"][0]),
                "message": item["msg"],
            }
            for item in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content=error_response(
                422, "validation_error", "request validation failed", {"fields": fields}
            ),
        )

    # Registered on Starlette's base class on purpose: the router raises its own
    # ``starlette.exceptions.HTTPException`` for an unknown route (404) or a wrong
    # method (405), and Starlette matches handlers by the raised class's MRO.
    # FastAPI's ``HTTPException`` derives from it, so both are covered.
    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        message = exc.detail if isinstance(exc.detail, str) else "request failed"
        return JSONResponse(
            status_code=exc.status_code,
            content=error_response(
                exc.status_code,
                _STATUS_CODES.get(exc.status_code, f"http_{exc.status_code}"),
                message,
            ),
            headers=_headers(exc),
        )

    @app.exception_handler(Exception)
    async def _unhandled(_request: Request, exc: Exception) -> JSONResponse:
        # Fail safe: the caller learns nothing about the internals, and the
        # trace goes to the structured log with the request id (TR-OBS-01).
        logger.exception("unhandled error", extra={"error_type": type(exc).__name__})
        return JSONResponse(
            status_code=500,
            content=error_response(500, "internal_error", "internal server error"),
        )


__all__ = ["ApiError", "error_response", "register_exception_handlers"]
