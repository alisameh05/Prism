"""Model discovery and independent component readiness registry."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Literal, Mapping
from urllib.parse import quote

from backend.config import Settings
from backend.services.benchmark_evidence import BenchmarkSnapshot, benchmark_readiness, load_benchmark_snapshot
from backend.services.development_mock import MOCK_FIXTURE_VERSION, MOCK_LABEL_MAP
from backend.services.readiness import ComponentReadiness, ReadinessReason, STORAGE_UNAVAILABLE
from backend.services.sample_pack import SamplePackValidationResult, validate_sample_pack
from backend.storage import SCHEMA_VERSION
from core.bundle_loader import ModelHandle, load_bundle
from core.contracts import MODEL_IDS, LabelMap
from core.features import Preprocessor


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

    @property
    def trained_revision(self) -> str | None:
        if self.status == "ready" and self.source == "trained":
            return self.model_version
        return None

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
        samples_dir: Path,
        bundle_id: str | None,
        dataset_revision: str | None,
        split_ids: Mapping[str, str] | None,
        installed_label_map: LabelMap | None,
        models: Mapping[str, ModelEntry],
        sample_pack_state: ComponentReadiness,
        benchmark: BenchmarkSnapshot | None,
    ) -> None:
        self.db_path = Path(db_path)
        self.samples_dir = Path(samples_dir)
        self.bundle_id = bundle_id
        self.dataset_revision = dataset_revision
        self.split_ids = dict(split_ids) if split_ids is not None else None
        self._installed_label_map = installed_label_map
        self._models = {model_id: models[model_id] for model_id in MODEL_IDS}
        self.startup_sample_pack_state = sample_pack_state
        self._benchmark = benchmark

    def list_models(self) -> list[dict[str, Any]]:
        """Return all three models in contract discovery order."""

        return [self._models[model_id].to_discovery_dict() for model_id in MODEL_IDS]

    def get_model(self, model_id: str) -> ModelEntry:
        """Resolve a model entry by stable model ID."""

        if model_id not in self._models:
            raise KeyError(f"Unknown model_id: {model_id}")
        return self._models[model_id]

    @property
    def benchmark_evidence(self) -> ComponentReadiness:
        return benchmark_readiness(self._benchmark)

    @property
    def benchmark(self) -> BenchmarkSnapshot | None:
        return self._benchmark

    def trained_model_versions(self) -> dict[str, str]:
        """Return the installed revisions eligible for trained demo and evidence checks."""
        return {
            model_id: revision
            for model_id, entry in self._models.items()
            if (revision := entry.trained_revision) is not None
        }

    @property
    def bulk_label_map(self) -> LabelMap | None:
        """Resolve the class map before a bulk model is selected."""
        if any(entry.source == "trained" for entry in self._models.values()):
            return self._installed_label_map
        return next(
            (entry.label_map for entry in self._models.values() if entry.source == "mock"),
            self._installed_label_map,
        )

    def check_storage_readiness(self) -> ComponentReadiness:
        """Perform a non-mutating check against the initialized SQLite store."""

        if not self.db_path.is_file():
            return STORAGE_UNAVAILABLE
        uri_path = quote(self.db_path.resolve().as_posix(), safe="/:")
        uri = f"file:{uri_path}?mode=ro"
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
            return STORAGE_UNAVAILABLE
        finally:
            if connection is not None:
                connection.close()

    def validate_sample_pack(self) -> SamplePackValidationResult:
        """Validate the configured held-out sample pack and return its ordered snapshot."""

        return validate_sample_pack(
            self.samples_dir,
            dataset_revision=self.dataset_revision,
            split_ids=self.split_ids,
            label_map=self._installed_label_map,
        )

    def readiness(self) -> dict[str, Any]:
        """Return independent readiness states for all subsystems and models."""

        return {
            "service": ComponentReadiness(status="ready", reason=None).to_dict(),
            "storage": self.check_storage_readiness().to_dict(),
            "sample_pack": self.validate_sample_pack().readiness.to_dict(),
            "models": [self._models[model_id].to_readiness_dict() for model_id in MODEL_IDS],
            "benchmark_evidence": self.benchmark_evidence.to_dict(),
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
                model_version=f"mock-{model_id}-{MOCK_FIXTURE_VERSION}",
                source="mock",
                reason=None,
                label_map=MOCK_LABEL_MAP,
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

    installed_manifest = loaded.manifest if loaded.label_map is not None else None
    sample_pack_state = validate_sample_pack(
        settings.samples_dir,
        dataset_revision=installed_manifest.dataset_revision if installed_manifest is not None else None,
        split_ids=installed_manifest.split_ids if installed_manifest is not None else None,
        label_map=loaded.label_map,
    ).readiness
    benchmark = load_benchmark_snapshot(
        settings.bundle_dir,
        manifest=loaded.manifest,
        preprocessor=loaded.preprocessor,
        label_map=loaded.label_map,
        installed_models=entries,
    )

    return ModelRegistry(
        db_path=settings.db_path,
        samples_dir=settings.samples_dir,
        bundle_id=installed_manifest.bundle_id if installed_manifest is not None else None,
        dataset_revision=installed_manifest.dataset_revision if installed_manifest is not None else None,
        split_ids=installed_manifest.split_ids if installed_manifest is not None else None,
        installed_label_map=loaded.label_map,
        models=entries,
        sample_pack_state=sample_pack_state,
        benchmark=benchmark,
    )
