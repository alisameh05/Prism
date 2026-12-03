"""Verify benchmark identity and compare it with the startup model registry."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Annotated, Literal, Mapping, Self

from pydantic import (
    AfterValidator, BaseModel, ConfigDict, Field, PositiveInt, ValidationError, field_validator, model_validator,
)

from backend.config import nonblank_utf8_byte_length
from backend.services.readiness import ComponentReadiness, ReadinessReason
from core.bundle_loader import read_verified_component
from core.contracts import (
    MODEL_IDS,
    SUPPORTED_LABEL_SCHEMA_VERSION,
    ArtifactValidationError,
    BundleManifest,
    ComponentRef,
    LabelMap,
)
from core.features import Preprocessor

if TYPE_CHECKING:
    from backend.services.registry import ModelEntry


EVIDENCE_UNAVAILABLE = ReadinessReason(
    code="EVIDENCE_UNAVAILABLE",
    message="Benchmark evidence is not verified for the installed trained bundle.",
)


def _identity_text(value: str) -> str:
    nonblank_utf8_byte_length(value)
    return value


IdentityText = Annotated[str, AfterValidator(_identity_text)]


class _Identity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class BenchmarkClass(_Identity):
    index: Annotated[int, Field(ge=0)]
    class_id: IdentityText
    display_label: IdentityText
    source_labels: Annotated[tuple[IdentityText, ...], Field(min_length=1)]


class BenchmarkModel(_Identity):
    model_version: IdentityText
    source: Literal["trained"]


class BenchmarkEvidence(_Identity):
    benchmark_schema_version: Annotated[int, Field(ge=1, le=1)]
    bundle_id: IdentityText
    dataset_revision: IdentityText
    feature_schema_version: PositiveInt
    feature_names: Annotated[tuple[IdentityText, ...], Field(min_length=1)]
    label_schema_version: PositiveInt
    classes: Annotated[tuple[BenchmarkClass, ...], Field(min_length=2)]
    evaluation_split: Literal["test"]
    split_id: IdentityText
    models: Mapping[str, BenchmarkModel]

    @field_validator("models")
    @classmethod
    def validate_models(cls, models: Mapping[str, BenchmarkModel]) -> Mapping[str, BenchmarkModel]:
        if not set(MODEL_IDS).issuperset(models):
            raise ValueError("Benchmark model IDs must be supported by Bundle v1.")
        return MappingProxyType(dict(models))

    @model_validator(mode="after")
    def validate_class_and_feature_definitions(self) -> Self:
        # Check v1 definitions by index while keeping the artifact's original order for comparison.
        LabelMap.from_dict({
            "label_schema_version": SUPPORTED_LABEL_SCHEMA_VERSION,
            "classes": [entry.model_dump(mode="json") for entry in sorted(self.classes, key=lambda entry: entry.index)],
        })
        if len(set(self.feature_names)) != len(self.feature_names):
            raise ValueError("Benchmark feature names must be unique.")
        return self


@dataclass(frozen=True)
class BenchmarkModelStatus:
    model_id: str
    installed_revision: str | None
    evidence: BenchmarkModel | None
    evidence_is_current: bool

    def to_dict(self) -> dict[str, object]:
        evidence_revision = self.evidence.model_version if self.evidence is not None else None
        return {
            "model_version": evidence_revision,
            "source": self.evidence.source if self.evidence is not None else None,
            "installed_revision": self.installed_revision,
            "evidence_revision": evidence_revision,
            "evidence_is_current": self.evidence_is_current,
        }


@dataclass(frozen=True)
class BenchmarkSnapshot:
    """Verified artifact identity and its match against the installed revisions."""

    evidence: BenchmarkEvidence
    models: tuple[BenchmarkModelStatus, ...]

    @property
    def evidence_is_current(self) -> bool:
        return all(model.evidence_is_current for model in self.models)

    def to_dict(self) -> dict[str, object]:
        return {
            **self.evidence.model_dump(mode="json", exclude={"models"}),
            "models": {model.model_id: model.to_dict() for model in self.models},
            "evidence_is_current": self.evidence_is_current,
            "measurements": None,
            "recommendation": None,
            "current_recommendation_available": False,
        }


def benchmark_readiness(benchmark: BenchmarkSnapshot | None) -> ComponentReadiness:
    if benchmark is not None and benchmark.evidence_is_current:
        return ComponentReadiness(status="ready")
    return ComponentReadiness(status="unavailable", reason=EVIDENCE_UNAVAILABLE)


def _read_verified_evidence(bundle_dir: Path, ref: ComponentRef) -> BenchmarkEvidence | None:
    try:
        evidence_bytes = read_verified_component(
            bundle_dir.resolve(strict=True), ref, missing_code=EVIDENCE_UNAVAILABLE.code,
        )
        return BenchmarkEvidence.model_validate_json(evidence_bytes)
    except (OSError, RuntimeError, ValidationError, ArtifactValidationError):
        return None


def load_benchmark_snapshot(
    bundle_dir: Path,
    *,
    manifest: BundleManifest | None,
    preprocessor: Preprocessor | None,
    label_map: LabelMap | None,
    installed_models: Mapping[str, ModelEntry],
) -> BenchmarkSnapshot | None:
    """Verify once at startup and retain readable evidence even when it is stale."""
    if manifest is None or not isinstance(manifest.benchmark, ComponentRef):
        return None
    evidence = _read_verified_evidence(bundle_dir, manifest.benchmark)
    if evidence is None:
        return None

    shared_identity_matches = (
        preprocessor is not None
        and label_map is not None
        and evidence.bundle_id == manifest.bundle_id
        and evidence.dataset_revision == manifest.dataset_revision
        and evidence.feature_schema_version == manifest.feature_schema_version
        and evidence.feature_names == preprocessor.feature_names
        and evidence.label_schema_version == manifest.label_schema_version
        and [entry.model_dump(mode="json") for entry in evidence.classes] == label_map.to_dict()["classes"]
        and evidence.split_id == manifest.split_ids["test"]
    )
    models: list[BenchmarkModelStatus] = []
    for model_id in MODEL_IDS:
        installed = installed_models[model_id]
        evidence_model = evidence.models.get(model_id)
        models.append(BenchmarkModelStatus(
            model_id=model_id,
            installed_revision=installed.model_version,
            evidence=evidence_model,
            evidence_is_current=(
                shared_identity_matches
                and evidence_model is not None
                and installed.trained_revision == evidence_model.model_version
            ),
        ))
    return BenchmarkSnapshot(evidence=evidence, models=tuple(models))
