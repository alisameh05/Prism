"""Select whole training groups and publish the fitted M2 shared artifacts."""

from collections import Counter
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import tempfile
from typing import Any, Sequence

import numpy as np

from core.bundle_loader import load_shared_artifacts, read_verified_component
from core.contracts import (
    PARITY_ATOL,
    PARITY_RTOL,
    SUPPORTED_FEATURE_SCHEMA_VERSION,
    SUPPORTED_LABEL_SCHEMA_VERSION,
    ArtifactValidationError,
    ComponentRef,
    LabelMap,
    require_sha256_hex,
)
from core.features import Preprocessor

from .data_prep.handoff import VerifiedHandoff
from .data_prep.prepare import _publish
from .data_prep.wamm import PreparationError, SourceSpec, WAMM_SOURCE
from .frozen_split import VerifiedSplit, _identity, _json_bytes, verify_split
from .split_allocation import Group

DEFAULT_TARGET_ROWS = 25_000
_RULE_VERSION = "train_group_pilot_v1"
CANDIDATE_MANIFEST = "pilot_manifest.json"
_MEMBERSHIP = "candidate_groups.csv"
_SHARED_FILES = {"preprocessor": "preprocessor.json", "labels": "labels.json"}


@dataclass(frozen=True)
class VerifiedPilot:
    """Evidence and frozen state for subsequent batch and runtime transforms."""

    manifest: dict[str, Any]
    preprocessor: Preprocessor
    label_map: LabelMap


@dataclass(frozen=True)
class CandidateRows:
    """Verified candidate rows in the original M1 source order."""

    row_ids: tuple[str, ...]
    request_texts: tuple[str, ...]
    label_indices: tuple[int, ...]


@dataclass(frozen=True)
class ResolvedCandidate:
    """Verified membership and artifacts, ready to load training rows."""

    pilot: VerifiedPilot
    handoff: VerifiedHandoff
    group_rows: dict[str, int]

    def read_rows(self) -> CandidateRows:
        class_rows = self.pilot.manifest["class_rows"]
        try:
            rows = _training_rows(self.handoff, self.group_rows, class_rows)
        except OSError:
            raise PreparationError("pilot", "invalid_grouped_row", "Cannot read the verified M1 rows.") from None
        fitted = Preprocessor.fit(rows.request_texts)
        if not (
            np.allclose(fitted.mean, self.pilot.preprocessor.mean, rtol=PARITY_RTOL, atol=PARITY_ATOL)
            and np.allclose(fitted.std, self.pilot.preprocessor.std, rtol=PARITY_RTOL, atol=PARITY_ATOL)
        ):
            raise PreparationError("pilot", "fitted_state_mismatch", "Preprocessor statistics differ from the verified candidate.")
        return rows


@dataclass(frozen=True)
class _Candidate:
    target: int
    groups: tuple[Group, ...]
    rows: int
    class_rows: dict[str, int]
    deviation_reason: str | None

    def membership(self) -> bytes:
        lines = "".join(f"{group.group_id},{group.rows}\n" for group in self.groups)
        return ("group_id,rows\n" + lines).encode("ascii")

    def candidate_id(self, train_split_id: str) -> str:
        return _candidate_id(train_split_id, hashlib.sha256(self.membership()).hexdigest())


def _candidate_id(train_split_id: str, membership_sha256: str) -> str:
    return _identity([train_split_id, membership_sha256])


def _fill_groups(
    groups: Sequence[Group], coverage: dict[str, Group], target: int
) -> tuple[dict[str, Group], int]:
    selected = coverage.copy()
    rows = sum(group.rows for group in coverage.values())
    closest_over: Group | None = None
    for group in groups:
        if rows >= target:
            break
        if group.group_id in selected:
            continue
        if rows + group.rows <= target:
            selected[group.group_id] = group
            rows += group.rows
        elif closest_over is None or group.rows < closest_over.rows:
            closest_over = group
    # All skipped groups still overshoot. Add the smallest only if it improves the gap.
    if closest_over is not None and closest_over.rows < 2 * (target - rows):
        selected[closest_over.group_id] = closest_over
        rows += closest_over.rows
    return selected, rows


