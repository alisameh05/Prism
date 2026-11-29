"""Readiness validation for the configured held-out simulation sample pack."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from core.contracts import LabelMap

from backend.services.readiness import ComponentReadiness, ReadinessReason


SAMPLE_PACK_FILENAME = "sample-pack.json"
SAMPLE_PACK_UNAVAILABLE = ComponentReadiness(
    status="unavailable",
    reason=ReadinessReason(
        code="SAMPLE_PACK_UNAVAILABLE",
        message="Sample pack is missing, malformed, or not verified for the installed held-out split.",
    ),
)


def check_sample_pack_readiness(
    samples_dir: Path,
    *,
    dataset_revision: str | None,
    split_ids: Mapping[str, str] | None,
    label_map: LabelMap | None,
) -> ComponentReadiness:
    """Verify a local pack's shape, labels, and held-out provenance without exposing diagnostics."""

    if dataset_revision is None or split_ids is None or label_map is None:
        return SAMPLE_PACK_UNAVAILABLE
    expected_test_split = split_ids.get("test")
    if not expected_test_split:
        return SAMPLE_PACK_UNAVAILABLE

    pack_path = Path(samples_dir) / SAMPLE_PACK_FILENAME
    try:
        root = Path(samples_dir).resolve(strict=True)
        path = pack_path.resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            return SAMPLE_PACK_UNAVAILABLE
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError, RecursionError):
        return SAMPLE_PACK_UNAVAILABLE

    if not isinstance(payload, dict) or set(payload) != {
        "schema_version",
        "sample_pack_id",
        "dataset_revision",
        "split",
        "split_id",
        "samples",
    }:
        return SAMPLE_PACK_UNAVAILABLE
    if (
        type(payload["schema_version"]) is not int
        or payload["schema_version"] != 1
        or payload["dataset_revision"] != dataset_revision
        or payload["split"] != "test"
        or payload["split_id"] != expected_test_split
    ):
        return SAMPLE_PACK_UNAVAILABLE

    samples = payload["samples"]
    if not isinstance(samples, list) or len(samples) < 2:
        return SAMPLE_PACK_UNAVAILABLE

    class_ids = {entry.class_id for entry in label_map.classes}
    sample_ids: set[str] = set()
    has_normal = False
    has_malicious = False
    for sample in samples:
        if not isinstance(sample, dict) or set(sample) != {"sample_id", "class_id", "request_text"}:
            return SAMPLE_PACK_UNAVAILABLE
        sample_id = sample["sample_id"]
        class_id = sample["class_id"]
        request_text = sample["request_text"]
        if (
            not _non_empty_string(sample_id)
            or sample_id in sample_ids
            or not _non_empty_string(class_id)
            or class_id not in class_ids
            or not _non_empty_string(request_text)
        ):
            return SAMPLE_PACK_UNAVAILABLE
        sample_ids.add(sample_id)
        if class_id == "normal":
            has_normal = True
        else:
            has_malicious = True

    if not has_normal or not has_malicious:
        return SAMPLE_PACK_UNAVAILABLE
    if payload["sample_pack_id"] != _sample_pack_identity(payload):
        return SAMPLE_PACK_UNAVAILABLE
    return ComponentReadiness(status="ready")


def _non_empty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _sample_pack_identity(payload: Mapping[str, Any]) -> str:
    """Bind the pack ID to its samples and declared held-out provenance."""

    identity_payload = {
        "dataset_revision": payload["dataset_revision"],
        "split": payload["split"],
        "split_id": payload["split_id"],
        "samples": payload["samples"],
    }
    canonical = json.dumps(
        identity_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"
