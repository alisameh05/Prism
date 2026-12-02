"""Shared public shapes for component readiness reporting."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal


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
