"""Public reads of saved security alerts."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator
from starlette.routing import Match
from starlette.types import Scope

from backend.alert_storage import AlertFilters, read_alerts
from backend.errors import api_error
from backend.saved_records import (
    DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, InvalidSavedScope, Provider, SavedPage, SavedRecordNotFound, SavedScope,
)


class AlertListRoute(APIRoute):
    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        # Pass slash variants through validation instead of redirecting their query strings.
        path = scope.get("path", "")
        if path.endswith("/"):
            scope = {**scope, "path": path.rstrip("/")}
        return super().matches(scope)


router = APIRouter(prefix="/api/v1/alerts", tags=["alerts"], route_class=AlertListRoute)


def _require_ascii_digits(value: object) -> object:
    if isinstance(value, str) and (not value.isascii() or not value.isdecimal()):
        raise ValueError("Expected an unsigned decimal integer.")
    return value


QueryInteger = Annotated[int, BeforeValidator(_require_ascii_digits)]
OpaqueId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")]


class AlertQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_ts: str | None = None
    to_ts: str | None = None
    provider: Provider | None = None
    run_id: OpaqueId | None = None
    as_of_commit_seq: Annotated[QueryInteger, Field(ge=0)] | None = None
    category: str | None = None
    endpoint: OpaqueId | None = None
    include_unknown_endpoint: Literal["true", "false"] | None = None
    page: Annotated[QueryInteger, Field(ge=1)] = 1
    page_size: Annotated[QueryInteger, Field(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE

    @field_validator("category")
    @classmethod
    def validate_category(cls, category: str | None) -> str | None:
        if category is not None and not category.strip():
            raise ValueError("Expected a nonblank category ID.")
        return category


@router.get("")
def list_alerts(request: Request, query: Annotated[AlertQuery, Query()]) -> JSONResponse:
    if len(request.query_params) != len(request.query_params.multi_items()):
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")
    try:
        scope = SavedScope(query.from_ts, query.to_ts, query.provider, query.run_id, query.as_of_commit_seq)
        page = SavedPage(query.page, query.page_size)
        flag = query.include_unknown_endpoint
        filters = AlertFilters(
            category=query.category, endpoint_selector=query.endpoint,
            include_unknown_endpoint=flag == "true" if flag is not None else None,
        )
        return JSONResponse(read_alerts(request.app.state.registry.db_path, scope, page, filters))
    except InvalidSavedScope:
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")
    except SavedRecordNotFound:
        return api_error(404, "RECORD_NOT_FOUND", "The requested saved record was not found.")
