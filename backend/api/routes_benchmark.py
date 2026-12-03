"""Read verified benchmark identity, validation measurements, and the recommendation."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from backend.errors import api_error
from backend.services.benchmark_evidence import EVIDENCE_UNAVAILABLE
from backend.services.registry import ModelRegistry


router = APIRouter(prefix="/api/v1", tags=["benchmark"])


@router.get("/benchmark")
async def get_benchmark(request: Request) -> JSONResponse:
    registry: ModelRegistry = request.app.state.registry
    benchmark = registry.benchmark
    if benchmark is None:
        return api_error(503, EVIDENCE_UNAVAILABLE.code, EVIDENCE_UNAVAILABLE.message)
    return JSONResponse(benchmark.to_dict())
