"""Shared public shapes for component readiness reporting."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from starlette.concurrency import run_in_threadpool

from backend.storage import StorageError

if TYPE_CHECKING:
    from backend.services.registry import ModelRegistry
    from backend.services.simulation import SimulationCoordinator


@dataclass(frozen=True)
class ReadinessReason:
    """Safe, structured unavailable reason exposed in readiness payloads."""

    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


@dataclass(frozen=True)
class ComponentReadiness:
    """Independent readiness state for a non-model subsystem."""

    status: Literal["ready", "unavailable"]
    reason: ReadinessReason | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason.to_dict() if self.reason is not None else None,
        }


STORAGE_UNAVAILABLE = ComponentReadiness(
    status="unavailable",
    reason=ReadinessReason(code="STORAGE_UNAVAILABLE", message="Application storage is currently unavailable."),
)


async def read_readiness(registry: ModelRegistry, coordinator: SimulationCoordinator) -> dict[str, Any]:
    """Read the published component and active-simulation snapshot."""
    readiness = await run_in_threadpool(registry.readiness)
    readiness["active_simulation"] = None
    if readiness["storage"]["status"] == "ready":
        try:
            readiness["active_simulation"] = await coordinator.read_current(active_only=True)
        except StorageError:
            readiness["storage"] = STORAGE_UNAVAILABLE.to_dict()
    return readiness
