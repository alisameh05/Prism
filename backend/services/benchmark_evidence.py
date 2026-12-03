"""Verify installed benchmark evidence and rank comparable validation scores."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
from math import isfinite
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Annotated, Literal, Mapping, Self

from pydantic import (
    AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, PositiveInt, ValidationError,
    ValidatorFunctionWrapHandler, field_serializer, field_validator, model_validator,
)

from backend.config import nonblank_utf8_byte_length
from backend.services.readiness import ComponentReadiness, ReadinessReason
from core.bundle_loader import read_verified_component
from core.contracts import (
    MODEL_IDS,
    SUPPORTED_LABEL_SCHEMA_VERSION,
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
BENCHMARK_IDENTITY_MISMATCH = ReadinessReason(
    code="BENCHMARK_IDENTITY_MISMATCH",
    message="Benchmark evidence does not match all three installed trained model revisions.",
)
VALIDATION_UNAVAILABLE = ReadinessReason(
    code="VALIDATION_UNAVAILABLE",
    message="Comparable macro F1 scores for the installed validation split are unavailable.",
)
VALIDATION_METRICS = ("macro_f1", "false_positive_rate", "attack_recall", "inference_latency_ms")
VALIDATION_METRIC_REASONS = {
    "NO_NORMAL_SAMPLES": "No legitimate reference samples were measured.",
    "NO_ATTACK_SAMPLES": "No malicious reference samples were measured.",
    "NO_TIMING_SAMPLES": "No requests were timed.",
    "UNDEFINED_METRIC": "The measurement protocol leaves this metric undefined.",
}


def _identity_text(value: str) -> str:
    nonblank_utf8_byte_length(value)
    return value


IdentityText = Annotated[str, AfterValidator(_identity_text)]
TextList = Annotated[tuple[IdentityText, ...], Field(strict=False, min_length=1)]


class _Identity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class BenchmarkClass(_Identity):
    index: Annotated[int, Field(ge=0)]
    class_id: IdentityText
    display_label: IdentityText
    source_labels: TextList


class BenchmarkModel(_Identity):
    model_version: IdentityText
    source: Literal["trained"]


def _nonnegative_metric(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        return None
    number = Decimal(value)
    if not number.is_finite() or number < 0 or not isfinite(float(number)):
        return None
    return number


def _rate(value: object) -> Decimal | None:
    number = _nonnegative_metric(value)
    return number if number is not None and number <= 1 else None


class ValidationProtocol(_Identity):
    class_ids: TextList
    averaging: IdentityText
    undefined_class: IdentityText


class ValidationConditions(_Identity):
    hardware: IdentityText
    software_versions: Annotated[dict[IdentityText, IdentityText], Field(min_length=1)]
    timing_protocol: IdentityText
    timing_sample_count: Annotated[int, Field(ge=0)]


class ValidationMeasurement(_Identity):
    dataset_revision: IdentityText
    split_id: IdentityText | None = None
    sample_count: PositiveInt
    model_version: IdentityText | None = None
    protocol: ValidationProtocol | None = None
    measurement_conditions: ValidationConditions
    macro_f1: Annotated[Decimal | None, BeforeValidator(_rate)] = None
    false_positive_rate: Annotated[Decimal | None, BeforeValidator(_rate)] = None
    attack_recall: Annotated[Decimal | None, BeforeValidator(_rate)] = None
    inference_latency_ms: Annotated[Decimal | None, BeforeValidator(_nonnegative_metric)] = None
    metric_reasons: object = Field(default=None, exclude=True)

    @field_validator("split_id", "model_version", "protocol", mode="wrap")
    @classmethod
    def read_optional_metadata(cls, value: object, validate: ValidatorFunctionWrapHandler) -> object:
        try:
            return validate(value)
        except ValidationError:
            return None

    @field_serializer(*VALIDATION_METRICS)
    def serialize_metric(self, value: Decimal | None) -> float | None:
        return float(value) if value is not None else None

    def to_dict(self) -> dict[str, object]:
        result = self.model_dump(mode="json")
        reasons: dict[str, dict[str, str]] = {}
        if isinstance(self.metric_reasons, dict):
            for name in VALIDATION_METRICS:
                code = self.metric_reasons.get(name)
                if result[name] is None and isinstance(code, str) and code in VALIDATION_METRIC_REASONS:
                    reasons[name] = ReadinessReason(code, VALIDATION_METRIC_REASONS[code]).to_dict()
        return {**result, "metric_reasons": reasons}


class BenchmarkEvidence(_Identity):
    benchmark_schema_version: Annotated[int, Field(ge=1, le=1)]
    bundle_id: IdentityText
    dataset_revision: IdentityText
    feature_schema_version: PositiveInt
    feature_names: TextList
    label_schema_version: PositiveInt
    classes: Annotated[tuple[BenchmarkClass, ...], Field(strict=False, min_length=2)]
    evaluation_split: Literal["test"]
    split_id: IdentityText
    models: Mapping[str, BenchmarkModel]
    validation: Mapping[str, ValidationMeasurement] = Field(default_factory=dict, exclude=True)
    held_out: object = Field(default=None, exclude=True)

    @field_validator("models")
    @classmethod
    def validate_models(cls, models: Mapping[str, BenchmarkModel]) -> Mapping[str, BenchmarkModel]:
        if not set(MODEL_IDS).issuperset(models):
            raise ValueError("Benchmark model IDs must be supported by Bundle v1.")
        return MappingProxyType(dict(models))

    @field_validator("validation", mode="before")
    @classmethod
    def read_validation(cls, value: object) -> dict[str, ValidationMeasurement]:
        readings: dict[str, ValidationMeasurement] = {}
        if isinstance(value, dict):
            for model_id in MODEL_IDS:
                try:
                    readings[model_id] = ValidationMeasurement.model_validate(value.get(model_id))
                except ValidationError:
                    continue
        return readings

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
    installed_validation_split_id: str | None

    @property
    def evidence_is_current(self) -> bool:
        return all(model.evidence_is_current for model in self.models)

    def to_dict(self) -> dict[str, object]:
        recommended_model_ids, reason = self._recommendation()
        validation = {model_id: reading.to_dict() for model_id, reading in self.evidence.validation.items()}
        return {
            **self.evidence.model_dump(mode="json", exclude={"models"}),
            "models": {model.model_id: model.to_dict() for model in self.models},
            "evidence_is_current": self.evidence_is_current,
            "measurements": {"validation": validation} if validation else None,
            "recommendation": {
                "recommended_model_ids": recommended_model_ids,
                "reason": reason.to_dict() if reason is not None else None,
            },
            "current_recommendation_available": reason is None,
        }

    def _recommendation(self) -> tuple[list[str], ReadinessReason | None]:
        readings = self.evidence.validation
        if not self.evidence_is_current or any(
            reading.model_version != model.installed_revision
            or reading.dataset_revision != self.evidence.dataset_revision
            for model in self.models
            if (reading := readings.get(model.model_id)) is not None
        ):
            return [], BENCHMARK_IDENTITY_MISMATCH

        class_ids = tuple(entry.class_id for entry in self.evidence.classes)
        reference = readings.get(MODEL_IDS[0])
        if self.installed_validation_split_id is None or reference is None or reference.protocol is None:
            return [], VALIDATION_UNAVAILABLE

        protocol = reference.protocol
        if (
            protocol.class_ids != class_ids
            or protocol.averaging != "macro"
            or protocol.undefined_class not in {"zero", "exclude"}
        ):
            return [], VALIDATION_UNAVAILABLE

        scores: dict[str, Decimal] = {}
        for model_id in MODEL_IDS:
            reading = readings.get(model_id)
            if (
                reading is None
                or reading.split_id != self.installed_validation_split_id
                or reading.protocol != protocol
                or reading.sample_count != reference.sample_count
                or reading.macro_f1 is None
            ):
                return [], VALIDATION_UNAVAILABLE
            scores[model_id] = reading.macro_f1

        highest = max(scores.values())
        return [model_id for model_id, score in scores.items() if score == highest], None


def benchmark_readiness(benchmark: BenchmarkSnapshot | None) -> ComponentReadiness:
    if benchmark is not None and benchmark.evidence_is_current:
        return ComponentReadiness(status="ready")
    return ComponentReadiness(status="unavailable", reason=EVIDENCE_UNAVAILABLE)


def _read_decimal(literal: str) -> Decimal | None:
    try:
        return Decimal(literal)
    except InvalidOperation:
        return None


def _read_integer(literal: str) -> int | None:
    try:
        return int(literal)
    except ValueError:
        return None


def _read_verified_evidence(bundle_dir: Path, ref: ComponentRef) -> BenchmarkEvidence | None:
    try:
        evidence_bytes = read_verified_component(
            bundle_dir.resolve(strict=True), ref, missing_code=EVIDENCE_UNAVAILABLE.code,
        )
        return BenchmarkEvidence.model_validate(json.loads(
            evidence_bytes.decode("utf-8"), parse_float=_read_decimal,
            parse_constant=_read_decimal, parse_int=_read_integer,
        ))
    except (OSError, RuntimeError, ValueError):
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
    validation_split_id: str | None = manifest.split_ids["validation"]
    if validation_split_id in {manifest.split_ids["train"], manifest.split_ids["test"]}:
        validation_split_id = None
    return BenchmarkSnapshot(evidence=evidence, models=tuple(models), installed_validation_split_id=validation_split_id)
