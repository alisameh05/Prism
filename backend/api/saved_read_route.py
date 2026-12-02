"""Shared routing and response handling for saved reads."""

from pathlib import Path
from typing import Annotated, Callable

from fastapi import Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BeforeValidator, Field
from starlette.routing import Match
from starlette.types import Scope

from backend.errors import api_error
from backend.saved_records import SavedRecordNotFound
from backend.storage import StorageError


def _require_ascii_digits(value: object) -> object:
    if isinstance(value, str) and (not value.isascii() or not value.isdecimal()):
        raise ValueError("Expected an unsigned decimal integer.")
    return value


QueryInteger = Annotated[int, BeforeValidator(_require_ascii_digits)]
OpaqueId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")]


class SavedReadRoute(APIRoute):
    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        # Validate slash variants directly so redirects cannot include supplied query strings.
        path = scope.get("path", "")
        if path.endswith("/"):
            scope = {**scope, "path": path.rstrip("/")}
        return super().matches(scope)


def saved_detail_response(
    request: Request, record_id: str, read: Callable[[Path, str], dict[str, object]],
) -> JSONResponse:
    # Routing decodes and strips trailing slashes before it validates the ID segment.
    raw_path = request.scope.get("raw_path") or b""
    if b"%2f" in raw_path.lower():
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")
    try:
        detail = read(request.app.state.registry.db_path, record_id)
    except SavedRecordNotFound:
        return api_error(404, "RECORD_NOT_FOUND", "The requested saved record was not found.")
    try:
        return JSONResponse(detail)
    except (TypeError, ValueError) as exc:
        raise StorageError("Saved detail contains an unreadable value.") from exc
