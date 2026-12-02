"""Model discovery and readiness endpoints."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
import re
from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, model_validator, field_validator
from pydantic_core import PydanticCustomError

from backend.bulk_storage import get_bulk_snapshot
from backend.config import MAX_REQUEST_TEXT_BYTES, nonblank_utf8_byte_length
from backend.errors import api_error
from backend.services.inference import ModelUnavailableError, PredictionFailedError, run_inference
from backend.services.readiness import STORAGE_UNAVAILABLE
from backend.services.registry import ModelRegistry
from backend.services.simulation import SimulationCoordinator
from backend.storage import (
    OperationConflict,
    PredictionSaveError,
    StorageError,
    get_operation,
    mark_operation_uncommitted,
    mark_operation_uncertain,
    resolve_prediction_operation,
    reserve_operation,
    save_prediction,
    save_tracked_prediction,
)
from core.contracts import MODEL_IDS
from core.request_parser import parse_http_request


logger = logging.getLogger("prism.api")


class PredictionRequest(BaseModel):
    """Strict published body for a single untracked manual prediction."""

    model_config = ConfigDict(extra="forbid")

    model_id: str
    request_text: str
    operation_key: str | None = None
    expected_model_version: str | None = None
    expected_source: Literal["trained", "mock"] | None = None

    @model_validator(mode="after")
    def require_complete_tracking_fields(self) -> "PredictionRequest":
        tracking_values = (self.operation_key, self.expected_model_version, self.expected_source)
        if any(value is not None for value in tracking_values) and not all(
            value is not None for value in tracking_values
        ):
            raise ValueError("tracked prediction fields must be supplied together")
        if self.operation_key is not None and not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", self.operation_key):
            raise ValueError("operation_key must contain 8 to 128 ASCII letters, digits, underscores, or hyphens")
        if self.expected_model_version is not None and not self.expected_model_version.strip():
            raise ValueError("expected_model_version must be nonblank")
        return self

    @field_validator("model_id")
    @classmethod
    def require_model_identifier(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("model_id must be a nonblank string")
        return value

    @field_validator("request_text")
    @classmethod
    def validate_request_text(cls, value: str) -> str:
        byte_length = nonblank_utf8_byte_length(value, field_name="request_text")
        if byte_length > MAX_REQUEST_TEXT_BYTES:
            raise PydanticCustomError(
                "request_too_large", "Request text exceeds the 64 KiB UTF-8 limit."
            )
        return value

router = APIRouter(prefix="/api/v1", tags=["models"])


def _get_registry(request: Request) -> ModelRegistry:
    return request.app.state.registry


def _operation_conflict_response(exc: OperationConflict) -> JSONResponse:
    messages = {
        "OPERATION_KEY_CONFLICT": "The operation key is already bound to another prediction.",
        "OPERATION_IN_PROGRESS": "The prediction operation is active or its outcome is uncertain.",
    }
    return api_error(409, exc.code, messages[exc.code])


@router.get("/models")
async def list_models(request: Request) -> dict[str, object]:
    registry = _get_registry(request)
    return {"models": registry.list_models()}


@router.get("/readiness")
async def get_readiness(request: Request) -> dict[str, object]:
    registry = _get_registry(request)
    readiness = await run_in_threadpool(registry.readiness)
    readiness["active_simulation"] = None
    if readiness["storage"]["status"] == "ready":
        coordinator: SimulationCoordinator = request.app.state.simulation_coordinator
        try:
            readiness["active_simulation"] = await coordinator.read_current(active_only=True)
        except StorageError:
            readiness["storage"] = STORAGE_UNAVAILABLE.to_dict()
    return readiness


@router.post("/predictions")
async def create_prediction(body: PredictionRequest, request: Request) -> JSONResponse:
    registry = _get_registry(request)
    if body.model_id not in MODEL_IDS:
        return api_error(422, "UNKNOWN_MODEL", "The selected model is not supported.")

    tracked = body.operation_key is not None
    input_identity = hashlib.sha256(
        json.dumps([body.model_id, body.request_text], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if tracked:
        try:
            replay = resolve_prediction_operation(
                registry.db_path, operation_key=body.operation_key, input_identity=input_identity,
                model_id=body.model_id, model_revision=body.expected_model_version,
                provider=body.expected_source,
            )
        except OperationConflict as exc:
            return _operation_conflict_response(exc)
        except StorageError:
            return api_error(500, "STORAGE_FAILED", "The request could not be saved or loaded.")
        if replay is not None:
            return JSONResponse(status_code=200, content=replay)

    try:
        entry = registry.get_model(body.model_id)
        if entry.status != "ready" or entry.model_version is None or entry.source is None:
            raise ModelUnavailableError("Selected model is currently unavailable.")
        if tracked and (entry.model_version != body.expected_model_version or entry.source != body.expected_source):
            return api_error(409, "MODEL_REVISION_MISMATCH", "The selected model revision or provider has changed.")
        if tracked:
            reserved = reserve_operation(
                registry.db_path, operation_key=body.operation_key, input_identity=input_identity,
                model_id=body.model_id, model_revision=body.expected_model_version,
                provider=body.expected_source,
                created_at=datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            )
            if reserved is not None:
                return JSONResponse(status_code=200, content=reserved)
        result = await run_in_threadpool(run_inference, entry, body.request_text)
    except ModelUnavailableError:
        return api_error(503, "MODEL_UNAVAILABLE", "The selected model is currently unavailable.")
    except PredictionFailedError:
        if tracked:
            try:
                mark_operation_uncommitted(
                    registry.db_path, body.operation_key,
                    datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                )
            except StorageError:
                logger.error("Failed prediction retry state could not be confirmed")
        return api_error(500, "PREDICTION_FAILED", "Prediction failed while evaluating the request.")
    except OperationConflict as exc:
        return _operation_conflict_response(exc)
    except StorageError:
        return api_error(500, "STORAGE_FAILED", "The request could not be saved or loaded.")
    except Exception:
        logger.error("Prediction execution failed")
        if tracked:
            try:
                mark_operation_uncommitted(
                    registry.db_path, body.operation_key,
                    datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                )
            except StorageError:
                return api_error(500, "STORAGE_FAILED", "The request could not be saved or loaded.")
        return api_error(500, "INTERNAL_ERROR", "The request could not be completed.")

    parsed = parse_http_request(body.request_text)
    parsed_metadata: dict[str, Any] = {
        "method": parsed.method,
        "endpoint": parsed.endpoint,
        "http_version": parsed.http_version,
        "headers": list(parsed.headers),
        "body": parsed.body,
    }
    analyzed_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    try:
        if tracked:
            payload = {**result.to_prediction_dict(), "save_receipt": {
                "save_status": "saved", "request_id": None, "alert_id": None,
                "operation_key": body.operation_key,
            }}
            try:
                saved = save_tracked_prediction(
                    registry.db_path, operation_key=body.operation_key, response=payload,
                    analyzed_at=analyzed_at, model_id=result.model_id,
                    model_revision=result.model_version, provider=result.source,
                    classification=result.classification, class_id=result.class_id,
                    class_label=result.class_label, confidence=result.confidence,
                    inference_time_ms=result.inference_time_ms, request_text=body.request_text,
                    parsed_metadata=json.dumps(parsed_metadata, ensure_ascii=False, separators=(",", ":")),
                )
            except StorageError:
                operation = None
                try:
                    operation = get_operation(registry.db_path, body.operation_key)
                    if operation is not None and operation["state"] == "committed":
                        if isinstance(operation["result"], dict):
                            return JSONResponse(status_code=200, content=operation["result"])
                        operation = None
                    elif operation is not None and operation["state"] == "active":
                        updated_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
                        try:
                            mark_operation_uncommitted(registry.db_path, body.operation_key, updated_at)
                        except StorageError:
                            try:
                                mark_operation_uncertain(registry.db_path, body.operation_key, updated_at)
                            except StorageError:
                                pass
                        operation = get_operation(registry.db_path, body.operation_key)
                except StorageError:
                    updated_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
                    try:
                        mark_operation_uncertain(registry.db_path, body.operation_key, updated_at)
                    except StorageError:
                        pass
                    try:
                        operation = get_operation(registry.db_path, body.operation_key)
                        if operation is not None and operation["state"] == "committed":
                            if isinstance(operation["result"], dict):
                                return JSONResponse(status_code=200, content=operation["result"])
                    except StorageError:
                        operation = None
                save_status = "failed" if (
                    operation is not None
                    and operation["state"] == "failed_uncommitted"
                    and operation["retry_eligible"]
                ) else "unresolved"
                receipt = {
                    "save_status": save_status, "request_id": None, "alert_id": None,
                    "operation_key": body.operation_key,
                }
                return JSONResponse(
                    status_code=200,
                    content={**result.to_prediction_dict(), "save_receipt": receipt},
                )
            payload["save_receipt"].update({"request_id": saved["request_id"], "alert_id": saved["alert_id"]})
            return JSONResponse(status_code=200, content=payload)
        saved = save_prediction(
            registry.db_path,
            analyzed_at=analyzed_at,
            model_id=result.model_id,
            model_revision=result.model_version,
            provider=result.source,
            classification=result.classification,
            class_id=result.class_id,
            class_label=result.class_label,
            confidence=result.confidence,
            inference_time_ms=result.inference_time_ms,
            request_text=body.request_text,
            parsed_metadata=json.dumps(parsed_metadata, ensure_ascii=False, separators=(",", ":")),
        )
        receipt = {
            "save_status": "saved",
            "request_id": saved["request_id"],
            "alert_id": saved["alert_id"],
            "operation_key": None,
        }
    except PredictionSaveError as exc:
        logger.error("Manual prediction save outcome is %s", exc.save_status)
        receipt = {
            "save_status": exc.save_status,
            "request_id": None,
            "alert_id": None,
            "operation_key": None,
        }
    except StorageError:
        return api_error(500, "STORAGE_FAILED", "The request could not be saved or loaded.")

    return JSONResponse(
        status_code=200,
        content={**result.to_prediction_dict(), "save_receipt": receipt},
    )


@router.get("/operations/{operation_key}")
async def get_operation_state(operation_key: str, request: Request) -> JSONResponse:
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", operation_key):
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")
    registry = _get_registry(request)
    try:
        operation = await run_in_threadpool(get_operation, registry.db_path, operation_key)
        if operation is None:
            return api_error(404, "RECORD_NOT_FOUND", "The requested operation was not found.")
        result = operation.get("result")
        if operation["kind"] == "run" and isinstance(result, dict) and result.get("mode") == "simulation":
            run_id = result.get("run_id")
            snapshot = (
                await request.app.state.simulation_coordinator.read_snapshot(run_id)
                if isinstance(run_id, str)
                else None
            )
            if snapshot is None:
                raise StorageError("Committed simulation could not be loaded.")
            operation = {**operation, "kind": "simulation_start", "result": snapshot}
        elif operation["kind"] == "bulk_start" and operation["state"] == "committed":
            run_id = result.get("run_id") if isinstance(result, dict) else None
            snapshot = (
                await run_in_threadpool(get_bulk_snapshot, registry.db_path, run_id)
                if isinstance(run_id, str)
                else None
            )
            if snapshot is None:
                raise StorageError("Committed bulk Start could not be loaded.")
            operation = {**operation, "result": snapshot}
    except StorageError:
        return api_error(500, "STORAGE_FAILED", "The request could not be saved or loaded.")
    return JSONResponse(status_code=200, content=operation)
