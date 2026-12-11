"""Shared Bundle v1 contracts, schema constants, and label mapping."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Literal, Mapping


MODEL_NAMES = {
    "logistic_regression": "Logistic Regression",
    "decision_tree": "Decision Tree",
    "ann": "Artificial Neural Network",
}
MODEL_IDS: tuple[str, ...] = tuple(MODEL_NAMES)
SUPPORTED_BUNDLE_SCHEMA_VERSION = 1
# New preprocessors are fitted with SUPPORTED_FEATURE_SCHEMA_VERSION; earlier bundles remain loadable.
SUPPORTED_FEATURE_SCHEMA_VERSION = 3
SUPPORTED_FEATURE_SCHEMA_VERSIONS: tuple[int, ...] = (1, 2, 3)
SUPPORTED_LABEL_SCHEMA_VERSION = 1
PARITY_RTOL = 1e-6
PARITY_ATOL = 1e-6

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class ArtifactValidationError(ValueError):
    """Sanitized bundle or model validation error with a stable readiness code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.safe_message = message


def is_exact_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def require_supported_version(
    value: Any,
    expected: int,
    *,
    invalid_code: str,
    label: str,
) -> int:
    if not is_exact_int(value):
        raise ArtifactValidationError(invalid_code, f"{label} must be an integer.")
    if value != expected:
        raise ArtifactValidationError("UNSUPPORTED_SCHEMA_VERSION", f"{label} is not supported.")
    return value


def require_non_empty_str(value: Any, code: str, message: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ArtifactValidationError(code, message)
    return value


def require_sha256_hex(value: Any, code: str, message: str) -> str:
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise ArtifactValidationError(code, message)
    return value


@dataclass(frozen=True)
class ClassDefinition:
    """One verified output class in the installed ordered label map."""

    index: int
    class_id: str
    display_label: str
    source_labels: tuple[str, ...]


@dataclass(frozen=True)
class LabelMap:
    """Ordered label map shared across training and runtime inference."""

    label_schema_version: int
    classes: tuple[ClassDefinition, ...]

    def by_index(self, index: int) -> ClassDefinition:
        if not is_exact_int(index) or not 0 <= index < len(self.classes):
            raise IndexError("Predicted class index is outside the installed label map.")
        return self.classes[index]

    @staticmethod
    def classification_for(class_id: str) -> Literal["normal", "malicious"]:
        return "normal" if class_id == "normal" else "malicious"

    def to_dict(self) -> dict[str, Any]:
        return {
            "label_schema_version": self.label_schema_version,
            "classes": [
                {
                    "index": entry.index,
                    "class_id": entry.class_id,
                    "display_label": entry.display_label,
                    "source_labels": list(entry.source_labels),
                }
                for entry in self.classes
            ],
        }

    @classmethod
    def from_dict(cls, payload: Any) -> LabelMap:
        if not isinstance(payload, Mapping):
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Label map must be a JSON object.")
        version = require_supported_version(
            payload.get("label_schema_version"),
            SUPPORTED_LABEL_SCHEMA_VERSION,
            invalid_code="SHARED_ARTIFACT_INVALID",
            label="Label schema version",
        )

        raw_classes = payload.get("classes")
        if not isinstance(raw_classes, list) or len(raw_classes) < 2:
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Label map must define at least two classes.")

        seen_ids: set[str] = set()
        seen_labels: set[str] = set()
        seen_sources: set[str] = set()
        parsed_classes: list[ClassDefinition] = []

        for expected_idx, item in enumerate(raw_classes):
            if not isinstance(item, Mapping):
                raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Each label entry must be a JSON object.")
            idx = item.get("index")
            if not is_exact_int(idx) or idx != expected_idx:
                raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Label class indices must be contiguous from 0.")
            class_id = require_non_empty_str(item.get("class_id"), "SHARED_ARTIFACT_INVALID", "Label class_id must be a non-empty string.")
            display_label = require_non_empty_str(item.get("display_label"), "SHARED_ARTIFACT_INVALID", "Label display_label must be a non-empty string.")

            if class_id in seen_ids or display_label in seen_labels:
                raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Label class_id and display_label must be unique.")
            seen_ids.add(class_id)
            seen_labels.add(display_label)

            raw_sources = item.get("source_labels")
            if not isinstance(raw_sources, list) or not raw_sources:
                raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Each label entry must declare non-empty source_labels.")
            sources: list[str] = []
            for source_label in raw_sources:
                cleaned_source = require_non_empty_str(source_label, "SHARED_ARTIFACT_INVALID", "Source labels must be non-empty strings.")
                lowered = cleaned_source.strip().lower()
                if lowered in seen_sources:
                    raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Source labels must be unique across classes.")
                seen_sources.add(lowered)
                sources.append(cleaned_source)

            parsed_classes.append(
                ClassDefinition(
                    index=idx,
                    class_id=class_id,
                    display_label=display_label,
                    source_labels=tuple(sources),
                )
            )

        if parsed_classes[0].class_id != "normal":
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Label map index 0 must be class_id 'normal'.")

        return cls(label_schema_version=version, classes=tuple(parsed_classes))


@dataclass(frozen=True)
class ComponentRef:
    """Relative path and SHA-256 digest of a bundle component."""

    path: str
    sha256: str


@dataclass(frozen=True)
class ModelComponentRef:
    """Bundle manifest entry for one model artifact."""

    model_id: str
    model_version: str
    path: str
    sha256: str


@dataclass(frozen=True)
class BundleManifest:
    """Validated bundle v1 manifest metadata."""

    bundle_schema_version: int
    bundle_id: str
    feature_schema_version: int
    label_schema_version: int
    dataset_revision: str
    split_ids: Mapping[str, str]
    preprocessor: ComponentRef
    labels: ComponentRef
    models: Mapping[str, ModelComponentRef | ArtifactValidationError]
    benchmark: ComponentRef | ArtifactValidationError | None = None
    calibration: ComponentRef | None = None