def _coverage_by_cost(groups: Sequence[Group], class_count: int) -> dict[str, Group]:
    """Prefer groups with fewer rows per newly covered class when sizes are uneven."""
    remaining = set(range(class_count))
    coverage: dict[str, Group] = {}
    while remaining:
        best = min(
            (group for group in groups if not remaining.isdisjoint(group.class_rows)),
            key=lambda group: (group.rows / len(remaining.intersection(group.class_rows)), group.group_id),
        )
        coverage[best.group_id] = best
        remaining.difference_update(best.class_rows)
    return coverage


def _select_candidate(split: VerifiedSplit, target: object) -> _Candidate:
    if type(target) is not int or target < 1:
        raise PreparationError("pilot", "invalid_target", "Supply a positive target row count.")
    classes = split.handoff.label_map.classes
    train = split.train_groups
    stable_order = sorted(train, key=lambda group: group.group_id)
    capacity = sum(group.rows for group in train)
    coverage: dict[str, Group] = {}
    remaining = set(range(len(classes)))
    for group in sorted(train, key=lambda group: (group.rows, group.group_id)):
        if not remaining.isdisjoint(group.class_rows):
            coverage[group.group_id] = group
            remaining.difference_update(group.class_rows)
            if not remaining:
                break
    selected, rows = _fill_groups(stable_order, coverage, target)
    coverage_rows = sum(group.rows for group in coverage.values())

    if rows != target and target <= capacity:
        # Try larger groups first and a mixed-class coverage pass to reduce avoidable gaps.
        largest_first = sorted(train, key=lambda group: (-group.rows, group.group_id))
        coverage_by_cost = _coverage_by_cost(train, len(classes))
        for order, reserve in ((largest_first, coverage), (stable_order, coverage_by_cost),
                               (largest_first, coverage_by_cost)):
            trial, trial_rows = _fill_groups(order, reserve, target)
            if abs(trial_rows - target) < abs(rows - target):
                selected, rows = trial, trial_rows
                coverage_rows = sum(group.rows for group in reserve.values())
            if rows == target:
                break

    counts: Counter[int] = Counter()
    for group in selected.values():
        counts.update(group.class_rows)
    if sum(counts.values()) != rows or any(counts[entry.index] == 0 for entry in classes):
        raise PreparationError("pilot", "invalid_candidate", "Candidate counts or class coverage did not reconcile.")
    reason = None
    if rows != target:
        if target < coverage_rows:
            reason = "class_coverage"
        elif target > capacity:
            reason = "training_capacity"
        else:
            reason = "group_granularity"
    return _Candidate(
        target, tuple(selected[key] for key in sorted(selected)), rows,
        {entry.class_id: counts[entry.index] for entry in classes}, reason,
    )


def _training_rows(
    handoff: VerifiedHandoff, expected_groups: dict[str, int], expected_classes: dict[str, int]
) -> CandidateRows:
    """Collect only candidate rows and prove every selected group was read in full."""
    path = handoff.grouped_rows_path
    indices = {entry.class_id: entry.index for entry in handoff.label_map.classes}
    actual: Counter[str] = Counter()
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
                    ids.append(row["row_id"])
                    texts.append(row["request_text"])
                    labels.append(indices[row["class_id"]])
                    actual[group_id] += 1
                    class_rows[row["class_id"]] += 1
    except (KeyError, TypeError, ValueError, RecursionError):
        raise PreparationError("pilot", "invalid_grouped_row", "Cannot read the verified M1 rows.") from None
    if digest.hexdigest() != handoff.artifact_digests[path.name]:
        raise PreparationError("pilot", "m1_rows_changed", "M1 grouped rows changed after split verification.")
    if actual != expected_groups or class_rows != expected_classes:
        raise PreparationError("pilot", "invalid_candidate", "Selected rows do not match the verified whole groups.")
    return CandidateRows(tuple(ids), tuple(texts), tuple(labels))


