"""HTTP boundary for starting and reading durable staged CSV runs."""

from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from backend.bulk_storage import BulkStart, StageNotFound, get_bulk_snapshot
from backend.errors import api_error
from backend.services.bulk import BulkCoordinator, BulkModelError
from backend.storage import OperationConflict


router = APIRouter(prefix="/api/v1/runs/bulk", tags=["bulk"])


class BulkStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    operation_key: str = Field(pattern=r"^[A-Za-z0-9_-]{8,128}$")
    staging_id: str
    model_id: str
    expected_model_version: str
    expected_source: Literal["trained", "mock"]

    @field_validator("staging_id", "model_id", "expected_model_version")
    @classmethod
    def validate_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Start values must be nonblank")
        value.encode("utf-8")
        return value


_START_ERRORS = {
    "OPERATION_KEY_CONFLICT": (409, "The operation key is already bound to another submission."),
    "OPERATION_IN_PROGRESS": (409, "The start operation is already in progress."),
    "STAGING_ALREADY_USED": (409, "The validated CSV already belongs to a bulk run."),
    "UNKNOWN_MODEL": (422, "The selected model ID is unknown."),
    "MODEL_UNAVAILABLE": (503, "The selected model is currently unavailable."),
    "MODEL_REVISION_MISMATCH": (409, "The selected model revision, provider or class map has changed."),
}


def _reject_json_constant(_token: str) -> None:
    raise ValueError("Invalid JSON value")


@router.post(
    "",
    status_code=201,
    responses={200: {"description": "Committed Start replay"}},
    openapi_extra={"requestBody": {
        "required": True,
        "content": {"application/json": {"schema": BulkStartRequest.model_json_schema()}},
    }},
)
async def start_bulk(request: Request) -> JSONResponse:
    duplicate_field = False

    def collect_fields(fields: list[tuple[str, object]]) -> dict[str, object]:
        nonlocal duplicate_field
        parsed = dict(fields)
        duplicate_field = duplicate_field or len(parsed) != len(fields)
        return parsed

    try:
        payload = json.loads(
            (await request.body()).decode("utf-8"),
            parse_int=float,
            parse_constant=_reject_json_constant,
            object_pairs_hook=collect_fields,
        )
    except (ValueError, ClientDisconnect, RecursionError):
        return api_error(400, "INVALID_JSON", "Request body must contain valid JSON.")
    if duplicate_field:
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")
    try:
        body = BulkStartRequest.model_validate(payload)
    except ValidationError:
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")

    coordinator: BulkCoordinator = request.app.state.bulk_coordinator
    try:
        snapshot, admitted = await coordinator.start(BulkStart(**body.model_dump()))
    except StageNotFound:
        return api_error(404, "RECORD_NOT_FOUND", "The validated CSV was not found or has expired.")
    except (OperationConflict, BulkModelError) as exc:
        status, message = _START_ERRORS[exc.code]
        return api_error(status, exc.code, message)
    return JSONResponse(snapshot, status_code=201 if admitted else 200)


@router.get("/{run_id}")
async def read_bulk(run_id: str, request: Request) -> JSONResponse:
    coordinator: BulkCoordinator = request.app.state.bulk_coordinator
    snapshot = await run_in_threadpool(get_bulk_snapshot, coordinator.registry.db_path, run_id)
    if snapshot is None:
        return api_error(404, "RECORD_NOT_FOUND", "The requested bulk run was not found.")
    return JSONResponse(snapshot)
