"""Readiness and admission validation for the configured held-out simulation sample pack."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Literal, Mapping

from core.contracts import LabelMap, is_exact_int

from backend.config import MAX_REQUEST_TEXT_BYTES, utf8_request_text_length
from backend.services.readiness import ComponentReadiness, ReadinessReason


SAMPLE_PACK_FILENAME = "sample-pack.json"
SAMPLE_PACK_UNAVAILABLE = ComponentReadiness(
    status="unavailable",
    reason=ReadinessReason(
        code="SAMPLE_PACK_UNAVAILABLE",
        message="Sample pack is missing, malformed, or not verified for the installed held-out split.",
    ),
)


@dataclass(frozen=True)
class SamplePackSample:
    """One verified held-out sample in its original pack order."""

    sample_id: str
    class_id: str
    request_text: str


@dataclass(frozen=True)
class ValidatedSamplePack:
    """Ordered, verified held-out sample pack snapshot suitable for binding to a run."""

    sample_pack_id: str
    dataset_revision: str
    split: Literal["test"]
    split_id: str
    samples: tuple[SamplePackSample, ...]

    def input_source_dict(self) -> dict[str, str]:
        return {
            "sample_pack_id": self.sample_pack_id,
            "dataset_revision": self.dataset_revision,
            "split": self.split,
            "split_id": self.split_id,
        }


@dataclass(frozen=True)
class SamplePackValidationResult:
    """Outcome of validating the local held-out sample pack."""

    readiness: ComponentReadiness
    snapshot: ValidatedSamplePack | None = None


def _unavailable_result() -> SamplePackValidationResult:
    return SamplePackValidationResult(readiness=SAMPLE_PACK_UNAVAILABLE, snapshot=None)


def validate_sample_pack(
    samples_dir: Path,
    *,
    dataset_revision: str | None,
    split_ids: Mapping[str, str] | None,
    label_map: LabelMap | None,
) -> SamplePackValidationResult:
    """Verify the configured sample pack and return its readiness and ordered snapshot."""

    if not _non_empty_string(dataset_revision) or split_ids is None or label_map is None:
        return _unavailable_result()
    expected_test_split = split_ids.get("test")
    if not _non_empty_string(expected_test_split):
        return _unavailable_result()

    pack_path = Path(samples_dir) / SAMPLE_PACK_FILENAME
    try:
        root = Path(samples_dir).resolve(strict=True)
        path = pack_path.resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            return _unavailable_result()
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError, RecursionError):
        return _unavailable_result()

    if not isinstance(payload, dict) or set(payload) != {
        "schema_version",
        "sample_pack_id",
        "dataset_revision",
        "split",
        "split_id",
        "samples",
    }:
        return _unavailable_result()
    if (
        not is_exact_int(payload["schema_version"])
        or payload["schema_version"] != 1
        or payload["dataset_revision"] != dataset_revision
        or payload["split"] != "test"
        or payload["split_id"] != expected_test_split
    ):
        return _unavailable_result()

    samples = payload["samples"]
    if not isinstance(samples, list) or len(samples) < 2:
        return _unavailable_result()

    class_ids = {entry.class_id for entry in label_map.classes}
    sample_ids: set[str] = set()
    validated_samples: list[SamplePackSample] = []
    has_normal = False
    has_malicious = False
    for sample in samples:
        if not isinstance(sample, dict) or set(sample) != {"sample_id", "class_id", "request_text"}:
            return _unavailable_result()
        sample_id = sample["sample_id"]
        class_id = sample["class_id"]
        request_text = sample["request_text"]
        try:
            utf8_request_text_length(sample_id)
            if utf8_request_text_length(request_text) > MAX_REQUEST_TEXT_BYTES:
                return _unavailable_result()
        except ValueError:
            return _unavailable_result()
        if sample_id in sample_ids or not _non_empty_string(class_id) or class_id not in class_ids:
            return _unavailable_result()
        sample_ids.add(sample_id)
        if class_id == "normal":
            has_normal = True
        else:
            has_malicious = True
        validated_samples.append(
            SamplePackSample(
                sample_id=sample_id,
                class_id=class_id,
                request_text=request_text,
            )
        )

    if not has_normal or not has_malicious:
        return _unavailable_result()
    try:
        expected_pack_id = _sample_pack_identity(payload)
    except UnicodeEncodeError:
        return _unavailable_result()
    if payload["sample_pack_id"] != expected_pack_id:
        return _unavailable_result()

    snapshot = ValidatedSamplePack(
        sample_pack_id=expected_pack_id,
        dataset_revision=dataset_revision,
        split="test",
        split_id=expected_test_split,
        samples=tuple(validated_samples),
    )
    return SamplePackValidationResult(readiness=ComponentReadiness(status="ready"), snapshot=snapshot)


def check_sample_pack_readiness(
    samples_dir: Path,
    *,
    dataset_revision: str | None,
    split_ids: Mapping[str, str] | None,
    label_map: LabelMap | None,
) -> ComponentReadiness:
    """Verify a local pack's shape, labels, and held-out provenance without exposing diagnostics."""

    return validate_sample_pack(
        samples_dir,
        dataset_revision=dataset_revision,
        split_ids=split_ids,
        label_map=label_map,
    ).readiness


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
