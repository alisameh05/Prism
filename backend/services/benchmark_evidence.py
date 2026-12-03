"""Read verified benchmark identity, validation scores, and held-out measurements."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import cached_property
import json
from math import isclose, isfinite
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Annotated, ClassVar, Literal, Mapping, NamedTuple, Self

from pydantic import (
    BeforeValidator, Field, ModelWrapValidatorHandler,
    NonNegativeInt, PositiveInt, PrivateAttr, ValidationError, ValidationInfo,
    ValidatorFunctionWrapHandler, field_serializer, field_validator, model_validator,
)

from backend.services.benchmark_records import (
    EvidenceRecord as _Identity, IdentityText, RecordContext, TextList, read_computational,
    read_dataset_preparation, read_experiments,
)
from backend.services.evidence_files import EvidenceFileIndex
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
HELD_OUT_UNAVAILABLE = ReadinessReason(
    "HELD_OUT_UNAVAILABLE", "Complete held-out summary measurements are unavailable.",
)
HELD_OUT_IDENTITY_MISMATCH = ReadinessReason(
    "HELD_OUT_IDENTITY_MISMATCH", "Held-out results do not match the installed trained benchmark identity.",
)
HELD_OUT_CLASS_ORDER_MISMATCH = ReadinessReason(
    "HELD_OUT_CLASS_ORDER_MISMATCH", "The held-out protocol does not use the verified class order.",
)
HELD_OUT_DETAIL_UNAVAILABLE = ReadinessReason(
    "HELD_OUT_DETAIL_UNAVAILABLE", "Aligned held-out per-class measurements and confusion rows are unavailable.",
)
HELD_OUT_INCOMPARABLE = ReadinessReason(
    "HELD_OUT_INCOMPARABLE", "Held-out results do not share the same reference cohort and measurement protocol.",
)
HELD_OUT_METRICS = (
    "accuracy", "precision", "recall", "f1", "macro_f1", "weighted_f1",
    "attack_false_positive_rate", "attack_false_negative_rate",
)
PER_CLASS_METRICS = ("precision", "recall", "f1")
UNDEFINED_METRIC = ReadinessReason("UNDEFINED_METRIC", VALIDATION_METRIC_REASONS["UNDEFINED_METRIC"])
METRIC_UNAVAILABLE = ReadinessReason("METRIC_UNAVAILABLE", "The artifact omits this measurement.")
INVALID_METRIC = ReadinessReason("INVALID_METRIC", "A measurement must be a finite number from zero to one.")
ZERO_REFERENCE_SUPPORT = ReadinessReason(
    "ZERO_REFERENCE_SUPPORT", "There are no reference samples for this class.",
)
ATTACK_RATE_REASONS = {
    name: ReadinessReason(code, VALIDATION_METRIC_REASONS[code])
    for name, code in (
        ("attack_false_positive_rate", "NO_NORMAL_SAMPLES"),
        ("attack_false_negative_rate", "NO_ATTACK_SAMPLES"),
    )
}
ROW_SHARE_TOLERANCE = 1e-9


def _read_optional_value(value: object, validate: ValidatorFunctionWrapHandler) -> object:
    try:
        return validate(value)
    except ValidationError:
        return None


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

    _read_optional_metadata = field_validator("split_id", "model_version", "protocol", mode="wrap")(
        _read_optional_value,
    )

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


Average = Literal["macro", "weighted", "micro"]


class _HeldOutRecord(_Identity):
    _has_unknown_fields: bool = PrivateAttr(default=False)

    @model_validator(mode="wrap")
    @classmethod
    def read_known_fields(cls, value: object, validate: ModelWrapValidatorHandler[Self]) -> Self:
        if not isinstance(value, dict):
            return validate(value)
        known = {key: field for key, field in value.items() if key in cls.model_fields}
        result = validate(known)
        result._has_unknown_fields = len(known) != len(value)
        return result

    @property
    def has_unknown_fields(self) -> bool:
        return self._has_unknown_fields


class HeldOutAveraging(_HeldOutRecord):
    precision: Average | None = None
    recall: Average | None = None
    f1: Average | None = None
    macro_f1: Literal["macro"] | None = None
    weighted_f1: Literal["weighted"] | None = None

    _read_averages = field_validator("*", mode="wrap")(_read_optional_value)

    @property
    def complete(self) -> bool:
        return not self.has_unknown_fields and all(
            getattr(self, field) is not None for field in type(self).model_fields
        )


class HeldOutProtocol(_HeldOutRecord):
    id: IdentityText | None = None
    class_ids: TextList | None = None
    averaging: HeldOutAveraging | None = None
    undefined_class: Literal["zero", "exclude", "undefined"] | None = None

    _read_protocol_fields = field_validator("*", mode="wrap")(_read_optional_value)

    @property
    def complete(self) -> bool:
        return (
            not self.has_unknown_fields
            and self.id is not None
            and self.class_ids is not None
            and self.averaging is not None
            and self.averaging.complete
            and self.undefined_class is not None
        )


@dataclass(frozen=True)
class HeldOutMetrics:
    values: dict[str, float | None]
    reasons: dict[str, ReadinessReason]

    @classmethod
    def read(cls, value: object, names: tuple[str, ...], reason_codes: object) -> HeldOutMetrics:
        raw = value if isinstance(value, dict) else {}
        codes = reason_codes if isinstance(reason_codes, dict) else {}
        values: dict[str, float | None] = {}
        reasons: dict[str, ReadinessReason] = {}
        for name in names:
            stored = raw.get(name)
            rate = _rate(stored)
            values[name] = float(rate) if rate is not None else None
            if name not in raw:
                reasons[name] = METRIC_UNAVAILABLE
            elif stored is None:
                known_reason = ATTACK_RATE_REASONS.get(name)
                reasons[name] = known_reason if known_reason and codes.get(name) == known_reason.code else UNDEFINED_METRIC
            elif rate is None:
                reasons[name] = INVALID_METRIC
        return cls(values=values, reasons=reasons)

    @property
    def complete(self) -> bool:
        return all(reason not in (METRIC_UNAVAILABLE, INVALID_METRIC) for reason in self.reasons.values())

    def to_dict(self) -> dict[str, object]:
        return {
            "metrics": self.values.copy(),
            "metric_reasons": {name: reason.to_dict() for name, reason in self.reasons.items()},
        }


class _HeldOutScores(_HeldOutRecord):
    metric_names: ClassVar[tuple[str, ...]]
    metrics: object = Field(default=None, exclude=True)
    metric_reasons: object = Field(default=None, exclude=True)

    @cached_property
    def scores(self) -> HeldOutMetrics:
        return HeldOutMetrics.read(self.metrics, self.metric_names, self.metric_reasons)

    def to_dict(self) -> dict[str, object]:
        return {**self.model_dump(mode="json"), **self.scores.to_dict()}


class HeldOutClassResult(_HeldOutScores):
    metric_names = PER_CLASS_METRICS
    class_id: IdentityText
    support: NonNegativeInt


def _row_share(value: object) -> Decimal | None:
    if value is None:
        return None
    share = _rate(value)
    if share is None:
        raise ValueError("Confusion row shares must be finite rates or null.")
    return share


CountRow = Annotated[tuple[NonNegativeInt, ...], Field(strict=False)]
RowShare = Annotated[Decimal | None, BeforeValidator(_row_share)]
ShareRow = Annotated[tuple[RowShare, ...], Field(strict=False)]


class HeldOutConfusionMatrix(_Identity):
    class_ids: TextList
    counts: Annotated[tuple[CountRow, ...], Field(strict=False)]
    row_shares: Annotated[tuple[ShareRow, ...], Field(strict=False)]

    @cached_property
    def supports(self) -> tuple[int, ...]:
        return tuple(sum(row) for row in self.counts)

    @model_validator(mode="after")
    def validate_dimensions_and_support(self) -> Self:
        size = len(self.class_ids)
        if len(self.counts) != size or len(self.row_shares) != size or any(
            len(row) != size for row in (*self.counts, *self.row_shares)
        ):
            raise ValueError("Confusion counts and shares must be square in the stated class order.")
        for support, count_row, share_row in zip(self.supports, self.counts, self.row_shares, strict=True):
            for count, share in zip(count_row, share_row, strict=True):
                if support == 0 and share is None:
                    continue
                if support == 0 or share is None or not isclose(
                    float(share), count / support, rel_tol=0, abs_tol=ROW_SHARE_TOLERANCE,
                ):
                    raise ValueError("Confusion row shares must match the counts and be null at zero support.")
        return self

    @field_serializer("row_shares")
    def serialize_shares(self, rows: tuple[ShareRow, ...]) -> list[list[float | None]]:
        return [[float(share) if share is not None else None for share in row] for row in rows]

    def to_dict(self) -> dict[str, object]:
        return {
            **self.model_dump(mode="json"),
            "row_share_reasons": {
                class_id: ZERO_REFERENCE_SUPPORT.to_dict()
                for class_id, support in zip(self.class_ids, self.supports, strict=True) if support == 0
            },
        }


class HeldOutDetail(NamedTuple):
    per_class: tuple[HeldOutClassResult, ...] | None
    matrix: HeldOutConfusionMatrix | None
    reasons: dict[str, ReadinessReason]

    @property
    def supports(self) -> tuple[int, ...] | None:
        if "reference_support" in self.reasons:
            return None
        if self.matrix is not None:
            return self.matrix.supports
        if self.per_class is not None:
            return tuple(row.support for row in self.per_class)
        return None


class HeldOutMeasurement(_HeldOutScores):
    metric_names = HELD_OUT_METRICS
    dataset_revision: IdentityText | None = None
    split_id: IdentityText | None = None
    sample_count: NonNegativeInt | None = None
    model_version: IdentityText | None = None
    protocol: HeldOutProtocol | None = None
    per_class: Annotated[tuple[HeldOutClassResult, ...], Field(strict=False)] | None = Field(
        default=None, exclude=True,
    )
    confusion_matrix: HeldOutConfusionMatrix | None = Field(default=None, exclude=True)

    _read_optional_fields = field_validator(
        "dataset_revision", "split_id", "sample_count", "model_version",
        "protocol", "per_class", "confusion_matrix", mode="wrap",
    )(_read_optional_value)

    @model_validator(mode="after")
    def require_readable_fields(self) -> Self:
        if any(value is not None for value in (
            self.dataset_revision, self.split_id, self.sample_count, self.model_version,
            self.protocol, self.per_class, self.confusion_matrix,
        )):
            return self
        if isinstance(self.metrics, dict) and any(name in self.metrics for name in self.metric_names):
            return self
        raise ValueError("A held-out result must have readable fields.")

    @property
    def provenance_complete(self) -> bool:
        return (
            not self.has_unknown_fields
            and self.dataset_revision is not None
            and self.split_id is not None
            and self.sample_count is not None
            and self.sample_count > 0
            and self.model_version is not None
            and self.protocol is not None
            and self.protocol.complete
        )

    def detail(self, class_ids: tuple[str, ...]) -> HeldOutDetail:
        per_class = self.per_class
        matrix = self.confusion_matrix
        reasons = {}
        if per_class is None or tuple(row.class_id for row in per_class) != class_ids or (
            self.sample_count is not None and sum(row.support for row in per_class) != self.sample_count
        ):
            per_class = None
            reasons["per_class"] = HELD_OUT_DETAIL_UNAVAILABLE
        elif any(row.has_unknown_fields or not row.scores.complete for row in per_class):
            reasons["per_class"] = HELD_OUT_DETAIL_UNAVAILABLE
        if matrix is None or matrix.class_ids != class_ids or (
            self.sample_count is not None and sum(matrix.supports) != self.sample_count
        ):
            matrix = None
            reasons["confusion_matrix"] = HELD_OUT_DETAIL_UNAVAILABLE
        if per_class is not None and matrix is not None and (
            tuple(row.support for row in per_class) != matrix.supports
        ):
            reasons["reference_support"] = HELD_OUT_DETAIL_UNAVAILABLE
        return HeldOutDetail(per_class=per_class, matrix=matrix, reasons=reasons)

    def summary(self, class_ids: tuple[str, ...]) -> dict[str, object]:
        return {**self.model_dump(mode="json"), **self.summary_scores(self.detail(class_ids), class_ids).to_dict()}

    def summary_scores(self, detail: HeldOutDetail, class_ids: tuple[str, ...]) -> HeldOutMetrics:
        supports = detail.supports
        if supports is None:
            return self.scores
        normal_samples = supports[class_ids.index("normal")]
        attack_samples = sum(supports) - normal_samples
        values = self.scores.values.copy()
        reasons = self.scores.reasons.copy()
        for name, denominator in (
            ("attack_false_positive_rate", normal_samples),
            ("attack_false_negative_rate", attack_samples),
        ):
            absent_references = ATTACK_RATE_REASONS[name]
            if reasons.get(name) in (METRIC_UNAVAILABLE, INVALID_METRIC):
                continue
            if denominator == 0:
                values[name] = None
                reasons[name] = absent_references
            elif reasons.get(name) == absent_references:
                reasons[name] = UNDEFINED_METRIC
        return HeldOutMetrics(values=values, reasons=reasons)

    def to_result(self, class_ids: tuple[str, ...]) -> dict[str, object]:
        detail = self.detail(class_ids)
        return {
            **self.model_dump(mode="json"),
            **self.summary_scores(detail, class_ids).to_dict(),
            "per_class": [row.to_dict() for row in detail.per_class] if detail.per_class is not None else None,
            "confusion_matrix": detail.matrix.to_dict() if detail.matrix is not None else None,
            "detail_reasons": {name: reason.to_dict() for name, reason in detail.reasons.items()},
        }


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
    held_out: Mapping[str, HeldOutMeasurement] = Field(default_factory=dict, exclude=True)
    computational: object = Field(default=None, exclude=True)
    experiments: object = Field(default=None, exclude=True)
    dataset_preparation: object = Field(default=None, exclude=True)
    files: object = Field(default=None, exclude=True)

    @field_validator("models")
    @classmethod
    def validate_models(cls, models: Mapping[str, BenchmarkModel]) -> Mapping[str, BenchmarkModel]:
        if not set(MODEL_IDS).issuperset(models):
            raise ValueError("Benchmark model IDs must be supported by Bundle v1.")
        return MappingProxyType(dict(models))

    @field_validator("validation", "held_out", mode="before")
    @classmethod
    def read_measurements(
        cls, value: object, info: ValidationInfo,
    ) -> dict[str, ValidationMeasurement | HeldOutMeasurement]:
        measurement_type = ValidationMeasurement if info.field_name == "validation" else HeldOutMeasurement
        readings: dict[str, ValidationMeasurement | HeldOutMeasurement] = {}
        if isinstance(value, dict):
            for model_id in MODEL_IDS:
                try:
                    readings[model_id] = measurement_type.model_validate(value.get(model_id))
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
class HeldOutStatus:
    status: Literal["current", "historical", "unavailable"]
    reason: ReadinessReason | None = None

    def to_dict(self) -> dict[str, object]:
        return {"status": self.status, "reason": self.reason.to_dict() if self.reason is not None else None}


@dataclass(frozen=True)
class BenchmarkSnapshot:
    """Verified artifact identity and its match against the installed revisions."""

    evidence: BenchmarkEvidence
    models: tuple[BenchmarkModelStatus, ...]
    installed_validation_split_id: str | None
    installed_test_split_id: str | None
    computational: dict[str, object]
    experiments: dict[str, object]
    dataset_preparation: dict[str, object]
    file_index: EvidenceFileIndex

    @property
    def class_ids(self) -> tuple[str, ...]:
        return tuple(entry.class_id for entry in self.evidence.classes)

    @property
    def evidence_is_current(self) -> bool:
        return all(model.evidence_is_current for model in self.models)

    def to_dict(self) -> dict[str, object]:
        recommended_model_ids, reason = self._recommendation()
        validation = {model_id: reading.to_dict() for model_id, reading in self.evidence.validation.items()}
        measurements: dict[str, object] = {}
        if validation:
            measurements["validation"] = validation
        if self.evidence.held_out:
            held_out: dict[str, object] = {}
            for model in self.models:
                reading = self.evidence.held_out.get(model.model_id)
                held_out[model.model_id] = {
                    **self._held_out_status(model, reading).to_dict(),
                    "result": reading.to_result(self.class_ids) if reading is not None else None,
                }
            measurements["held_out"] = held_out
        return {
            **self.evidence.model_dump(mode="json", exclude={"models"}),
            "models": {model.model_id: model.to_dict() for model in self.models},
            "evidence_is_current": self.evidence_is_current,
            "measurements": measurements or None,
            "recommendation": {
                "recommended_model_ids": recommended_model_ids,
                "reason": reason.to_dict() if reason is not None else None,
            },
            "current_recommendation_available": reason is None,
            "held_out_comparison": self._held_out_comparison().to_dict(),
            "computational": self.computational,
            "experiments": self.experiments,
            "dataset_preparation": self.dataset_preparation,
        }

    def current_held_out_summary(self, model_id: str) -> dict[str, object] | None:
        """Select one matching held-out summary independently of the combined comparison."""
        reading = self.evidence.held_out.get(model_id)
        model = next((model for model in self.models if model.model_id == model_id), None)
        if model is None or reading is None or self._held_out_status(model, reading).status != "current":
            return None
        return reading.summary(self.class_ids)

    def held_out_evidence_matches(self, model_id: str) -> bool:
        """Check selected-model evidence independently of score availability."""
        model = next((model for model in self.models if model.model_id == model_id), None)
        if model is None or not model.evidence_is_current or self.installed_test_split_id is None:
            return False
        reading = self.evidence.held_out.get(model_id)
        return reading is None or self._held_out_provenance(model, reading).status == "current"

    def _held_out_status(
        self, model: BenchmarkModelStatus, reading: HeldOutMeasurement | None,
    ) -> HeldOutStatus:
        if reading is None:
            return HeldOutStatus("unavailable", HELD_OUT_UNAVAILABLE)
        provenance = self._held_out_provenance(model, reading)
        if provenance.status == "unavailable":
            return provenance
        metrics = reading.summary_scores(reading.detail(self.class_ids), self.class_ids)
        if not metrics.complete or all(value is None for value in metrics.values.values()):
            return HeldOutStatus("unavailable", HELD_OUT_UNAVAILABLE)
        return provenance

    def _held_out_provenance(self, model: BenchmarkModelStatus, reading: HeldOutMeasurement) -> HeldOutStatus:
        if reading.protocol is None or not reading.provenance_complete:
            return HeldOutStatus("unavailable", HELD_OUT_UNAVAILABLE)
        if reading.protocol.class_ids != self.class_ids:
            return HeldOutStatus("unavailable", HELD_OUT_CLASS_ORDER_MISMATCH)
        if (
            not model.evidence_is_current
            or reading.model_version != model.installed_revision
            or reading.dataset_revision != self.evidence.dataset_revision
            or reading.split_id != self.installed_test_split_id
        ):
            return HeldOutStatus("historical", HELD_OUT_IDENTITY_MISMATCH)
        return HeldOutStatus("current")

    def _held_out_comparison(self) -> HeldOutStatus:
        historical = False
        cohort = None
        for model in self.models:
            reading = self.evidence.held_out.get(model.model_id)
            if reading is None:
                return HeldOutStatus("unavailable", HELD_OUT_UNAVAILABLE)
            status = self._held_out_status(model, reading)
            if status.status == "unavailable":
                return status
            historical = historical or status.status == "historical"
            detail = reading.detail(self.class_ids)
            if detail.matrix is None or detail.reasons:
                return HeldOutStatus("unavailable", HELD_OUT_DETAIL_UNAVAILABLE)
            model_cohort = (reading.dataset_revision, reading.split_id, reading.protocol, detail.matrix.supports)
            if cohort is not None and model_cohort != cohort:
                return HeldOutStatus("unavailable", HELD_OUT_INCOMPARABLE)
            cohort = model_cohort
        if historical:
            return HeldOutStatus("historical", HELD_OUT_IDENTITY_MISMATCH)
        return HeldOutStatus("current")

    def _recommendation(self) -> tuple[list[str], ReadinessReason | None]:
        readings = self.evidence.validation
        if not self.evidence_is_current or any(
            reading.model_version != model.installed_revision
            or reading.dataset_revision != self.evidence.dataset_revision
            for model in self.models
            if (reading := readings.get(model.model_id)) is not None
        ):
            return [], BENCHMARK_IDENTITY_MISMATCH

        reference = readings.get(MODEL_IDS[0])
        if self.installed_validation_split_id is None or reference is None or reference.protocol is None:
            return [], VALIDATION_UNAVAILABLE

        protocol = reference.protocol
        if (
            protocol.class_ids != self.class_ids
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


def _read_decimal(literal: str) -> Decimal:
    try:
        return Decimal(literal)
    except InvalidOperation:
        return Decimal("NaN")


def _read_integer(literal: str) -> int | Decimal:
    try:
        return int(literal)
    except ValueError:
        return Decimal("NaN")


def _read_verified_evidence(bundle_root: Path, ref: ComponentRef) -> BenchmarkEvidence | None:
    try:
        evidence_bytes = read_verified_component(bundle_root, ref, missing_code=EVIDENCE_UNAVAILABLE.code)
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
    try:
        bundle_root = bundle_dir.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return None
    evidence = _read_verified_evidence(bundle_root, manifest.benchmark)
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
    split_ids = tuple(manifest.split_ids.values())
    validation_split_id = manifest.split_ids["validation"]
    test_split_id = manifest.split_ids["test"]
    record_context = RecordContext(
        manifest=manifest,
        shared_identity_matches=shared_identity_matches,
        current_model_revisions={
            model.model_id: model.evidence.model_version
            for model in models if model.evidence_is_current and model.evidence is not None
        },
        class_ids=tuple(entry.class_id for entry in evidence.classes),
        feature_names=evidence.feature_names,
    )
    return BenchmarkSnapshot(
        evidence=evidence,
        models=tuple(models),
        installed_validation_split_id=validation_split_id if split_ids.count(validation_split_id) == 1 else None,
        installed_test_split_id=test_split_id if split_ids.count(test_split_id) == 1 else None,
        computational=read_computational(evidence.computational, record_context),
        experiments=read_experiments(evidence.experiments, record_context),
        dataset_preparation=read_dataset_preparation(evidence.dataset_preparation, record_context),
        file_index=EvidenceFileIndex.from_verified_artifact(bundle_root, evidence.files),
    )
