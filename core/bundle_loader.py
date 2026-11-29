"""Bundle v1 verification and read-only artifact loading."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Mapping
import zipfile

import numpy as np

from core.contracts import (
    MODEL_IDS,
    SUPPORTED_BUNDLE_SCHEMA_VERSION,
    SUPPORTED_FEATURE_SCHEMA_VERSION,
    SUPPORTED_LABEL_SCHEMA_VERSION,
    ArtifactValidationError,
    BundleManifest,
    ComponentRef,
    LabelMap,
    ModelComponentRef,
    is_exact_int,
    require_non_empty_str,
    require_sha256_hex,
)
from core.features import Preprocessor
from core.models.logistic_regression import LogisticRegressionParams, validate_logistic_regression_arrays


@dataclass(frozen=True)
class LoadedLogisticRegressionHandle:
    """Validated Logistic Regression model handle ready for inference."""

    model_id: Literal["logistic_regression"]
    model_version: str
    source: Literal["trained"]
    params: LogisticRegressionParams


@dataclass(frozen=True)
class LoadedModelOutcome:
    """Per-model outcome from loading bundle v1."""

    model_id: str
    status: Literal["ready", "unavailable"]
    model_version: str | None
    source: Literal["trained", "mock"] | None
    reason_code: str | None
    reason_message: str | None
    handle: LoadedLogisticRegressionHandle | None = None


@dataclass(frozen=True)
class LoadedBundle:
    """Validated shared artifacts and per-model outcomes for one bundle root."""

    manifest: BundleManifest | None
    preprocessor: Preprocessor | None
    label_map: LabelMap | None
    models: dict[str, LoadedModelOutcome]
    shared_reason: tuple[str, str] | None = None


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


def _resolve_contained_file(bundle_root: Path, raw_path: str, *, missing_code: str) -> Path:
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


def _read_verified_component(bundle_root: Path, ref: ComponentRef, *, missing_code: str) -> bytes:
    resolved = _resolve_contained_file(bundle_root, ref.path, missing_code=missing_code)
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

    bundle_version = payload.get("bundle_schema_version")
    if not is_exact_int(bundle_version):
        raise ArtifactValidationError("BUNDLE_INVALID", "bundle_schema_version must be an integer.")
    if bundle_version != SUPPORTED_BUNDLE_SCHEMA_VERSION:
        raise ArtifactValidationError("UNSUPPORTED_SCHEMA_VERSION", "Bundle schema version is not supported.")

    feature_version = payload.get("feature_schema_version")
    if not is_exact_int(feature_version):
        raise ArtifactValidationError("BUNDLE_INVALID", "feature_schema_version must be an integer.")
    if feature_version != SUPPORTED_FEATURE_SCHEMA_VERSION:
        raise ArtifactValidationError("UNSUPPORTED_SCHEMA_VERSION", "Feature schema version is not supported.")

    label_version = payload.get("label_schema_version")
    if not is_exact_int(label_version):
        raise ArtifactValidationError("BUNDLE_INVALID", "label_schema_version must be an integer.")
    if label_version != SUPPORTED_LABEL_SCHEMA_VERSION:
        raise ArtifactValidationError("UNSUPPORTED_SCHEMA_VERSION", "Label schema version is not supported.")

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

    benchmark_ref = None
    if payload.get("benchmark") is not None:
        benchmark_ref = _parse_component_ref(payload.get("benchmark"), code="BUNDLE_INVALID", label="Benchmark")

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
        benchmark=benchmark_ref,
    )


def _decode_json_object(raw_bytes: bytes, *, invalid_message: str) -> Any:
    try:
        return json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", invalid_message) from exc


def _load_logistic_regression(
    bundle_root: Path,
    entry: ModelComponentRef | ArtifactValidationError | None,
    *,
    feature_count: int,
    class_count: int,
) -> LoadedModelOutcome:
    if entry is None:
        return LoadedModelOutcome(
            model_id="logistic_regression",
            status="unavailable",
            model_version=None,
            source=None,
            reason_code="MODEL_ARTIFACT_MISSING",
            reason_message="Logistic Regression is not configured in the installed bundle.",
        )
    if isinstance(entry, ArtifactValidationError):
        return LoadedModelOutcome(
            model_id="logistic_regression",
            status="unavailable",
            model_version=None,
            source=None,
            reason_code=entry.code,
            reason_message=entry.safe_message,
        )

    try:
        raw_bytes = _read_verified_component(
            bundle_root,
            ComponentRef(path=entry.path, sha256=entry.sha256),
            missing_code="MODEL_ARTIFACT_MISSING",
        )
        try:
            with np.load(io.BytesIO(raw_bytes), allow_pickle=False) as archive:
                arrays = {name: archive[name] for name in archive.files}
        except (OSError, ValueError, zipfile.BadZipFile, EOFError, KeyError) as exc:
            raise ArtifactValidationError(
                "MODEL_ARTIFACT_INVALID",
                "Logistic Regression parameter archive is unreadable or invalid.",
            ) from exc

        params = validate_logistic_regression_arrays(arrays, feature_count=feature_count, class_count=class_count)
    except ArtifactValidationError as exc:
        return LoadedModelOutcome(
            model_id="logistic_regression",
            status="unavailable",
            model_version=None,
            source=None,
            reason_code=exc.code,
            reason_message=exc.safe_message,
        )

    return LoadedModelOutcome(
        model_id="logistic_regression",
        status="ready",
        model_version=entry.model_version,
        source="trained",
        reason_code=None,
        reason_message=None,
        handle=LoadedLogisticRegressionHandle(
            model_id="logistic_regression",
            model_version=entry.model_version,
            source="trained",
            params=params,
        ),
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


def load_bundle(bundle_dir: Path) -> LoadedBundle:
    """Validate and load bundle v1 shared state and supported models without training."""

    try:
        if not bundle_dir.exists() or not bundle_dir.is_dir():
            reason = ("BUNDLE_MISSING", "No model bundle is installed.")
            return LoadedBundle(
                manifest=None,
                preprocessor=None,
                label_map=None,
                models=_all_unavailable_from_shared(*reason),
                shared_reason=reason,
            )
        bundle_root = bundle_dir.resolve(strict=True)
    except OSError:
        reason = ("BUNDLE_MISSING", "No model bundle is installed.")
        return LoadedBundle(
            manifest=None,
            preprocessor=None,
            label_map=None,
            models=_all_unavailable_from_shared(*reason),
            shared_reason=reason,
        )

    try:
        manifest_path = _resolve_contained_file(bundle_root, "manifest.json", missing_code="BUNDLE_MISSING")
        try:
            manifest_bytes = manifest_path.read_bytes()
        except OSError as exc:
            raise ArtifactValidationError("BUNDLE_MISSING", "Bundle manifest could not be read.") from exc

        manifest = _parse_manifest(manifest_bytes)

        pre_bytes = _read_verified_component(bundle_root, manifest.preprocessor, missing_code="COMPONENT_MISSING")
        pre_payload = _decode_json_object(pre_bytes, invalid_message="Preprocessor artifact is not valid UTF-8 JSON.")
        preprocessor = Preprocessor.from_dict(pre_payload)
        if preprocessor.feature_schema_version != manifest.feature_schema_version:
            raise ArtifactValidationError("UNSUPPORTED_SCHEMA_VERSION", "Preprocessor schema version does not match manifest.")

        labels_bytes = _read_verified_component(bundle_root, manifest.labels, missing_code="COMPONENT_MISSING")
        labels_payload = _decode_json_object(labels_bytes, invalid_message="Labels artifact is not valid UTF-8 JSON.")
        label_map = LabelMap.from_dict(labels_payload)
        if label_map.label_schema_version != manifest.label_schema_version:
            raise ArtifactValidationError("UNSUPPORTED_SCHEMA_VERSION", "Label schema version does not match manifest.")
    except ArtifactValidationError as exc:
        reason = (exc.code, exc.safe_message)
        return LoadedBundle(
            manifest=None,
            preprocessor=None,
            label_map=None,
            models=_all_unavailable_from_shared(*reason),
            shared_reason=reason,
        )

    feature_count = len(preprocessor.feature_names)
    class_count = len(label_map.classes)
    outcomes = {
        "logistic_regression": _load_logistic_regression(
            bundle_root,
            manifest.models.get("logistic_regression"),
            feature_count=feature_count,
            class_count=class_count,
        ),
        "decision_tree": LoadedModelOutcome(
            model_id="decision_tree",
            status="unavailable",
            model_version=None,
            source=None,
            reason_code="MODEL_NOT_SUPPORTED",
            reason_message="Decision Tree inference is not enabled in this build.",
        ),
        "ann": LoadedModelOutcome(
            model_id="ann",
            status="unavailable",
            model_version=None,
            source=None,
            reason_code="MODEL_NOT_SUPPORTED",
            reason_message="ANN inference is not enabled in this build.",
        ),
    }

    return LoadedBundle(
        manifest=manifest,
        preprocessor=preprocessor,
        label_map=label_map,
        models=outcomes,
        shared_reason=None,
    )
