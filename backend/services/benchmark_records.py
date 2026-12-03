"""Read exported benchmark records and compare their provenance to the installation."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import re
from typing import Annotated, Generic, Literal, Mapping, Self, TypeVar, Union

from pydantic import (
    AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, NonNegativeInt, PositiveInt,
    TypeAdapter, ValidationError, model_validator,
)
from typing_extensions import TypeAliasType

from backend.config import nonblank_utf8_byte_length
from backend.services.readiness import ReadinessReason
from core.contracts import MODEL_IDS, BundleManifest


def _identity_text(value: str) -> str:
    nonblank_utf8_byte_length(value)
    return value


IdentityText = Annotated[str, AfterValidator(_identity_text)]
TextList = Annotated[tuple[IdentityText, ...], Field(strict=False, min_length=1)]


class EvidenceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


MISSING = ReadinessReason("EVIDENCE_RECORD_MISSING", "The artifact omits this evidence record.")
INVALID = ReadinessReason("EVIDENCE_RECORD_INVALID", "This evidence record does not follow the export format.")
HISTORICAL = ReadinessReason(
    "EVIDENCE_PROVENANCE_MISMATCH", "The recorded provenance does not match the installed bundle.",
)
UNDEFINED = ReadinessReason("UNDEFINED_METRIC", "The export records this measurement as undefined.")
UNDEFINED_REASONS = {
    "NO_TIMING_SAMPLES": ReadinessReason("NO_TIMING_SAMPLES", "No requests were timed."),
    "NO_NORMAL_SAMPLES": ReadinessReason("NO_NORMAL_SAMPLES", "No legitimate reference samples were measured."),
    "NO_ATTACK_SAMPLES": ReadinessReason("NO_ATTACK_SAMPLES", "No malicious reference samples were measured."),
    "ZERO_REFERENCE_SUPPORT": ReadinessReason("ZERO_REFERENCE_SUPPORT", "No reference samples were measured."),
}


def _decimal_to_number(value: object) -> object:
    if isinstance(value, Decimal):
        return float(value) if value.is_finite() else float("nan")
    return value


def _utf8_text(value: str) -> str:
    value.encode("utf-8")
    return value


NonNegativeNumber = Annotated[int | float, BeforeValidator(_decimal_to_number), Field(ge=0)]
ExportedJson = TypeAliasType("ExportedJson", Union[
    dict[IdentityText, "ExportedJson"], list["ExportedJson"], Annotated[str, AfterValidator(_utf8_text)],
    bool, int, Annotated[float, BeforeValidator(_decimal_to_number)], None,
])
ExportedObject = dict[IdentityText, ExportedJson]
EXPORTED_OBJECT = TypeAdapter(ExportedObject, config=ConfigDict(strict=True, allow_inf_nan=False))
Split = Literal["train", "validation", "test"]
ModelId = Literal["logistic_regression", "decision_tree", "ann"]
EVIDENCE_ID_PATTERN = r"[A-Za-z0-9_-]{1,128}"


class Cohort(EvidenceRecord):
    split: Split | Literal["external"]
    split_id: IdentityText
    sample_count: NonNegativeInt
    dataset_revision: IdentityText | None = None


class Conditions(EvidenceRecord):
    hardware: IdentityText
    software_versions: Annotated[dict[IdentityText, IdentityText], Field(min_length=1)]


class TimingConditions(Conditions):
    timing_protocol: IdentityText


MeasurementValue = TypeVar("MeasurementValue")


class Measurement(EvidenceRecord, Generic[MeasurementValue]):
    value: MeasurementValue
    reason: object = Field(default=None, exclude=True)

    def to_dict(self) -> dict[str, object]:
        record = self.model_dump(mode="json", exclude_unset=True)
        if self.value is None:
            record["reason"] = _undefined_reason(self.reason)
        return record


Observation = Measurement[NonNegativeNumber | None]


class ComputationalMetric(EvidenceRecord):
    unit: IdentityText
    cohort: Cohort | None = None
    scope: IdentityText | None = None
    value: object = Field(default=None, exclude=True)
    reason: object = Field(default=None, exclude=True)
    aggregates: object = Field(default=None, exclude=True)

    def to_dict(self) -> dict[str, object] | None:
        headline = (
            _read_observation({"value": self.value, "reason": self.reason})
            if "value" in self.model_fields_set else None
        )
        named_values = _valid_named_values(self.aggregates)
        aggregates = {name: _read_observation(value) for name, value in named_values.items()}
        if headline is None and all(aggregate is None for aggregate in aggregates.values()):
            return None
        record = self.model_dump(mode="json", exclude_unset=True)
        if headline is None:
            reason = INVALID if "value" in self.model_fields_set else MISSING
            record.update(value=None, reason=reason.to_dict())
        else:
            record.update(headline.to_dict())
        if "aggregates" in self.model_fields_set:
            record["aggregates"] = {
                name: aggregate.to_dict() if aggregate is not None else {"value": None, "reason": INVALID.to_dict()}
                for name, aggregate in aggregates.items()
            }
            if not isinstance(self.aggregates, dict) or len(aggregates) != len(self.aggregates):
                record["aggregates_reason"] = INVALID.to_dict()
        return record


class ComputationalRecord(EvidenceRecord):
    dataset_revision: IdentityText
    model_version: IdentityText
    measurement_conditions: TimingConditions
    metrics: dict[str, object]


class ExperimentResult(Measurement[ExportedJson]):
    unit: IdentityText | None = None
    cohort: Cohort | None = None


class ExperimentRecord(EvidenceRecord):
    model_id: ModelId
    model_version: IdentityText
    dataset_revision: IdentityText
    configuration: ExportedObject
    seed: NonNegativeInt
    changed_variable: IdentityText
    cohort: Cohort
    protocol: IdentityText
    measurement_conditions: Conditions
    results: dict[str, object]
    evidence_file_ids: object = Field(default=None, exclude=True)


class DatasetSplit(EvidenceRecord):
    split_id: IdentityText
    size: NonNegativeInt
    label_support: dict[IdentityText, NonNegativeInt]


class FittedPreprocessing(EvidenceRecord):
    feature_schema_version: PositiveInt
    feature_names: TextList
    fit_split_id: IdentityText
    preprocessor_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class DatasetPreparation(EvidenceRecord):
    dataset_revision: IdentityText
    label_schema_version: PositiveInt
    class_ids: TextList
    splits: dict[Split, DatasetSplit]
    preprocessing: FittedPreprocessing
    label_verification: object = Field(default=None, exclude=True)
    cleaning: object = Field(default=None, exclude=True)
    duplicate_grouping: object = Field(default=None, exclude=True)
    training_subset: object = Field(default=None, exclude=True)

    @model_validator(mode="after")
    def validate_split_support(self) -> Self:
        class_ids = set(self.class_ids)
        if len(class_ids) != len(self.class_ids) or self.splits.keys() != {"train", "validation", "test"}:
            raise ValueError("Dataset preparation requires distinct classes and all three splits.")
        if len({split.split_id for split in self.splits.values()}) != len(self.splits):
            raise ValueError("Dataset preparation requires distinct split IDs.")
        for split in self.splits.values():
            if split.label_support.keys() != class_ids or sum(split.label_support.values()) != split.size:
                raise ValueError("Label support must cover the recorded classes and split size.")
        return self

    def to_dict(self) -> dict[str, object]:
        record = self.model_dump(mode="json", exclude_unset=True)
        reasons = {}
        for name in ("label_verification", "cleaning", "duplicate_grouping", "training_subset"):
            if name not in self.model_fields_set:
                continue
            value = getattr(self, name)
            try:
                record[name] = EXPORTED_OBJECT.validate_python(value) if value is not None else None
            except ValidationError:
                record[name] = None
                reasons[name] = INVALID.to_dict()
        if reasons:
            record["context_reasons"] = reasons
        return record


COMPUTATIONAL_METRICS = (
    "training_wall_time", "peak_training_ram", "inference_latency", "throughput", "serialized_model_size",
)


@dataclass(frozen=True)
class RecordContext:
    manifest: BundleManifest
    shared_identity_matches: bool
    current_model_revisions: Mapping[str, str]
    class_ids: tuple[str, ...]
    feature_names: tuple[str, ...]

    def model_matches(self, model_id: str, model_version: str, dataset_revision: str) -> bool:
        return (
            self.current_model_revisions.get(model_id) == model_version
            and self.manifest.dataset_revision == dataset_revision
        )

    def cohort_matches(self, cohort: Cohort) -> bool:
        return (
            cohort.dataset_revision in (None, self.manifest.dataset_revision)
            and self.manifest.split_ids.get(cohort.split) == cohort.split_id
            and tuple(self.manifest.split_ids.values()).count(cohort.split_id) == 1
        )

    def dataset_matches(self, record: DatasetPreparation) -> bool:
        return (
            self.shared_identity_matches
            and record.dataset_revision == self.manifest.dataset_revision
            and record.label_schema_version == self.manifest.label_schema_version
            and record.class_ids == self.class_ids
            and {name: split.split_id for name, split in record.splits.items()} == self.manifest.split_ids
            and record.preprocessing.feature_schema_version == self.manifest.feature_schema_version
            and record.preprocessing.feature_names == self.feature_names
            and record.preprocessing.fit_split_id == self.manifest.split_ids["train"]
            and record.preprocessing.preprocessor_sha256 == self.manifest.preprocessor.sha256
        )


def _unavailable(value: object) -> dict[str, object]:
    return {"status": "unavailable", "reason": (MISSING if value is None else INVALID).to_dict(), "record": None}


def _undefined_reason(reason: object) -> dict[str, str]:
    return UNDEFINED_REASONS.get(reason if isinstance(reason, str) else "", UNDEFINED).to_dict()


def _valid_named_values(value: object) -> dict[str, object]:
    fields = {}
    if isinstance(value, dict):
        for name, data in value.items():
            try:
                nonblank_utf8_byte_length(name)
            except ValueError:
                continue
            fields[name] = data
    return fields


def _read_observation(value: object) -> Observation | None:
    try:
        return Observation.model_validate(value)
    except ValidationError:
        return None


def _readable(record: dict[str, object], current: bool) -> dict[str, object]:
    return {
        "status": "current" if current else "historical",
        "reason": None if current else HISTORICAL.to_dict(),
        "record": record,
    }


def _computational_metric(
    name: str, value: object, current: bool, context: RecordContext,
) -> dict[str, object]:
    try:
        metric = ComputationalMetric.model_validate(value)
    except ValidationError:
        return _unavailable(value)
    if name != "serialized_model_size" and metric.cohort is None:
        return _unavailable(value)
    if name == "inference_latency" and metric.scope is None:
        return _unavailable(value)
    reading = metric.to_dict()
    if reading is None:
        return _unavailable(value)
    return _readable(reading, current and (metric.cohort is None or context.cohort_matches(metric.cohort)))


def _computational_record(model_id: str, value: object, context: RecordContext) -> dict[str, object]:
    try:
        record = ComputationalRecord.model_validate(value)
    except ValidationError:
        return _unavailable(value)
    current = context.model_matches(model_id, record.model_version, record.dataset_revision)
    metrics = {
        name: _computational_metric(name, record.metrics.get(name), current, context)
        for name in COMPUTATIONAL_METRICS
    }
    if all(metric["record"] is None for metric in metrics.values()):
        return _unavailable(value)
    current = any(metric["status"] == "current" for metric in metrics.values())
    return _readable({**record.model_dump(mode="json", exclude={"metrics"}), "metrics": metrics}, current)


def read_computational(value: object, context: RecordContext) -> dict[str, object]:
    if not isinstance(value, dict):
        return {model_id: _unavailable(value) for model_id in MODEL_IDS}
    return {model_id: _computational_record(model_id, value.get(model_id), context) for model_id in MODEL_IDS}


def _experiment_result(value: object, current_model: bool, cohort: Cohort, context: RecordContext) -> dict[str, object]:
    try:
        result = ExperimentResult.model_validate(value)
    except ValidationError:
        return _unavailable(value)
    return _readable(result.to_dict(), current_model and context.cohort_matches(result.cohort or cohort))


def _experiment_record(value: object, context: RecordContext) -> dict[str, object]:
    try:
        record = ExperimentRecord.model_validate(value)
    except ValidationError:
        return _unavailable(value)
    current_model = context.model_matches(record.model_id, record.model_version, record.dataset_revision)
    results = {
        name: _experiment_result(result, current_model, record.cohort, context)
        for name, result in _valid_named_values(record.results).items()
    }
    if all(result["record"] is None for result in results.values()):
        return _unavailable(value)
    metadata = record.model_dump(mode="json", exclude={"results"}, exclude_unset=True)
    if len(results) != len(record.results):
        metadata["results_reason"] = INVALID.to_dict()
    if "evidence_file_ids" in record.model_fields_set:
        references = record.evidence_file_ids
        file_ids = [
            item for item in references if isinstance(item, str) and re.fullmatch(EVIDENCE_ID_PATTERN, item)
        ] if isinstance(references, list) else []
        metadata["evidence_file_ids"] = file_ids
        if not isinstance(references, list) or len(file_ids) != len(references):
            metadata["evidence_file_ids_reason"] = INVALID.to_dict()
    current = (
        context.cohort_matches(record.cohort)
        and any(result["status"] == "current" for result in results.values())
    )
    return _readable({**metadata, "results": results}, current)


def read_experiments(value: object, context: RecordContext) -> dict[str, object]:
    records = {
        key: _experiment_record(record, context)
        for key, record in value.items() if re.fullmatch(EVIDENCE_ID_PATTERN, key)
    } if isinstance(value, dict) else {}
    statuses = {record["status"] for record in records.values()}
    if "current" in statuses:
        return {"status": "current", "reason": None, "records": records}
    if "historical" in statuses:
        return {"status": "historical", "reason": HISTORICAL.to_dict(), "records": records}
    return {"status": "unavailable", "reason": (MISSING if value is None else INVALID).to_dict(), "records": records}


def read_dataset_preparation(value: object, context: RecordContext) -> dict[str, object]:
    try:
        record = DatasetPreparation.model_validate(value)
    except ValidationError:
        return _unavailable(value)
    return _readable(record.to_dict(), context.dataset_matches(record))
