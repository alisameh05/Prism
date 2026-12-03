"""Overview of saved activity, recent alerts, and demo readiness."""

import json
import logging
from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from backend.api.saved_read_route import OpaqueId, QueryInteger, SavedReadRoute
from backend.errors import api_error
from backend.overview_storage import read_overview_saved
from backend.saved_records import SQLITE_MAX_INTEGER, InvalidSavedScope, Provider, SavedRecordNotFound, SavedScope
from backend.services.benchmark_evidence import EVIDENCE_UNAVAILABLE
from backend.services.readiness import ReadinessReason, read_readiness
from backend.services.registry import ModelRegistry
from core.contracts import MODEL_IDS


router = APIRouter(prefix="/api/v1", tags=["overview"], route_class=SavedReadRoute)
logger = logging.getLogger("prism.api")


class OverviewQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_ts: str | None = None
    to_ts: str | None = None
    provider: Provider | None = None
    run_id: OpaqueId | None = None
    as_of_commit_seq: Annotated[QueryInteger, Field(ge=0, le=SQLITE_MAX_INTEGER)] | None = None
    selected_model_id: str | None = None


def _checked_panel(panel: dict[str, object]) -> dict[str, object]:
    # Match JSONResponse's UTF-8 encoding so an unreadable panel can fail on its own.
    json.dumps(panel, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return panel


def _benchmark_panel(registry: ModelRegistry, selected_model_id: str | None) -> dict[str, object]:
    try:
        model = registry.get_model(selected_model_id) if selected_model_id is not None else None
        evidence = registry.benchmark_evidence
        summary = None
        if model is None:
            reason = ReadinessReason("MODEL_NOT_SELECTED", "Select a model to view its benchmark.")
        elif model.status != "ready":
            reason = ReadinessReason("MODEL_UNAVAILABLE", "The selected model is currently unavailable.")
        else:
            benchmark = registry.benchmark
            if benchmark is not None:
                summary = benchmark.current_held_out_summary(model.model_id)
            if summary is not None:
                reason = None
            elif benchmark is None or not benchmark.held_out_evidence_matches(model.model_id):
                reason = EVIDENCE_UNAVAILABLE
            else:
                reason = ReadinessReason(
                    "BENCHMARK_SCORES_UNAVAILABLE", "Matching held-out benchmark scores are unavailable.",
                )
        return _checked_panel({
            "status": "available" if summary is not None else "unavailable",
            "reason": reason.to_dict() if reason is not None else None,
            "selected_model_id": selected_model_id,
            "model": model.to_readiness_dict() if model is not None else None,
            "evidence_readiness": evidence.to_dict(),
            "data": summary,
        })
    except Exception:
        logger.error("Overview benchmark readiness could not be loaded.")
        return {
            "status": "unavailable", "selected_model_id": selected_model_id, "model": None, "evidence_readiness": None,
            "data": None,
            "reason": ReadinessReason("BENCHMARK_UNAVAILABLE", "Benchmark readiness could not be loaded.").to_dict(),
        }


async def _readiness_panel(request: Request, registry: ModelRegistry) -> dict[str, object]:
    try:
        data = await read_readiness(registry, request.app.state.simulation_coordinator)
        return _checked_panel({"status": "available", "reason": None, "data": data})
    except Exception:
        message = "Component readiness could not be loaded."
        logger.error(message)
        return {"status": "unavailable", "reason": ReadinessReason("READINESS_UNAVAILABLE", message).to_dict(), "data": None}


@router.get("/overview")
async def get_overview(request: Request, query: Annotated[OverviewQuery, Query()]) -> JSONResponse:
    if len(request.query_params) != len(request.query_params.multi_items()):
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")
    if query.selected_model_id is not None and query.selected_model_id not in MODEL_IDS:
        return api_error(422, "UNKNOWN_MODEL", "The selected model is not supported.")
    registry: ModelRegistry = request.app.state.registry
    try:
        scope = SavedScope(query.from_ts, query.to_ts, query.provider, query.run_id, query.as_of_commit_seq)
        saved = await run_in_threadpool(read_overview_saved, registry.db_path, scope)
    except InvalidSavedScope:
        return api_error(422, "INVALID_INPUT", "Request input is invalid.")
    except SavedRecordNotFound:
        return api_error(404, "RECORD_NOT_FOUND", "The requested saved record was not found.")
    return JSONResponse({
        **saved,
        "readiness": await _readiness_panel(request, registry),
        "benchmark": _benchmark_panel(registry, query.selected_model_id),
    })
