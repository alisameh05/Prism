"""Verified simulation admission and durable status routes."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
import hashlib
import json
import re
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel, BeforeValidator, ConfigDict, field_validator
from starlette.concurrency import run_in_threadpool

from backend.errors import api_error
from backend.services.registry import ModelRegistry
from backend.services.simulation import SimulationCoordinator
from backend.storage import (
    OperationConflict,
    StorageError,
    resolve_simulation_start,
)
from core.contracts import MODEL_IDS


class _SimulationJsonRequest(Request):
    async def json(self) -> object:
        # Rates are the only numeric fields. Float decoding lets the common
        # validator reject huge integers just like overflowing exponents.
        return json.loads(await self.body(), parse_int=float)


class _SimulationRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def handle_simulation(request: Request) -> Response:
            return await handle(_SimulationJsonRequest(request.scope, request.receive))

        return handle_simulation


router = APIRouter(prefix="/api/v1/runs/simulation", tags=["simulation"], route_class=_SimulationRoute)


def _validate_rate(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("requests_per_second must be a finite number")
    if not 0.5 <= value <= 10.0:
        raise ValueError("requests_per_second is outside the supported range")
    return float(value)


SimulationRate = Annotated[float, BeforeValidator(_validate_rate)]


class SimulationStartRequest(BaseModel):
    """Strict input contract for a verified simulation start."""

    model_config = ConfigDict(extra="forbid")

    operation_key: str
    model_id: str
    expected_model_version: str
    expected_source: Literal["trained", "mock"]
    requests_per_second: SimulationRate = 2.0

    @field_validator("operation_key")
    @classmethod
    def validate_operation_key(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", value, flags=re.ASCII):
            raise ValueError("operation_key must contain 8 to 128 ASCII letters, digits, underscores, or hyphens")
        return value

    @field_validator("model_id")
    @classmethod
    def validate_model_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("model_id must be nonblank")
        return value

    @field_validator("expected_model_version")
    @classmethod
    def validate_expected_model_version(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("expected_model_version must be nonblank")
        return value


class SimulationControlRequest(BaseModel):
    """Strict input contract for simulation lifecycle actions."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["pause", "resume", "stop"]


class SimulationSpeedRequest(BaseModel):
    """Strict input contract for changing the future scheduling rate."""

    model_config = ConfigDict(extra="forbid")
    action: Literal["set_speed"]
    requests_per_second: SimulationRate


def _conflict(exc: OperationConflict) -> JSONResponse:
    messages = {
        "OPERATION_KEY_CONFLICT": "The operation key is already bound to another start.",
        "OPERATION_IN_PROGRESS": "The start operation is already in progress.",
        "RUN_ALREADY_ACTIVE": "A simulation is already active.",
        "INVALID_RUN_TRANSITION": "The requested control is not valid for the current run state.",
    }
    return api_error(409, exc.code, messages[exc.code])


@router.post("")
async def start_simulation(body: SimulationStartRequest, request: Request) -> JSONResponse:
    registry: ModelRegistry = request.app.state.registry
    coordinator: SimulationCoordinator = request.app.state.simulation_coordinator
    input_identity = hashlib.sha256(
        json.dumps(["simulation_start", body.requests_per_second], separators=(",", ":")).encode("ascii")
    ).hexdigest()
    try:
        replay = await run_in_threadpool(
            resolve_simulation_start,
            registry.db_path,
            operation_key=body.operation_key,
            input_identity=input_identity,
            model_id=body.model_id,
            model_revision=body.expected_model_version,
            provider=body.expected_source,
        )
    except OperationConflict as exc:
        return _conflict(exc)
    except StorageError:
        return api_error(500, "STORAGE_FAILED", "The request could not be saved or loaded.")
    if replay is not None:
        return await _replay_response(coordinator, replay)

    if body.model_id not in MODEL_IDS:
        return api_error(422, "UNKNOWN_MODEL", "The selected model is not supported.")
    try:
        model = registry.get_model(body.model_id)
    except KeyError:
        return api_error(422, "UNKNOWN_MODEL", "The selected model is not supported.")
    if (
        model.status != "ready"
        or model.model_version is None
        or model.source is None
        or (model.source == "trained" and (model.handle is None or model.preprocessor is None))
    ):
        return api_error(503, "MODEL_UNAVAILABLE", "The selected model is currently unavailable.")
    if model.model_version != body.expected_model_version or model.source != body.expected_source:
        return api_error(409, "MODEL_REVISION_MISMATCH", "The selected model revision or provider has changed.")

    validation = await run_in_threadpool(registry.validate_sample_pack)
    if validation.snapshot is None or registry.bundle_id is None:
        return api_error(503, "SAMPLE_PACK_UNAVAILABLE", "The verified sample pack is currently unavailable.")
    pack = validation.snapshot
    try:
        snapshot, admitted = await coordinator.admit_and_start(
            operation_key=body.operation_key,
            input_identity=input_identity,
            model=model,
            pack=pack,
            rate=body.requests_per_second,
        )
    except OperationConflict as exc:
        return _conflict(exc)
    except StorageError:
        return api_error(500, "STORAGE_FAILED", "The request could not be saved or loaded.")
    if admitted:
        return JSONResponse(status_code=201, content=snapshot)
    return await _replay_response(coordinator, snapshot)


async def _replay_response(coordinator: SimulationCoordinator, replay: dict[str, object]) -> JSONResponse:
    snapshot = await coordinator.read_snapshot(str(replay["run_id"]), replay=replay)
    if snapshot is None:
        raise StorageError("Committed simulation could not be loaded.")
    return JSONResponse(status_code=200, content=snapshot)


@router.get("/current")
async def read_current_simulation(request: Request) -> JSONResponse:
    coordinator: SimulationCoordinator = request.app.state.simulation_coordinator
    return JSONResponse(content=await coordinator.read_current())


@router.get("/{run_id}")
async def read_simulation(run_id: str, request: Request) -> JSONResponse:
    coordinator: SimulationCoordinator = request.app.state.simulation_coordinator
    try:
        snapshot = await coordinator.read_snapshot(run_id)
    except StorageError:
        return api_error(500, "STORAGE_FAILED", "The request could not be saved or loaded.")
    if snapshot is None:
        return api_error(404, "RECORD_NOT_FOUND", "The requested simulation was not found.")
    return JSONResponse(status_code=200, content=snapshot)


@router.patch("/{run_id}")
async def control_simulation_run(
    run_id: str,
    body: Annotated[SimulationControlRequest | SimulationSpeedRequest, Body(discriminator="action")],
    request: Request,
) -> JSONResponse:
    coordinator: SimulationCoordinator = request.app.state.simulation_coordinator
    try:
        snapshot = await coordinator.control(
            run_id,
            body.action,
            rate=body.requests_per_second if isinstance(body, SimulationSpeedRequest) else None,
        )
    except OperationConflict as exc:
        return _conflict(exc)
    except StorageError:
        return api_error(500, "STORAGE_FAILED", "The request could not be saved or loaded.")
    if snapshot is None:
        return api_error(404, "RECORD_NOT_FOUND", "The requested simulation was not found.")
    return JSONResponse(status_code=200, content=snapshot)
