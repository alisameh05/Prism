"""Safe, stable HTTP error responses for the v1 API."""

from __future__ import annotations

import logging

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.storage import StorageError

logger = logging.getLogger("prism.api")


def api_error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


async def validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    logger.warning("Invalid API request")
    errors = exc.errors()
    malformed_json = any(error.get("type") == "json_invalid" for error in errors)
    if malformed_json:
        return api_error(400, "INVALID_JSON", "Request body must contain valid JSON.")
    if any(error.get("type") == "request_too_large" for error in errors):
        return api_error(413, "REQUEST_TOO_LARGE", "Request text exceeds the 64 KiB UTF-8 limit.")
    return api_error(422, "INVALID_INPUT", "Request input is invalid.")


async def http_error_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if exc.status_code == 404:
        return api_error(404, "RECORD_NOT_FOUND", "The requested API resource was not found.")
    if exc.status_code == 405:
        return api_error(405, "METHOD_NOT_ALLOWED", "The requested method is not allowed.")
    return api_error(exc.status_code, "HTTP_ERROR", "The request could not be completed.")


async def storage_error_handler(_request: Request, _exc: StorageError) -> JSONResponse:
    logger.error("Application storage operation failed")
    return api_error(500, "STORAGE_FAILED", "The request could not be saved or loaded.")
