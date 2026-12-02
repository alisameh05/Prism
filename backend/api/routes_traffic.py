"""Public Live Stream reads of committed simulation predictions."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from backend.api.saved_read_route import OpaqueId, QueryInteger, SavedReadRoute
from backend.errors import api_error
from backend.live_storage import read_live_stream
from backend.saved_records import MAX_PAGE_SIZE, SQLITE_MAX_INTEGER, InvalidSavedScope, SavedRecordNotFound


router = APIRouter(prefix="/api/v1/traffic", tags=["traffic"], route_class=SavedReadRoute)


class LiveStreamQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: OpaqueId | None = None
    after_commit_seq: Annotated[QueryInteger, Field(ge=0, le=SQLITE_MAX_INTEGER)] | None = None
    limit: Annotated[QueryInteger, Field(ge=1, le=MAX_PAGE_SIZE)] = 50
    count_only: Literal["true", "false"] = "false"


@router.get("/live")
def live_stream(request: Request, query: Annotated[LiveStreamQuery, Query()]) -> JSONResponse:
    count_only = query.count_only == "true"
    if (
        len(request.query_params) != len(request.query_params.multi_items())
        or (query.after_commit_seq is not None and query.run_id is None)
        or (count_only and query.after_commit_seq is None)
    ):
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")
    try:
        return JSONResponse(read_live_stream(
            request.app.state.registry.db_path, query.run_id, query.limit,
            after_commit_seq=query.after_commit_seq, count_only=count_only,
        ))
    except InvalidSavedScope:
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")
    except SavedRecordNotFound:
        return api_error(404, "RECORD_NOT_FOUND", "The requested saved record was not found.")
