"""Model discovery and readiness endpoints."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, field_validator
from pydantic_core import PydanticCustomError

from backend.errors import api_error
from backend.services.inference import ModelUnavailableError, PredictionFailedError, run_inference
from backend.services.registry import ModelRegistry
from backend.storage import PredictionSaveError, save_prediction
from core.contracts import MODEL_IDS
from core.request_parser import parse_http_request


logger = logging.getLogger("prism.api")
MAX_REQUEST_TEXT_BYTES = 64 * 1024


class PredictionRequest(BaseModel):
    """Strict published body for a single untracked manual prediction."""

    model_config = ConfigDict(extra="forbid")

    model_id: str
    request_text: str

    @field_validator("model_id")
    @classmethod
    def require_model_identifier(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("model_id must be a nonblank string")
        return value

    @field_validator("request_text")
    @classmethod
    def validate_request_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("request_text must contain a non-whitespace character")
        try:
            byte_length = len(value.encode("utf-8"))
        except UnicodeEncodeError as exc:
            raise ValueError("request_text must be valid UTF-8 text") from exc
        if byte_length > MAX_REQUEST_TEXT_BYTES:
            raise PydanticCustomError(
                "request_too_large", "Request text exceeds the 64 KiB UTF-8 limit."
            )
        return value

router = APIRouter(prefix="/api/v1", tags=["models"])


def _get_registry(request: Request) -> ModelRegistry:
    return request.app.state.registry


@router.get("/models")
async def list_models(request: Request) -> dict[str, object]:
    registry = _get_registry(request)
    return {"models": registry.list_models()}


@router.get("/readiness")
async def get_readiness(request: Request) -> dict[str, object]:
    registry = _get_registry(request)
    return registry.readiness()


@router.post("/predictions")
async def create_prediction(body: PredictionRequest, request: Request) -> JSONResponse:
    registry = _get_registry(request)
    if body.model_id not in MODEL_IDS:
        return api_error(422, "UNKNOWN_MODEL", "The selected model is not supported.")

    try:
        entry = registry.get_model(body.model_id)
        result = run_inference(entry, body.request_text)
    except ModelUnavailableError:
        return api_error(503, "MODEL_UNAVAILABLE", "The selected model is currently unavailable.")
    except PredictionFailedError:
        return api_error(500, "PREDICTION_FAILED", "Prediction failed while evaluating the request.")
    except Exception:
        logger.error("Prediction execution failed")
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

    return JSONResponse(
        status_code=200,
        content={**result.to_prediction_dict(), "save_receipt": receipt},
    )
