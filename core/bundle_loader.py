"""Bundle v1 verification and read-only artifact loading."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Literal, Mapping, Protocol, TypeVar
import zipfile

import numpy as np
from numpy.lib.npyio import NpzFile

from core.calibration import BundleCalibration, ModelCalibration
from core.contracts import (
    MODEL_IDS,
    SUPPORTED_BUNDLE_SCHEMA_VERSION,
    SUPPORTED_FEATURE_SCHEMA_VERSIONS,
    SUPPORTED_LABEL_SCHEMA_VERSION,
    ArtifactValidationError,
    BundleManifest,
    ComponentRef,
    LabelMap,
    ModelComponentRef,
    is_exact_int,
    require_non_empty_str,
    require_sha256_hex,
    require_supported_version,
)
from core.features import Preprocessor
from core.models.ann import (
    ANNParams,
    predict_one as predict_ann_one,
    predict_proba as predict_ann_proba,
    validate_ann_arrays,
)
from core.models.decision_tree import (
    DecisionTreeParams,
    predict_one as predict_decision_tree_one,
    predict_proba as predict_decision_tree_proba,
    validate_decision_tree_arrays,
)
from core.models.logistic_regression import (
    LogisticRegressionParams,
    predict_one as predict_logistic_regression_one,
    predict_proba as predict_logistic_regression_proba,
    validate_logistic_regression_arrays,
)

_ParamsT = TypeVar("_ParamsT")


class ModelHandle(Protocol):
    """Protocol implemented by validated runtime model inference handles."""

    @property
    def model_id(self) -> str: ...

    @property
    def model_version(self) -> str: ...

    @property
    def source(self) -> Literal["trained", "mock"]: ...

    def predict(self, features: np.ndarray) -> tuple[int, float]: ...


class TrainedModelHandle(ModelHandle, Protocol):
    """Loaded model with access to all class probabilities in label-map order."""

    def predict_proba(self, features: np.ndarray) -> np.ndarray: ...


def _top_class(probabilities: np.ndarray) -> tuple[int, float]:
    """The first-highest class and its probability, exactly as the uncalibrated ``predict_one`` functions pick it."""

    class_index = int(np.argmax(probabilities))
    return class_index, float(min(1.0, max(0.0, probabilities[class_index])))


@dataclass(frozen=True)
class LoadedLogisticRegressionHandle:
    """Validated Logistic Regression model handle ready for inference."""

    model_id: Literal["logistic_regression"]
    model_version: str
    source: Literal["trained"]
    params: LogisticRegressionParams
    calibration: ModelCalibration | None = None

    def predict(self, features: np.ndarray) -> tuple[int, float]:
        """Run the Logistic Regression forward pass on one standardized feature vector."""

        if self.calibration is None:
            return predict_logistic_regression_one(features, self.params)
        return _top_class(self.predict_proba(features))

    def predict_proba(self, features: np.ndarray) -> np.ndarray:
        probabilities = predict_logistic_regression_proba(features, self.params)
        return probabilities if self.calibration is None else self.calibration.apply_to_probabilities(probabilities)


@dataclass(frozen=True)
class LoadedDecisionTreeHandle:
    """Validated Decision Tree model handle ready for inference."""

    model_id: Literal["decision_tree"]
    model_version: str
    source: Literal["trained"]
    params: DecisionTreeParams
    calibration: ModelCalibration | None = None

    def predict(self, features: np.ndarray) -> tuple[int, float]:
        """Run the Decision Tree forward pass on one standardized feature vector."""

        if self.calibration is None:
            return predict_decision_tree_one(features, self.params)
        return _top_class(self.predict_proba(features))

    def predict_proba(self, features: np.ndarray) -> np.ndarray:
        smoothing = 0.0 if self.calibration is None else float(self.calibration.smoothing or 0.0)
        return predict_decision_tree_proba(features, self.params, smoothing)


@dataclass(frozen=True)
class LoadedANNHandle:
    """Validated ANN model handle ready for inference."""

    model_id: Literal["ann"]
    model_version: str
    source: Literal["trained"]
    params: ANNParams
    calibration: ModelCalibration | None = None

    def predict(self, features: np.ndarray) -> tuple[int, float]:
        """Run the ANN forward pass on one standardized feature vector."""

        if self.calibration is None:
            return predict_ann_one(features, self.params)
        return _top_class(self.predict_proba(features))

    def predict_proba(self, features: np.ndarray) -> np.ndarray:
        probabilities = predict_ann_proba(features, self.params)
        return probabilities if self.calibration is None else self.calibration.apply_to_probabilities(probabilities)


@dataclass(frozen=True)
class LoadedModelOutcome:
    """Per-model outcome from loading bundle v1."""

    model_id: str
    status: Literal["ready", "unavailable"]
    model_version: str | None
    source: Literal["trained", "mock"] | None
    reason_code: str | None
    reason_message: str | None
    handle: TrainedModelHandle | None = None


@dataclass(frozen=True)
class LoadedBundle:
    """Validated manifest, shared artifacts, and model outcomes for one bundle root."""

    manifest: BundleManifest | None
    preprocessor: Preprocessor | None
    label_map: LabelMap | None
    models: dict[str, LoadedModelOutcome]
    shared_reason: tuple[str, str] | None = None
    calibration: BundleCalibration | None = None


def _is_safe_relative_path(raw_path: str) -> bool:
    if not raw_path or "\x00" in raw_path or "\\" in raw_path or ":" in raw_path:
        return False
    if raw_path.startswith("/"):
        return False
    posix = PurePosixPath(raw_path)
    if posix.is_absolute():
        return False
    parts = posix.parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        return False
    return True


def resolve_contained_file(bundle_root: Path, raw_path: str, *, missing_code: str) -> Path:
    """Resolve a portable relative path to a regular file below a resolved root."""
    if not _is_safe_relative_path(raw_path):
        raise ArtifactValidationError(
            "COMPONENT_PATH_INVALID",
            "Component path must be a relative path within the bundle root.",
        )

    candidate = bundle_root.joinpath(*PurePosixPath(raw_path).parts)
    if not os.path.lexists(candidate):
        raise ArtifactValidationError(missing_code, "Required bundle component is missing.")

    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise ArtifactValidationError(
            "COMPONENT_PATH_INVALID",
            "Component path could not be resolved within the bundle root.",
        ) from exc

    if resolved == bundle_root or not resolved.is_relative_to(bundle_root):
        raise ArtifactValidationError(
            "COMPONENT_PATH_INVALID",
            "Component path escapes the configured bundle root.",
        )
    if not resolved.is_file():
        raise ArtifactValidationError(
            "COMPONENT_PATH_INVALID",
            "Component path must refer to a regular file.",
        )
    return resolved


def read_verified_component(bundle_root: Path, ref: ComponentRef, *, missing_code: str) -> bytes:
    """Read one bundle component after containment and digest verification."""
    resolved = resolve_contained_file(bundle_root, ref.path, missing_code=missing_code)
    try:
        data = resolved.read_bytes()
    except OSError as exc:
        raise ArtifactValidationError(missing_code, "Bundle component could not be read.") from exc

    digest = hashlib.sha256(data).hexdigest()
    if digest != ref.sha256:
        raise ArtifactValidationError(
            "COMPONENT_DIGEST_MISMATCH",
            "Bundle component failed SHA-256 verification.",
        )
    return data


def _parse_component_ref(raw: Any, *, code: str, label: str) -> ComponentRef:
    if not isinstance(raw, Mapping):
        raise ArtifactValidationError(code, f"{label} reference must be a JSON object.")
    path = require_non_empty_str(raw.get("path"), code, f"{label} path must be a non-empty string.")
    sha256 = require_sha256_hex(raw.get("sha256"), code, f"{label} sha256 must be a 64-character hex digest.")
    return ComponentRef(path=path, sha256=sha256)


def _parse_manifest(raw_bytes: bytes) -> BundleManifest:
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ArtifactValidationError("BUNDLE_INVALID", "Bundle manifest is not valid UTF-8 JSON.") from exc

    if not isinstance(payload, Mapping):
        raise ArtifactValidationError("BUNDLE_INVALID", "Bundle manifest must be a JSON object.")

    bundle_version = require_supported_version(
        payload.get("bundle_schema_version"),
        SUPPORTED_BUNDLE_SCHEMA_VERSION,
        invalid_code="BUNDLE_INVALID",
        label="bundle_schema_version",
    )
    feature_version = payload.get("feature_schema_version")
    if not is_exact_int(feature_version):
        raise ArtifactValidationError("BUNDLE_INVALID", "feature_schema_version must be an integer.")
    if feature_version not in SUPPORTED_FEATURE_SCHEMA_VERSIONS:
        raise ArtifactValidationError("UNSUPPORTED_SCHEMA_VERSION", "feature_schema_version is not supported.")
    label_version = require_supported_version(
        payload.get("label_schema_version"),
        SUPPORTED_LABEL_SCHEMA_VERSION,
        invalid_code="BUNDLE_INVALID",
        label="label_schema_version",
    )

    bundle_id = require_non_empty_str(payload.get("bundle_id"), "BUNDLE_INVALID", "bundle_id must be a non-empty string.")
    dataset_revision = require_non_empty_str(
        payload.get("dataset_revision"),
        "BUNDLE_INVALID",
        "dataset_revision must be a non-empty string.",
    )

    raw_splits = payload.get("split_ids")
    if not isinstance(raw_splits, Mapping):
        raise ArtifactValidationError("BUNDLE_INVALID", "split_ids must be a JSON object.")
    split_ids: dict[str, str] = {}
    for split_key in ("train", "validation", "test"):
        split_ids[split_key] = require_non_empty_str(
            raw_splits.get(split_key),
            "BUNDLE_INVALID",
            f"split_ids.{split_key} must be a non-empty string.",
        )

    raw_shared = payload.get("shared")
    if not isinstance(raw_shared, Mapping):
        raise ArtifactValidationError("BUNDLE_INVALID", "shared component mapping is required.")
    preprocessor_ref = _parse_component_ref(raw_shared.get("preprocessor"), code="BUNDLE_INVALID", label="Preprocessor")
    labels_ref = _parse_component_ref(raw_shared.get("labels"), code="BUNDLE_INVALID", label="Labels")

    raw_models = payload.get("models")
    if not isinstance(raw_models, Mapping):
        raise ArtifactValidationError("BUNDLE_INVALID", "models mapping is required in manifest.")

    parsed_models: dict[str, ModelComponentRef | ArtifactValidationError] = {}
    for model_id, entry in raw_models.items():
        if model_id not in MODEL_IDS:
            raise ArtifactValidationError("BUNDLE_INVALID", "Manifest references an unknown model identifier.")
        if not isinstance(entry, Mapping):
            parsed_models[model_id] = ArtifactValidationError(
                "MODEL_ARTIFACT_INVALID",
                "Model manifest entry must be a JSON object.",
            )
            continue
        try:
            model_version = require_non_empty_str(
                entry.get("model_version"),
                "MODEL_ARTIFACT_INVALID",
                "Model version must be a non-empty string.",
            )
            path = require_non_empty_str(
                entry.get("path"),
                "MODEL_ARTIFACT_INVALID",
                "Model path must be a non-empty string.",
            )
            sha256 = require_sha256_hex(
                entry.get("sha256"),
                "MODEL_ARTIFACT_INVALID",
                "Model sha256 must be a 64-character hex digest.",
            )
            parsed_models[model_id] = ModelComponentRef(
                model_id=model_id,
                model_version=model_version,
                path=path,
                sha256=sha256,
            )
        except ArtifactValidationError as exc:
            parsed_models[model_id] = exc

    raw_benchmark = payload.get("benchmark")
    benchmark: ComponentRef | ArtifactValidationError | None = None
    if raw_benchmark is not None:
        try:
            if not isinstance(raw_benchmark, Mapping) or set(raw_benchmark) != {"path", "sha256"}:
                raise ArtifactValidationError("BUNDLE_INVALID", "Benchmark reference must contain path and sha256.")
            benchmark = _parse_component_ref(raw_benchmark, code="BUNDLE_INVALID", label="Benchmark")
        except ArtifactValidationError as exc:
            # Benchmark evidence is optional and cannot disable inference readiness.
            benchmark = exc

    raw_calibration = payload.get("calibration")
    calibration_ref: ComponentRef | None = None
    if raw_calibration is not None:
        # Unlike benchmark evidence, a calibration that cannot be trusted must not fall back to raw scores silently.
        if not isinstance(raw_calibration, Mapping) or set(raw_calibration) != {"path", "sha256"}:
            raise ArtifactValidationError("BUNDLE_INVALID", "Calibration reference must contain path and sha256.")
        calibration_ref = _parse_component_ref(raw_calibration, code="BUNDLE_INVALID", label="Calibration")

    return BundleManifest(
        bundle_schema_version=bundle_version,
        bundle_id=bundle_id,
        feature_schema_version=feature_version,
        label_schema_version=label_version,
        dataset_revision=dataset_revision,
        split_ids=split_ids,
        preprocessor=preprocessor_ref,
        labels=labels_ref,
        models=parsed_models,
        benchmark=benchmark,
        calibration=calibration_ref,
    )


def _decode_json_object(raw_bytes: bytes, *, invalid_message: str) -> Any:
    try:
        return json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", invalid_message) from exc


def _load_npz_model(
    bundle_root: Path,
    *,
    model_id: str,
    display_name: str,
    entry: ModelComponentRef | ArtifactValidationError | None,
    validator: Callable[[Mapping[str, np.ndarray]], _ParamsT],
    handle_factory: Callable[[str, _ParamsT], TrainedModelHandle],
) -> LoadedModelOutcome:
    if entry is None:
        return LoadedModelOutcome(
            model_id=model_id,
            status="unavailable",
            model_version=None,
            source=None,
            reason_code="MODEL_ARTIFACT_MISSING",
            reason_message=f"{display_name} is not configured in the installed bundle.",
        )
    if isinstance(entry, ArtifactValidationError):
        return LoadedModelOutcome(
            model_id=model_id,
            status="unavailable",
            model_version=None,
            source=None,
            reason_code=entry.code,
            reason_message=entry.safe_message,
        )

    try:
        raw_bytes = read_verified_component(
            bundle_root,
            ComponentRef(path=entry.path, sha256=entry.sha256),
            missing_code="MODEL_ARTIFACT_MISSING",
        )
        archive: Any = None
        try:
            archive = np.load(io.BytesIO(raw_bytes), allow_pickle=False)
            if not isinstance(archive, NpzFile):
                raise ArtifactValidationError(
                    "MODEL_ARTIFACT_INVALID",
                    f"{display_name} artifact must be a NumPy .npz archive.",
                )
            arrays = {name: archive[name] for name in archive.files}
        except ArtifactValidationError:
            raise
        except (OSError, ValueError, TypeError, zipfile.BadZipFile, EOFError, KeyError) as exc:
            raise ArtifactValidationError(
                "MODEL_ARTIFACT_INVALID",
                f"{display_name} parameter archive is unreadable or invalid.",
            ) from exc
        finally:
            if hasattr(archive, "close"):
                archive.close()

        params = validator(arrays)
    except ArtifactValidationError as exc:
        return LoadedModelOutcome(
            model_id=model_id,
            status="unavailable",
            model_version=None,
            source=None,
            reason_code=exc.code,
            reason_message=exc.safe_message,
        )

    return LoadedModelOutcome(
        model_id=model_id,
        status="ready",
        model_version=entry.model_version,
        source="trained",
        reason_code=None,
        reason_message=None,
        handle=handle_factory(entry.model_version, params),
    )


def _all_unavailable_from_shared(code: str, message: str) -> dict[str, LoadedModelOutcome]:
    return {
        model_id: LoadedModelOutcome(
            model_id=model_id,
            status="unavailable",
            model_version=None,
            source=None,
            reason_code=code,
            reason_message=message,
        )
        for model_id in MODEL_IDS
    }


def _failed_bundle(code: str, message: str, *, manifest: BundleManifest | None = None) -> LoadedBundle:
    reason = (code, message)
    return LoadedBundle(
        manifest=manifest,
        preprocessor=None,
        label_map=None,
        models=_all_unavailable_from_shared(*reason),
        shared_reason=reason,
    )


def load_shared_artifacts(
    root: Path,
    preprocessor_ref: ComponentRef,
    labels_ref: ComponentRef,
    *,
    feature_schema_version: int,
    label_schema_version: int,
) -> tuple[Preprocessor, LabelMap]:
    """Read digest-bound bundle v1 shared state without requiring model artifacts."""
    pre_bytes = read_verified_component(root, preprocessor_ref, missing_code="COMPONENT_MISSING")
    pre_payload = _decode_json_object(pre_bytes, invalid_message="Preprocessor artifact is not valid UTF-8 JSON.")
    preprocessor = Preprocessor.from_dict(pre_payload)
    if preprocessor.feature_schema_version != feature_schema_version:
        raise ArtifactValidationError("UNSUPPORTED_SCHEMA_VERSION", "Preprocessor schema version does not match manifest.")

    labels_bytes = read_verified_component(root, labels_ref, missing_code="COMPONENT_MISSING")
    labels_payload = _decode_json_object(labels_bytes, invalid_message="Labels artifact is not valid UTF-8 JSON.")
    label_map = LabelMap.from_dict(labels_payload)
    if label_map.label_schema_version != label_schema_version:
        raise ArtifactValidationError("UNSUPPORTED_SCHEMA_VERSION", "Label schema version does not match manifest.")
    return preprocessor, label_map


def load_bundle(bundle_dir: Path) -> LoadedBundle:
    """Validate and load bundle v1 shared state and supported models without training."""

    try:
        if not bundle_dir.exists() or not bundle_dir.is_dir():
            return _failed_bundle("BUNDLE_MISSING", "No model bundle is installed.")
        bundle_root = bundle_dir.resolve(strict=True)
    except OSError:
        return _failed_bundle("BUNDLE_MISSING", "No model bundle is installed.")

    manifest = None
    try:
        manifest_path = resolve_contained_file(bundle_root, "manifest.json", missing_code="BUNDLE_MISSING")
        try:
            manifest_bytes = manifest_path.read_bytes()
        except OSError as exc:
            raise ArtifactValidationError("BUNDLE_MISSING", "Bundle manifest could not be read.") from exc

        manifest = _parse_manifest(manifest_bytes)

        preprocessor, label_map = load_shared_artifacts(
            bundle_root, manifest.preprocessor, manifest.labels,
            feature_schema_version=manifest.feature_schema_version,
            label_schema_version=manifest.label_schema_version,
        )
        calibration: BundleCalibration | None = None
        if manifest.calibration is not None:
            calibration_bytes = read_verified_component(bundle_root, manifest.calibration, missing_code="COMPONENT_MISSING")
            calibration = BundleCalibration.from_dict(
                _decode_json_object(calibration_bytes, invalid_message="Calibration artifact is not valid UTF-8 JSON."),
            )
    except ArtifactValidationError as exc:
        return _failed_bundle(exc.code, exc.safe_message, manifest=manifest)

    def calibration_for(model_id: str) -> ModelCalibration | None:
        return None if calibration is None else calibration.for_model(model_id)

    feature_count = len(preprocessor.feature_names)
    class_count = len(label_map.classes)
    outcomes = {
        "logistic_regression": _load_npz_model(
            bundle_root,
            model_id="logistic_regression",
            display_name="Logistic Regression",
            entry=manifest.models.get("logistic_regression"),
            validator=lambda arrays: validate_logistic_regression_arrays(
                arrays,
                feature_count=feature_count,
                class_count=class_count,
            ),
            handle_factory=lambda version, params: LoadedLogisticRegressionHandle(
                model_id="logistic_regression",
                model_version=version,
                source="trained",
                params=params,
                calibration=calibration_for("logistic_regression"),
            ),
        ),
        "decision_tree": _load_npz_model(
            bundle_root,
            model_id="decision_tree",
            display_name="Decision Tree",
            entry=manifest.models.get("decision_tree"),
            validator=lambda arrays: validate_decision_tree_arrays(
                arrays,
                feature_count=feature_count,
                class_count=class_count,
            ),
            handle_factory=lambda version, params: LoadedDecisionTreeHandle(
                model_id="decision_tree",
                model_version=version,
                source="trained",
                params=params,
                calibration=calibration_for("decision_tree"),
            ),
        ),
        "ann": _load_npz_model(
            bundle_root,
            model_id="ann",
            display_name="ANN",
            entry=manifest.models.get("ann"),
            validator=lambda arrays: validate_ann_arrays(
                arrays,
                feature_count=feature_count,
                class_count=class_count,
            ),
            handle_factory=lambda version, params: LoadedANNHandle(
                model_id="ann",
                model_version=version,
                source="trained",
                params=params,
                calibration=calibration_for("ann"),
            ),
        ),
    }

    return LoadedBundle(
        manifest=manifest,
        preprocessor=preprocessor,
        label_map=label_map,
        models=outcomes,
        shared_reason=None,
        calibration=calibration,
    )
