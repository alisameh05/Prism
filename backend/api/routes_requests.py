"""Public Request History and saved request detail reads."""

import json
from typing import Annotated

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from backend.api.saved_read_route import OpaqueId, SavedReadRoute, saved_detail_response
from backend.errors import api_error
from backend.request_storage import (
    RequestFilters, RequestMode, RequestSort, SortOrder, Verdict, read_request_detail, read_request_history,
)
from backend.saved_records import (
    DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, SQLITE_MAX_INTEGER, InvalidSavedScope, Provider, SavedPage, SavedRecordNotFound,
    SavedScope,
)
from core.contracts import MODEL_IDS


router = APIRouter(prefix="/api/v1/requests", tags=["requests"], route_class=SavedReadRoute)
_MAX_SEARCH_BYTES = 1024


class RequestHistoryQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    search: str | None = None
    from_ts: str | None = None
    to_ts: str | None = None
    mode: RequestMode | None = None
    model_id: str | None = None
    verdict: Verdict | None = None
    category: str | None = None
    provider: Provider | None = None
    run_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")] | None = None
    sort_by: RequestSort = "timestamp"
    sort_order: SortOrder = "desc"
    page: Annotated[int, Field(ge=1)] = 1
    page_size: Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE
    as_of_commit_seq: Annotated[int, Field(ge=0)] | None = None

    @field_validator("search")
    @classmethod
    def validate_search(cls, search: str | None) -> str | None:
        if search is None:
            return None
        if len(search.encode("utf-8")) > _MAX_SEARCH_BYTES:
            raise ValueError("Search exceeds the UTF-8 byte limit.")
        return search.strip() or None

    @field_validator("model_id")
    @classmethod
    def validate_model_id(cls, model_id: str | None) -> str | None:
        if model_id is not None and model_id not in MODEL_IDS:
            raise ValueError("Expected a supported model ID.")
        return model_id

    @field_validator("category", "run_id")
    @classmethod
    def validate_filter_id(cls, value: str | None) -> str | None:
        if value is not None:
            if not value.strip():
                raise ValueError("Expected a nonblank ID.")
            value.encode("utf-8")
        return value


def _reject_json_constant(_token: str) -> None:
    raise ValueError("Invalid JSON value.")


def _parse_json_integer(token: str) -> int:
    # Even at page_size=1, any integer this long is outside the supported range.
    return SQLITE_MAX_INTEGER + 2 if len(token) > 20 else int(token)


@router.post("/query", openapi_extra={"requestBody": {
    "required": True, "content": {"application/json": {"schema": RequestHistoryQuery.model_json_schema()}},
}})
async def query_requests(request: Request) -> JSONResponse:
    content_types = request.headers.getlist("content-type")
    if len(content_types) != 1 or content_types[0].split(";", 1)[0].strip().lower() != "application/json":
        return api_error(415, "UNSUPPORTED_MEDIA_TYPE", "Send an application/json request body.")
    if request.query_params:
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")

    duplicate_field = False

    def collect_fields(fields: list[tuple[str, object]]) -> dict[str, object]:
        nonlocal duplicate_field
        parsed = dict(fields)
        duplicate_field = duplicate_field or len(parsed) != len(fields)
        return parsed

    try:
        payload = json.loads(
            (await request.body()).decode("utf-8"),
            parse_constant=_reject_json_constant,
            parse_int=_parse_json_integer,
            object_pairs_hook=collect_fields,
        )
    except (ValueError, ClientDisconnect, RecursionError):
        return api_error(400, "INVALID_JSON", "Request body must contain valid JSON.")
    if duplicate_field:
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")

    try:
        query = RequestHistoryQuery.model_validate(payload)
        scope = SavedScope(query.from_ts, query.to_ts, query.provider, query.run_id, query.as_of_commit_seq)
        page = SavedPage(query.page, query.page_size)
        filters = RequestFilters(query.search, query.mode, query.model_id, query.verdict, query.category)
        result = await run_in_threadpool(
            read_request_history, request.app.state.registry.db_path, scope, page, filters, query.sort_by, query.sort_order,
        )
    except (ValidationError, InvalidSavedScope):
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")
    except SavedRecordNotFound:
        return api_error(404, "RECORD_NOT_FOUND", "The requested saved record was not found.")
    return JSONResponse(result)


@router.get("/{request_id}")
def get_request_detail(request: Request, request_id: OpaqueId) -> JSONResponse:
    return saved_detail_response(request, request_id, read_request_detail)