def _ref(path: str, payload: bytes) -> ComponentRef:
    return ComponentRef(path, hashlib.sha256(payload).hexdigest())


def _load_export(
    root: Path, split: VerifiedSplit, candidate: _Candidate, recorded: dict[str, Any]
) -> VerifiedPilot:
    membership = candidate.membership()
    membership_ref = _ref(_MEMBERSHIP, membership)
    if read_verified_component(root, membership_ref, missing_code="COMPONENT_MISSING") != membership:
        raise PreparationError("pilot", "invalid_candidate", "Published membership differs from verified training groups.")
    try:
        refs = {
            key: ComponentRef(path, require_sha256_hex(
                recorded["shared"][key]["sha256"], "SHARED_ARTIFACT_INVALID", "Expected a shared artifact SHA-256 digest."
            ))
            for key, path in _SHARED_FILES.items()
        }
    except (KeyError, TypeError):
        raise PreparationError("pilot", "invalid_manifest", "Missing shared artifact references.") from None
    preprocessor, label_map = load_shared_artifacts(
        root, refs["preprocessor"], refs["labels"],
        feature_schema_version=SUPPORTED_FEATURE_SCHEMA_VERSION,
        label_schema_version=SUPPORTED_LABEL_SCHEMA_VERSION,
    )
    if label_map != split.handoff.label_map:
        raise PreparationError("pilot", "label_map_mismatch", "Published labels differ from the verified M1 label map.")
    expected = _manifest(split, candidate, membership_ref, refs, preprocessor, label_map)
    if _json_bytes(recorded) != _json_bytes(expected):
        raise PreparationError("pilot", "manifest_mismatch", "Published evidence differs from the verified candidate and artifacts.")
    return VerifiedPilot(expected, preprocessor, label_map)


def _manifest(
    split: VerifiedSplit, candidate: _Candidate, membership: ComponentRef,
    refs: dict[str, ComponentRef], preprocessor: Preprocessor, label_map: LabelMap,
) -> dict[str, Any]:
    split_ids = split.split_ids
    candidate_id = _candidate_id(split_ids["train"], membership.sha256)
    shared = {key: asdict(ref) for key, ref in refs.items()}
    return {
        "pilot_manifest_version": 1,
        "status": "complete",
        "budget_status": "pending_qualification",
        "candidate_rule_version": _RULE_VERSION,
        "candidate_id": candidate_id,
        "fitted_subset_id": candidate_id,
        "artifact_id": _identity([candidate_id, shared]),
        "split_run_id": split.manifest["run_id"],
        "split_ids": split_ids,
        "target_rows": candidate.target,
        "rows": candidate.rows,
        "groups": len(candidate.groups),
        "class_rows": candidate.class_rows,
        "row_deviation": candidate.rows - candidate.target,
        "deviation_reason": candidate.deviation_reason,
        "membership": asdict(membership),
        "shared": shared,
        "feature_schema_version": preprocessor.feature_schema_version,
        "feature_dimension": len(preprocessor.feature_names),
        "label_schema_version": label_map.label_schema_version,
        "class_count": len(label_map.classes),
        "class_order": [entry.class_id for entry in label_map.classes],
    }


def publish_pilot(
    split_dir: Path, handoff_dir: Path, output_dir: Path, *,
    target_rows: int = DEFAULT_TARGET_ROWS, source: SourceSpec = WAMM_SOURCE,
) -> VerifiedPilot:
    """Fit on the chosen whole train groups and atomically publish a fresh export."""
    if output_dir.exists() or output_dir.is_symlink():
        raise PreparationError("pilot", "output_dir_exists", "Supply a fresh output directory.")
    split = verify_split(split_dir, handoff_dir, source=source)
    return _publish_candidate(split, _select_candidate(split, target_rows), output_dir).pilot


