"""Structured error handling for the API."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse


# ── Error definitions ──

ERROR_CODES = {
    "RUN_NOT_FOUND": (404, False),
    "INVALID_REQUEST": (422, False),
    "GATE_MISMATCH": (409, False),
    "FILE_VALIDATION_FAILED": (422, False),
    "WORKFLOW_LOCKED": (409, True),
    "WORKFLOW_FAILED": (500, True),
    "ARTIFACT_NOT_FOUND": (404, False),
    "PATH_TRAVERSAL_REJECTED": (400, False),
    "FILE_TOO_LARGE": (422, False),
    "UNSUPPORTED_FILE_TYPE": (422, False),
    "INTERNAL_ERROR": (500, True),
    "DUPLICATE_REQUEST": (409, False),
    "MISSING_REQUIRED_FILE": (422, False),
}


class ApiError(Exception):
    """Application-level API error with structured response."""

    def __init__(self, code: str, message: str, run_id: str = None,
                 details: dict = None):
        self.code = code
        self.message = message
        self.run_id = run_id
        self.details = details or {}
        status_info = ERROR_CODES.get(code, (500, False))
        self.status_code = status_info[0]
        self.retryable = status_info[1]
        super().__init__(message)


def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
    """FastAPI exception handler for ApiError."""
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "run_id": exc.run_id,
                "retryable": exc.retryable,
                "details": exc.details,
            }
        },
    )


def register_error_handlers(app):
    """Register error handlers on the FastAPI app."""
    app.add_exception_handler(ApiError, api_error_handler)

    @app.exception_handler(Exception)
    async def generic_handler(request: Request, exc: Exception):
        """Catch-all — never return raw stack traces."""
        import traceback
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": "An unexpected error occurred.",
                    "run_id": None,
                    "retryable": True,
                    "details": {"type": type(exc).__name__},
                }
            },
        )
