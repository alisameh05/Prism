"""Verify whether installed benchmark evidence belongs to the trained bundle."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from core.bundle_loader import read_verified_component
from core.contracts import (
    MODEL_IDS,
    ArtifactValidationError,
    BundleManifest,
    LabelMap,
    require_supported_version,
)
from core.features import Preprocessor

from backend.services.readiness import ComponentReadiness, ReadinessReason


_EVIDENCE_UNAVAILABLE = "Benchmark evidence is not verified for the installed trained bundle."


def _unavailable() -> ComponentReadiness:
    return ComponentReadiness(
        status="unavailable",
        reason=ReadinessReason(code="EVIDENCE_UNAVAILABLE", message=_EVIDENCE_UNAVAILABLE),
    )


def _matches_evidence(
    payload: Any,
    *,
    manifest: BundleManifest,
    preprocessor: Preprocessor,
    label_map: LabelMap,
    trained_model_versions: Mapping[str, str],
) -> bool:
    if not isinstance(payload, dict) or set(payload) != {
        "benchmark_schema_version",
        "bundle_id",
        "dataset_revision",
        "feature_schema_version",
        "feature_names",
        "label_schema_version",
        "classes",
        "evaluation_split",
        "split_id",
        "models",
    }:
        return False

    try:
        require_supported_version(
            payload["benchmark_schema_version"],
            1,
            invalid_code="EVIDENCE_UNAVAILABLE",
            label="benchmark_schema_version",
        )
        require_supported_version(
            payload["feature_schema_version"],
            manifest.feature_schema_version,
            invalid_code="EVIDENCE_UNAVAILABLE",
            label="feature_schema_version",
        )
        require_supported_version(
            payload["label_schema_version"],
            manifest.label_schema_version,
            invalid_code="EVIDENCE_UNAVAILABLE",
            label="label_schema_version",
        )
    except ArtifactValidationError:
        return False

    if (
        payload["bundle_id"] != manifest.bundle_id
        or payload["dataset_revision"] != manifest.dataset_revision
        or payload["feature_schema_version"] != manifest.feature_schema_version
        or payload["feature_names"] != list(preprocessor.feature_names)
        or payload["label_schema_version"] != manifest.label_schema_version
        or payload["classes"] != label_map.to_dict()["classes"]
        or payload["evaluation_split"] != "test"
        or payload["split_id"] != manifest.split_ids.get("test")
    ):
        return False

    raw_models = payload["models"]
    if not isinstance(raw_models, dict) or set(raw_models) != set(MODEL_IDS):
        return False
    if set(trained_model_versions) != set(MODEL_IDS):
        return False
    for model_id in MODEL_IDS:
        identity = raw_models[model_id]
        if (
            not isinstance(identity, dict)
            or set(identity) != {"model_version", "source"}
            or identity["model_version"] != trained_model_versions[model_id]
            or identity["source"] != "trained"
        ):
            return False
    return True


def check_benchmark_evidence_readiness(
    bundle_dir: Path,
    *,
    manifest: BundleManifest | None,
    preprocessor: Preprocessor | None,
    label_map: LabelMap | None,
    trained_model_versions: Mapping[str, str],
) -> ComponentReadiness:
    """Return readiness only when digest, provenance, schemas, split, and revisions match."""

    if manifest is None or preprocessor is None or label_map is None:
        return _unavailable()
    evidence_ref = manifest.benchmark
    if evidence_ref is None or isinstance(evidence_ref, ArtifactValidationError):
        return _unavailable()

    try:
        bundle_root = bundle_dir.resolve(strict=True)
        evidence_bytes = read_verified_component(
            bundle_root,
            evidence_ref,
            missing_code="EVIDENCE_UNAVAILABLE",
        )
        payload = json.loads(evidence_bytes.decode("utf-8"))
    except (OSError, RuntimeError, UnicodeDecodeError, json.JSONDecodeError, ArtifactValidationError):
        return _unavailable()

    if not _matches_evidence(
        payload,
        manifest=manifest,
        preprocessor=preprocessor,
        label_map=label_map,
        trained_model_versions=trained_model_versions,
    ):
        return _unavailable()
    return ComponentReadiness(status="ready", reason=None)
