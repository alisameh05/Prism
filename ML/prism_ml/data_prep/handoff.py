"""Integrity checks shared by the M1 producer and the M2-facing reader."""

from collections import Counter
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

from core.contracts import LabelMap

from .grouping import CONFLICT_DISPOSITION, GROUPING_RULE_VERSION
from .wamm import PreparationError, SourceSpec, WAMM_SOURCE, build_label_map

HANDOFF_VERSION = 1
MINIMUM_GROUPS_PER_CLASS = 3
REQUIRED_ARTIFACTS = (
    "dataset_receipt.json",
    "data_profile.json",
    "cleaning_report.json",
    "labels.json",
    "cleaned_rows.jsonl",
    "grouped_rows.jsonl",
)
_SHA256 = re.compile(r"[0-9a-f]{64}")
_IDENTITY_FIELDS = ("wamm_revision", "expected_git_blob", "observed_git_blob", "archive_sha256")


@dataclass(frozen=True)
class VerifiedHandoff:
    """Local files and ordered labels available after verification."""

    cleaned_rows_path: Path
    grouped_rows_path: Path
    label_map: LabelMap
    source_identity: dict[str, str]
    groups_per_class: dict[str, int]
    retained_rows: int
    retained_class_counts: dict[str, int]
    group_size_distribution: dict[int, int]
    artifact_digests: dict[str, str]


@dataclass(frozen=True)
class GroupedRows:
    """Rows of a verified cohort in M1 source order."""

    row_ids: tuple[str, ...]
    request_texts: tuple[str, ...]
    label_indices: tuple[int, ...]


def read_grouped_cohort(
    handoff: VerifiedHandoff, expected_groups: dict[str, int], expected_classes: dict[str, int],
    *, stage: str, mismatch_reason: str,
) -> GroupedRows:
    """Collect only the requested whole groups and verify the bytes used to select them."""
    path = handoff.grouped_rows_path
    indices = {entry.class_id: entry.index for entry in handoff.label_map.classes}
    group_rows: Counter[str] = Counter()
    class_rows: Counter[str] = Counter()
    digest = hashlib.sha256()
    ids: list[str] = []
    texts: list[str] = []
    labels: list[int] = []
    try:
        with path.open("rb") as stream:
            for line in stream:
                digest.update(line)
                row = json.loads(line)
                group_id = row["group_id"]
                if group_id in expected_groups:
                    class_id = row["class_id"]
                    ids.append(row["row_id"])
                    texts.append(row["request_text"])
                    labels.append(indices[class_id])
                    group_rows[group_id] += 1
                    class_rows[class_id] += 1
    except (KeyError, TypeError, ValueError, RecursionError):
        raise PreparationError(stage, "invalid_grouped_row", "Cannot read the verified M1 rows.") from None
    if digest.hexdigest() != handoff.artifact_digests[path.name]:
        raise PreparationError(stage, "m1_rows_changed", "M1 grouped rows changed after split verification.")
    if group_rows != expected_groups or class_rows != expected_classes:
        raise PreparationError(stage, mismatch_reason, "Selected rows do not match the verified whole groups.")
    return GroupedRows(tuple(ids), tuple(texts), tuple(labels))


def _read_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def _artifact_digest(path: Path) -> str:
    with path.open("rb") as artifact:
        return hashlib.file_digest(artifact, "sha256").hexdigest()


def _confined_file(directory: Path, name: str) -> Path:
    path = directory / name
    if path.is_symlink() or path.resolve() != path or not path.is_file():
        raise PreparationError("handoff", "missing_or_unsafe_artifact", "A required handoff file is missing or unsafe.")
    return path


def _count(value: object) -> bool:
    return type(value) is int and value >= 0


