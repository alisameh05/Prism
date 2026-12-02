"""Public reads of saved security alerts."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.alert_storage import AlertFilters, read_alert_detail, read_alerts, read_threat_summary
from backend.api.saved_read_route import OpaqueId, QueryInteger, SavedReadRoute, saved_detail_response
from backend.errors import api_error
from backend.saved_records import (
    DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, InvalidSavedScope, Provider, SavedPage, SavedRecordNotFound, SavedScope,
)


router = APIRouter(prefix="/api/v1", route_class=SavedReadRoute)


class AlertScopeQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_ts: str | None = None
    to_ts: str | None = None
    provider: Provider | None = None
    run_id: OpaqueId | None = None
    as_of_commit_seq: Annotated[QueryInteger, Field(ge=0)] | None = None
    category: str | None = None
    endpoint: OpaqueId | None = None
    include_unknown_endpoint: Literal["true", "false"] | None = None

    @field_validator("category")
    @classmethod
    def validate_category(cls, category: str | None) -> str | None:
        if category is not None and not category.strip():
            raise ValueError("Expected a nonblank category ID.")
        return category

    def scope(self) -> SavedScope:
        return SavedScope(self.from_ts, self.to_ts, self.provider, self.run_id, self.as_of_commit_seq)

    def filters(self) -> AlertFilters:
        flag = self.include_unknown_endpoint
        return AlertFilters(self.category, self.endpoint, flag == "true" if flag is not None else None)


class AlertQuery(AlertScopeQuery):
    page: Annotated[QueryInteger, Field(ge=1)] = 1
    page_size: Annotated[QueryInteger, Field(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE


@router.get("/alerts", tags=["alerts"])
def list_alerts(request: Request, query: Annotated[AlertQuery, Query()]) -> JSONResponse:
    if len(request.query_params) != len(request.query_params.multi_items()):
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")
    try:
        scope = query.scope()
        page = SavedPage(query.page, query.page_size)
        return JSONResponse(read_alerts(request.app.state.registry.db_path, scope, page, query.filters()))
    except InvalidSavedScope:
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")
    except SavedRecordNotFound:
        return api_error(404, "RECORD_NOT_FOUND", "The requested saved record was not found.")


@router.get("/alerts/{alert_id}", tags=["alerts"])
def get_alert_detail(request: Request, alert_id: OpaqueId) -> JSONResponse:
    return saved_detail_response(request, alert_id, read_alert_detail)


@router.get("/threats/summary", tags=["threats"])
def get_threat_summary(request: Request, query: Annotated[AlertScopeQuery, Query()]) -> JSONResponse:
    if len(request.query_params) != len(request.query_params.multi_items()):
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")
    try:
        return JSONResponse(read_threat_summary(request.app.state.registry.db_path, query.scope(), query.filters()))
    except InvalidSavedScope:
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")
    except SavedRecordNotFound:
        return api_error(404, "RECORD_NOT_FOUND", "The requested saved record was not found.")
