"""Model discovery and independent component readiness registry."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Literal, Mapping

from backend.config import Settings
from backend.storage import SCHEMA_VERSION
from core.bundle_loader import ModelHandle, load_bundle
from core.contracts import MODEL_IDS, ClassDefinition, LabelMap
from core.features import Preprocessor


_MOCK_LABEL_MAP = LabelMap(
    label_schema_version=1,
    classes=(
        ClassDefinition(0, "normal", "Normal", ("Normal",)),
        ClassDefinition(1, "malicious", "Malicious", ("Malicious",)),
    ),
)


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


@dataclass(frozen=True)
class ModelEntry:
    """Discovery and inference handle state for one model ID."""

    model_id: str
    status: Literal["ready", "unavailable"]
    model_version: str | None
    source: Literal["trained", "mock"] | None
    reason: ReadinessReason | None
    preprocessor: Preprocessor | None = None
    label_map: LabelMap | None = None
    handle: ModelHandle | None = None

    def to_discovery_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "status": self.status,
            "model_version": self.model_version,
            "source": self.source,
        }

    def to_readiness_dict(self) -> dict[str, Any]:
        payload = self.to_discovery_dict()
        payload["reason"] = self.reason.to_dict() if self.reason is not None else None
        return payload


class ModelRegistry:
    """Process-scoped registry holding validated bundle handles and readiness probes."""

    def __init__(
        self,
        *,
        db_path: Path,
        bundle_id: str | None,
        dataset_revision: str | None,
        split_ids: Mapping[str, str] | None,
        models: Mapping[str, ModelEntry],
        sample_pack_state: ComponentReadiness,
        benchmark_evidence_state: ComponentReadiness,
    ) -> None:
        self.db_path = Path(db_path)
        self.bundle_id = bundle_id
        self.dataset_revision = dataset_revision
        self.split_ids = dict(split_ids) if split_ids is not None else None
        self._models = {model_id: models[model_id] for model_id in MODEL_IDS}
        self._sample_pack_state = sample_pack_state
        self._benchmark_evidence_state = benchmark_evidence_state

    def list_models(self) -> list[dict[str, Any]]:
        """Return all three models in contract discovery order."""

        return [self._models[model_id].to_discovery_dict() for model_id in MODEL_IDS]

    def get_model(self, model_id: str) -> ModelEntry:
        """Resolve a model entry by stable model ID."""

        if model_id not in self._models:
            raise KeyError(f"Unknown model_id: {model_id}")
        return self._models[model_id]

    def trained_model_versions(self) -> dict[str, str]:
        """Return the installed revisions eligible for trained demo and evidence checks."""
        return {
            model_id: entry.model_version
            for model_id, entry in self._models.items()
            if entry.status == "ready" and entry.source == "trained" and entry.model_version is not None
        }

    def check_storage_readiness(self) -> ComponentReadiness:
        """Perform a non-mutating check against the initialized SQLite store."""

        if not self.db_path.is_file():
            return ComponentReadiness(
                status="unavailable",
                reason=ReadinessReason(
                    code="STORAGE_UNAVAILABLE",
                    message="Application storage is currently unavailable.",
                ),
            )
        uri = f"file:{self.db_path.resolve().as_posix()}?mode=ro"
        connection: sqlite3.Connection | None = None
        try:
            connection = sqlite3.connect(uri, uri=True, timeout=1.0)
            connection.execute("PRAGMA foreign_keys = ON")
            fk_row = connection.execute("PRAGMA foreign_keys").fetchone()
            if fk_row is None or int(fk_row[0]) != 1:
                return ComponentReadiness(
                    status="unavailable",
                    reason=ReadinessReason(
                        code="STORAGE_UNAVAILABLE",
                        message="Application storage foreign-key enforcement is unavailable.",
                    ),
                )
            version_row = connection.execute("PRAGMA user_version").fetchone()
            if version_row is None or int(version_row[0]) != SCHEMA_VERSION:
                return ComponentReadiness(
                    status="unavailable",
                    reason=ReadinessReason(
                        code="STORAGE_UNAVAILABLE",
                        message="Application storage schema is unavailable.",
                    ),
                )
            connection.execute("SELECT 1 FROM runs LIMIT 0").fetchall()
            return ComponentReadiness(status="ready", reason=None)
        except sqlite3.Error:
            return ComponentReadiness(
                status="unavailable",
                reason=ReadinessReason(
                    code="STORAGE_UNAVAILABLE",
                    message="Application storage is currently unavailable.",
                ),
            )
        finally:
            if connection is not None:
                connection.close()

    def readiness(self) -> dict[str, Any]:
        """Return independent readiness states for all subsystems and models."""

        return {
            "service": ComponentReadiness(status="ready", reason=None).to_dict(),
            "storage": self.check_storage_readiness().to_dict(),
            "sample_pack": self._sample_pack_state.to_dict(),
            "models": [self._models[model_id].to_readiness_dict() for model_id in MODEL_IDS],
            "benchmark_evidence": self._benchmark_evidence_state.to_dict(),
            "active_simulation": None,
        }


def build_registry(settings: Settings) -> ModelRegistry:
    """Load the configured bundle v1 artifacts into one process registry."""

    loaded = load_bundle(settings.bundle_dir)
    entries: dict[str, ModelEntry] = {}
    for model_id in MODEL_IDS:
        outcome = loaded.models[model_id]
        if outcome.status == "unavailable" and settings.allow_mocks:
            entries[model_id] = ModelEntry(
                model_id=model_id,
                status="ready",
                model_version=f"mock-{model_id}-v1",
                source="mock",
                reason=None,
                label_map=_MOCK_LABEL_MAP,
            )
            continue
        reason = (
            ReadinessReason(code=outcome.reason_code, message=outcome.reason_message)
            if outcome.status != "ready" and outcome.reason_code and outcome.reason_message
            else None
        )
        entries[model_id] = ModelEntry(
            model_id=outcome.model_id,
            status=outcome.status,
            model_version=outcome.model_version,
            source=outcome.source,
            reason=reason,
            preprocessor=loaded.preprocessor if outcome.status == "ready" else None,
            label_map=loaded.label_map if outcome.status == "ready" else None,
            handle=outcome.handle if outcome.status == "ready" else None,
        )

    sample_pack_state = ComponentReadiness(
        status="unavailable",
        reason=ReadinessReason(
            code="SAMPLE_PACK_UNAVAILABLE",
            message="Sample pack readiness is not verified.",
        ),
    )
    benchmark_evidence_state = ComponentReadiness(
        status="unavailable",
        reason=ReadinessReason(
            code="EVIDENCE_UNAVAILABLE",
            message="Benchmark evidence readiness is not verified.",
        ),
    )

    return ModelRegistry(
        db_path=settings.db_path,
        bundle_id=loaded.manifest.bundle_id if loaded.manifest is not None else None,
        dataset_revision=loaded.manifest.dataset_revision if loaded.manifest is not None else None,
        split_ids=loaded.manifest.split_ids if loaded.manifest is not None else None,
        models=entries,
        sample_pack_state=sample_pack_state,
        benchmark_evidence_state=benchmark_evidence_state,
    )