def _validate_evidence(
    directory: Path, source: SourceSpec, artifact_digests: dict[str, str]
) -> VerifiedHandoff:
    receipt = _read_json(_confined_file(directory, "dataset_receipt.json"))
    profile = _read_json(_confined_file(directory, "data_profile.json"))
    report = _read_json(_confined_file(directory, "cleaning_report.json"))
    labels = LabelMap.from_dict(_read_json(_confined_file(directory, "labels.json")))
    expected_labels, _ = build_label_map(source.label_mapping)
    identity = {field: receipt[field] for field in _IDENTITY_FIELDS}
    if (
        identity["wamm_revision"] != source.revision
        or identity["expected_git_blob"] != source.expected_git_blob
        or identity["observed_git_blob"] != source.expected_git_blob
        or not _SHA256.fullmatch(identity["archive_sha256"])
        or any(evidence["source_identity"] != identity for evidence in (profile, report))
    ):
        raise PreparationError("handoff", "source_identity_mismatch", "Handoff evidence does not match the verified source.")
    if labels != expected_labels or report["unresolved_vocabulary"] is not False:
        raise PreparationError("handoff", "class_map_mismatch", "The handoff does not preserve the verified classes.")

    total, retained, rejected = (report[key] for key in ("input_rows", "retained_rows", "rejected_rows"))
    grouping = report["grouping"]
    per_class = grouping["groups_per_class"]
    retained_counts = profile["retained_class_counts"]
    source_counts = receipt["original_label_counts"]
    classes = {entry.class_id for entry in labels.classes}
    original_labels = {label for entry in labels.classes for label in entry.source_labels}
    sizes = {int(key): count for key, count in grouping["group_size_distribution"].items()}
    reasons = report["rejection_reasons"].values()
    groups = grouping["groups"]
    if (
        not all(map(_count, (total, retained, rejected, groups, *reasons, *sizes.values())))
        or total != retained + rejected
        or sum(reasons) != rejected
        or receipt["input_rows"] != total
        or any(profile[key] != report[key] for key in ("input_rows", "retained_rows", "rejected_rows"))
        or set(source_counts) != original_labels
        or not all(map(_count, source_counts.values()))
        or not _count(receipt["missing_label_observations"])
        or receipt["unverified_label_observations"] != 0
        or sum(source_counts.values()) + receipt["missing_label_observations"] != total
        or set(retained_counts) != classes
        or not all(_count(count) and count > 0 for count in retained_counts.values())
        or sum(retained_counts.values()) != retained
        or grouping["grouped_rows"] != retained
        or profile["partial_requests"] != grouping["exact_only_rows"]
        or not _count(grouping["exact_only_rows"])
        or grouping["exact_only_rows"] > retained
        or grouping["rule_version"] != GROUPING_RULE_VERSION
        or grouping["conflict_disposition"] != CONFLICT_DISPOSITION
        or any(size < 1 for size in sizes)
        or sum(sizes.values()) != groups
        or sum(size * count for size, count in sizes.items()) != retained
        or set(per_class) != classes
        or not all(_count(count) and count <= min(groups, retained_counts[key]) for key, count in per_class.items())
    ):
        raise PreparationError("handoff", "evidence_mismatch", "Handoff counts or grouping evidence do not reconcile.")
    if min(per_class.values()) < MINIMUM_GROUPS_PER_CLASS:
        raise PreparationError(
            "handoff", "insufficient_groups", f"Each class requires at least {MINIMUM_GROUPS_PER_CLASS} groups."
        )
    return VerifiedHandoff(
        cleaned_rows_path=directory / "cleaned_rows.jsonl",
        grouped_rows_path=directory / "grouped_rows.jsonl",
        label_map=labels,
        source_identity=identity,
        groups_per_class=per_class,
        retained_rows=retained,
        retained_class_counts=retained_counts,
        group_size_distribution=sizes,
        artifact_digests=artifact_digests,
    )


def write_handoff(directory: Path, *, source: SourceSpec) -> None:
    """Gate and hash staged artifacts, then write the completion manifest last."""
    directory = directory.resolve()
    digests = {
        name: _artifact_digest(_confined_file(directory, name))
        for name in REQUIRED_ARTIFACTS
    }
    verified = _validate_evidence(directory, source, digests)
    manifest = {
        "handoff_version": HANDOFF_VERSION,
        "status": "complete",
        "source_identity": verified.source_identity,
        "grouping_rule_version": GROUPING_RULE_VERSION,
        "artifacts": {name: {"path": name, "sha256": digest} for name, digest in digests.items()},
    }
    path = directory / "handoff.json"
    with path.open("x", encoding="utf-8", newline="\n") as destination:
        destination.write(json.dumps(manifest, indent=2) + "\n")


def verify_handoff(directory: Path, *, source: SourceSpec = WAMM_SOURCE) -> VerifiedHandoff:
    """Check completion, source pin, integrity, and class feasibility before returning row paths."""
    try:
        directory = directory.resolve()
        manifest = _read_json(_confined_file(directory, "handoff.json"))
        if (
            type(manifest.get("handoff_version")) is not int
            or manifest["handoff_version"] != HANDOFF_VERSION
            or manifest.get("status") != "complete"
            or manifest.get("grouping_rule_version") != GROUPING_RULE_VERSION
        ):
            raise PreparationError("handoff", "unsupported_or_incomplete", "Expected a supported complete M1 handoff.")

        artifacts = manifest["artifacts"]
        if not isinstance(artifacts, dict) or set(artifacts) != set(REQUIRED_ARTIFACTS):
            raise PreparationError("handoff", "artifact_set_mismatch", "The manifest must list all required M1 files.")
        digests = {}
        for name in REQUIRED_ARTIFACTS:
            entry = artifacts[name]
            if entry["path"] != name:
                raise PreparationError("handoff", "missing_or_unsafe_artifact", "A manifest path is outside its expected location.")
            digest = _artifact_digest(_confined_file(directory, name))
            if digest != entry["sha256"]:
                raise PreparationError("handoff", "digest_mismatch", f"Digest mismatch for {name}.")
            digests[name] = digest

        verified = _validate_evidence(directory, source, digests)
        if manifest["source_identity"] != verified.source_identity:
            raise PreparationError("handoff", "source_identity_mismatch", "Manifest and receipt source identities differ.")
        return verified
    except PreparationError:
        raise
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError):
        raise PreparationError("handoff", "invalid_manifest_or_evidence", "Cannot read the M1 handoff evidence.") from None
