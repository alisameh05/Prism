"""Model discovery and readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request

from backend.services.registry import ModelRegistry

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