def _publish_candidate(split: VerifiedSplit, candidate: _Candidate, output_dir: Path) -> ResolvedCandidate:
    """Publish a canonical selection computed by _select_candidate for this split."""
    output_dir = output_dir.absolute()
    if output_dir.exists() or output_dir.is_symlink():
        raise PreparationError("pilot", "output_dir_exists", "Supply a fresh output directory.")
    try:
        expected_groups = {group.group_id: group.rows for group in candidate.groups}
        preprocessor = Preprocessor.fit(_training_rows(split.handoff, expected_groups, candidate.class_rows).request_texts)
        label_map = split.handoff.label_map
        output_dir.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".staging-pilot-", dir=output_dir.parent) as scratch:
            staged = Path(scratch) / "publish"
            staged.mkdir()
            membership = candidate.membership()
            (staged / _MEMBERSHIP).write_bytes(membership)
            payloads = {"preprocessor": preprocessor.to_dict(), "labels": label_map.to_dict()}
            refs = {}
            for key, name in _SHARED_FILES.items():
                payload = _json_bytes(payloads[key]) + b"\n"
                (staged / name).write_bytes(payload)
                refs[key] = _ref(name, payload)
            manifest = _manifest(split, candidate, _ref(_MEMBERSHIP, membership), refs, preprocessor, label_map)
            (staged / CANDIDATE_MANIFEST).write_bytes(_json_bytes(manifest) + b"\n")
            verified = _load_export(staged.resolve(strict=True), split, candidate, manifest)
            _publish(staged, output_dir, stage="pilot")
        return ResolvedCandidate(verified, split.handoff, expected_groups)
    except ArtifactValidationError as exc:
        raise PreparationError("pilot", exc.code, exc.safe_message) from None
    except (OSError, KeyboardInterrupt) as exc:
        reason = "interrupted" if isinstance(exc, KeyboardInterrupt) else "filesystem_error"
        raise PreparationError("pilot", reason, "Could not complete the local pilot publication.") from None


def verify_pilot(split_dir: Path, handoff_dir: Path, pilot_dir: Path, *, source: SourceSpec = WAMM_SOURCE) -> VerifiedPilot:
    """Reconcile candidate evidence against the verified split and load its frozen artifacts."""
    candidate = resolve_candidate(split_dir, handoff_dir, pilot_dir, source=source)
    candidate.read_rows()
    return candidate.pilot


def resolve_candidate(
    split_dir: Path, handoff_dir: Path, candidate_dir: Path, *, source: SourceSpec = WAMM_SOURCE
) -> ResolvedCandidate:
    """Verify the frozen split and export before resolving rows inside a training job."""
    return resolve_split_candidate(verify_split(split_dir, handoff_dir, source=source), candidate_dir)


def resolve_split_candidate(split: VerifiedSplit, candidate_dir: Path) -> ResolvedCandidate:
    """Reconcile the candidate with an already verified split."""
    try:
        root = candidate_dir.resolve(strict=True)
        manifest_path = root / CANDIDATE_MANIFEST
        if manifest_path.is_symlink():
            raise ValueError
        recorded = json.loads(manifest_path.read_bytes())
        if not isinstance(recorded, dict):
            raise ValueError
        candidate = _select_candidate(split, recorded.get("target_rows"))
        verified = _load_export(root, split, candidate, recorded)
        return ResolvedCandidate(verified, split.handoff, {group.group_id: group.rows for group in candidate.groups})
    except ArtifactValidationError as exc:
        raise PreparationError("pilot", exc.code, exc.safe_message) from None
    except OverflowError:
        raise PreparationError("pilot", "SHARED_ARTIFACT_INVALID", "Preprocessor parameters must be finite.") from None
    except (OSError, ValueError, RecursionError):
        raise PreparationError("pilot", "invalid_manifest", "Cannot read the training pilot evidence.") from None
