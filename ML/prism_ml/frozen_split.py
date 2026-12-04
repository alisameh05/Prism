"""Publish and verify frozen group membership against a complete M1 handoff."""

from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
from itertools import combinations, zip_longest
import json
from pathlib import Path
import re
import tempfile
from typing import Any

from .data_prep.grouping import GROUPING_RULE_VERSION, exact_signature, group_id_from_anchor
from .data_prep.handoff import HANDOFF_VERSION, GroupedRows, VerifiedHandoff, read_grouped_cohort, verify_handoff
from .data_prep.prepare import _publish
from .data_prep.wamm import PreparationError, SourceSpec, WAMM_SOURCE
from .split_allocation import DEFAULT_SEED, PARTITIONS, RULE_VERSION, TARGET_PERCENT, Group, allocate

_MANIFEST_VERSION = 1
_MANIFEST = "split_manifest.json"
_MEMBERSHIP = "group_membership.csv"
_HEADER = b"group_id,partition\n"
_ID = re.compile(r"[0-9a-f]{64}")
_PROVENANCE_FIELDS = (
    "source_identity", "m1_handoff_version", "m1_artifact_sha256", "grouping_rule_version",
    "split_rule_version", "seed", "classes", "target_percent",
)


@dataclass(frozen=True)
class VerifiedSplit:
    """Verified evidence and the group lookup for the original M1 rows."""

    handoff: VerifiedHandoff
    manifest: dict[str, Any]
    partition_by_group: dict[str, str]
    train_groups: tuple[Group, ...]
    validation_groups: tuple[Group, ...]
    test_groups: tuple[Group, ...]

    @property
    def split_ids(self) -> dict[str, str]:
        return {name: self.manifest["partitions"][name]["split_id"] for name in PARTITIONS}

    def read_validation_rows(self) -> GroupedRows:
        """Read all frozen validation rows and verify group and class support."""
        try:
            return read_grouped_cohort(
                self.handoff, {group.group_id: group.rows for group in self.validation_groups},
                self.manifest["partitions"]["validation"]["class_rows"],
                stage="validation", mismatch_reason="invalid_cohort",
            )
        except OSError:
            raise PreparationError("validation", "invalid_grouped_row", "Cannot read the verified M1 rows.") from None

    def read_test_rows(self) -> GroupedRows:
        """Read the exact held-out members and labels bound to the verified M1 bytes."""
        return read_grouped_cohort(
            self.handoff, {group.group_id: group.rows for group in self.test_groups},
            self.manifest["partitions"]["test"]["class_rows"],
            stage="held_out", mismatch_reason="test_membership_mismatch",
        )


def _seed(value: object) -> int:
    if type(value) is not int or not 0 <= value < 2**64:
        raise PreparationError("split", "invalid_seed", "Supply an unsigned 64-bit integer seed.")
    return value


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


def _identity(value: object) -> str:
    return hashlib.sha256(_json_bytes(value)).hexdigest()


def _split_run_identity(provenance: dict[str, Any], membership_sha256: str) -> str:
    return _identity({
        "provenance": {key: provenance[key] for key in _PROVENANCE_FIELDS},
        "membership_sha256": membership_sha256,
    })


def _partition_identities(run_id: str) -> dict[str, str]:
    return {name: _identity([run_id, name]) for name in PARTITIONS}


def _grouped_rows(handoff: VerifiedHandoff) -> list[Group]:
    classes = {entry.class_id: index for index, entry in enumerate(handoff.label_map.classes)}
    source_labels = {
        label: entry.class_id for entry in handoff.label_map.classes for label in entry.source_labels
    }
    rows_by_group: dict[str, dict[int, int]] = defaultdict(dict)
    group_anchors: dict[str, bytes] = {}
    row_ids: set[bytes] = set()
    class_rows: Counter[str] = Counter()
    grouped_digest = hashlib.sha256()
    cleaned_digest = hashlib.sha256()
    cleaned_path = handoff.cleaned_rows_path
    changed_rows = 0

    with handoff.grouped_rows_path.open("rb") as grouped, cleaned_path.open("rb") as cleaned:
        for line_number, (line, clean_line) in enumerate(zip_longest(grouped, cleaned), start=1):
            if line is None or clean_line is None:
                raise PreparationError("split", "row_reconciliation_failed", "Grouped and cleaned row totals differ.")
            grouped_digest.update(line)
            cleaned_digest.update(clean_line)
            try:
                row = json.loads(line)
                row_id, group_id, class_id = row["row_id"], row["group_id"], row["class_id"]
                index = classes[class_id]
                if not _ID.fullmatch(row_id) or not _ID.fullmatch(group_id) or source_labels[row["source_label"]] != class_id:
                    raise ValueError
                if not isinstance(row["request_text"], str):
                    raise ValueError
                exact = exact_signature(row["request_text"])
                del row["group_id"]
                if row != json.loads(clean_line):
                    changed_rows += 1
            except (KeyError, TypeError, ValueError, RecursionError):
                raise PreparationError("split", "invalid_grouped_row", f"Invalid grouped row at record {line_number}.") from None

            stable_id = bytes.fromhex(row_id)
            if stable_id in row_ids:
                raise PreparationError("split", "duplicate_row_id", f"Duplicate source row at record {line_number}.")
            row_ids.add(stable_id)
            group = rows_by_group[group_id]
            group[index] = group.get(index, 0) + 1
            group_anchors[group_id] = min(group_anchors.get(group_id, exact), exact)
            class_rows[class_id] += 1

    if (
        grouped_digest.hexdigest() != handoff.artifact_digests[handoff.grouped_rows_path.name]
        or cleaned_digest.hexdigest() != handoff.artifact_digests[cleaned_path.name]
    ):
        raise PreparationError("split", "m1_rows_changed", "M1 row artifacts changed after verification.")
    groups = [Group(group_id, sum(counts.values()), counts) for group_id, counts in rows_by_group.items()]
    class_groups = Counter(index for group in groups for index in group.class_rows)
    invalid_group_ids = sum(group_id_from_anchor(anchor) != group_id for group_id, anchor in group_anchors.items())
    if (
        len(row_ids) != handoff.retained_rows
        or dict(class_rows) != handoff.retained_class_counts
        or {class_id: class_groups[i] for class_id, i in classes.items()} != handoff.groups_per_class
        or Counter(group.rows for group in groups) != handoff.group_size_distribution
        or changed_rows
        or invalid_group_ids
    ):
        raise PreparationError(
            "split", "row_reconciliation_failed",
            f"Grouped rows do not reconcile with M1. Rows={len(row_ids)}, groups={len(groups)}, "
            f"changed rows={changed_rows}, invalid group IDs={invalid_group_ids}, class rows={dict(class_rows)}.",
        )
    return groups


def _allocate(handoff: VerifiedHandoff, groups: list[Group], seed: int) -> dict[str, str]:
    totals = tuple(handoff.retained_class_counts[entry.class_id] for entry in handoff.label_map.classes)
    diagnostics = f"Rows={handoff.retained_rows}, groups={len(groups)}, groups per class={handoff.groups_per_class}."
    return allocate(groups, totals, seed, diagnostics)


def _read_membership(path: Path) -> tuple[dict[str, str], str]:
    assignments: dict[str, str] = {}
    digest = hashlib.sha256()
    previous = ""
    try:
        with path.open("rb") as membership:
            if membership.readline() != _HEADER:
                raise ValueError
            digest.update(_HEADER)
            for line in membership:
                group_id, partition = line.decode("ascii").rstrip("\n").split(",")
                if (
                    not line.endswith(b"\n") or not _ID.fullmatch(group_id)
                    or group_id <= previous or partition not in PARTITIONS
                ):
                    raise ValueError
                assignments[group_id] = partition
                previous = group_id
                digest.update(line)
    except (OSError, ValueError):
        raise PreparationError("split", "invalid_membership", "Cannot read canonical group membership.") from None
    return assignments, digest.hexdigest()


def _manifest(
    handoff: VerifiedHandoff, groups: list[Group], assignments: dict[str, str], digest: str, seed: int
) -> dict[str, Any]:
    partition_groups: dict[str, set[str]] = {name: set() for name in PARTITIONS}
    partition_counts: dict[str, Counter[int]] = {name: Counter() for name in PARTITIONS}
    for group in groups:
        partition = assignments.get(group.group_id)
        if partition not in partition_groups or partition is None:
            raise PreparationError("split", "unassigned_group", "A retained group has no valid partition.")
        partition_groups[partition].add(group.group_id)
        partition_counts[partition].update(group.class_rows)

    classes = [entry.class_id for entry in handoff.label_map.classes]
    partitions: dict[str, Any] = {}
    provenance = {
        "source_identity": handoff.source_identity,
        "m1_handoff_version": HANDOFF_VERSION,
        "m1_artifact_sha256": handoff.artifact_digests,
        "grouping_rule_version": GROUPING_RULE_VERSION,
        "split_rule_version": RULE_VERSION,
        "seed": seed,
        "classes": classes,
        "target_percent": dict(zip(PARTITIONS, TARGET_PERCENT)),
    }
    run_id = _split_run_identity(provenance, digest)
    split_ids = _partition_identities(run_id)
    for name, percent in zip(PARTITIONS, TARGET_PERCENT):
        counts = partition_counts[name]
        rows = sum(counts.values())
        partitions[name] = {
            "split_id": split_ids[name],
            "target_proportion": percent / 100,
            "actual_proportion": rows / handoff.retained_rows,
            "rows": rows,
            "groups": len(partition_groups[name]),
            "class_rows": {class_id: counts[i] for i, class_id in enumerate(classes)},
        }
    if (
        set.union(*partition_groups.values()) != assignments.keys()
        or len(assignments) != len(groups)
        or any(left & right for left, right in combinations(partition_groups.values(), 2))
        or sum(entry["rows"] for entry in partitions.values()) != handoff.retained_rows
        or any(
            sum(entry["class_rows"][class_id] for entry in partitions.values()) != expected
            for class_id, expected in handoff.retained_class_counts.items()
        )
        or any(counts[i] == 0 for counts in partition_counts.values() for i in range(len(classes)))
    ):
        rows_by_partition = {name: entry["class_rows"] for name, entry in partitions.items()}
        raise PreparationError(
            "split", "split_reconciliation_failed",
            f"Membership failed exhaustive, disjoint, class-complete verification. Class rows={rows_by_partition}.",
        )

    return {
        "split_manifest_version": _MANIFEST_VERSION,
        "status": "complete",
        "run_id": run_id,
        **provenance,
        "membership": {"path": _MEMBERSHIP, "sha256": digest},
        "retained_rows": handoff.retained_rows,
        "groups": len(groups),
        "class_rows": handoff.retained_class_counts,
        "partitions": partitions,
    }


def verify_split_membership(split_dir: Path, expected_run_id: str) -> tuple[dict[str, Any], dict[str, str]]:
    """Verify the original split metadata and unique group assignments without reading requests."""
    try:
        manifest_path, membership_path = split_dir / _MANIFEST, split_dir / _MEMBERSHIP
        if manifest_path.is_symlink() or membership_path.is_symlink():
            raise ValueError
        manifest = json.loads(manifest_path.read_bytes())
        assignments, digest = _read_membership(membership_path)
        groups = Counter(assignments.values())
        if (
            manifest["status"] != "complete" or manifest["split_manifest_version"] != _MANIFEST_VERSION
            or manifest["membership"] != {"path": _MEMBERSHIP, "sha256": digest}
            or manifest["run_id"] != expected_run_id
            or _split_run_identity(manifest, digest) != expected_run_id
            or manifest["groups"] != len(assignments)
            or set(manifest["partitions"]) != set(PARTITIONS)
        ):
            raise ValueError
        for name, split_id in _partition_identities(expected_run_id).items():
            partition = manifest["partitions"][name]
            if partition["split_id"] != split_id or partition["groups"] != groups[name] or groups[name] == 0:
                raise ValueError
    except (OSError, KeyError, TypeError, ValueError):
        raise PreparationError("split", "split_manifest_mismatch", "Frozen split evidence does not match the snapshot.") from None
    return manifest, assignments


def verify_split(
    split_dir: Path, handoff_dir: Path, *, source: SourceSpec = WAMM_SOURCE
) -> VerifiedSplit:
    """Load and reconcile published membership, counts and IDs with the verified M1 input."""
    handoff = verify_handoff(handoff_dir, source=source)
    try:
        manifest_path = split_dir / _MANIFEST
        membership_path = split_dir / _MEMBERSHIP
        if manifest_path.is_symlink() or membership_path.is_symlink():
            raise ValueError
        recorded = json.loads(manifest_path.read_bytes())
        if (
            not isinstance(recorded, dict) or type(recorded.get("split_manifest_version")) is not int
            or recorded["split_manifest_version"] != _MANIFEST_VERSION
            or recorded.get("split_rule_version") != RULE_VERSION or recorded.get("status") != "complete"
        ):
            raise PreparationError("split", "unsupported_or_incomplete", "Expected a supported complete split manifest.")
        if (
            recorded.get("source_identity") != handoff.source_identity
            or recorded.get("m1_artifact_sha256") != handoff.artifact_digests
            or recorded.get("grouping_rule_version") != GROUPING_RULE_VERSION
        ):
            raise PreparationError("split", "split_input_mismatch", "Frozen split provenance differs from the verified M1 handoff.")
        seed = _seed(recorded.get("seed"))
        assignments, digest = _read_membership(membership_path)
        groups = _grouped_rows(handoff)
        expected = _manifest(handoff, groups, assignments, digest, seed)
        if _json_bytes(expected) != _json_bytes(recorded):
            raise PreparationError("split", "split_manifest_mismatch", "Split provenance, membership digest or recorded counts differ.")
        if assignments != _allocate(handoff, groups, seed):
            raise PreparationError("split", "split_allocation_mismatch", "Membership differs from the recorded allocation rule and seed.")
    except (OSError, ValueError, RecursionError):
        raise PreparationError("split", "invalid_split_manifest", "Cannot read the frozen split evidence.") from None
    return VerifiedSplit(
        handoff, expected, assignments,
        tuple(group for group in groups if assignments[group.group_id] == "train"),
        tuple(group for group in groups if assignments[group.group_id] == "validation"),
        tuple(group for group in groups if assignments[group.group_id] == "test"),
    )


def freeze_split(
    handoff_dir: Path, output_dir: Path, *, seed: int = DEFAULT_SEED, source: SourceSpec = WAMM_SOURCE
) -> dict[str, Any]:
    """Stage and publish a verified split in a fresh output directory."""
    output_dir = output_dir.absolute()
    if output_dir.exists() or output_dir.is_symlink():
        raise PreparationError("split", "output_dir_exists", "Supply a fresh output directory.")
    try:
        seed = _seed(seed)
        handoff = verify_handoff(handoff_dir, source=source)
        groups = _grouped_rows(handoff)
        assignments = _allocate(handoff, groups, seed)
        output_dir.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".staging-split-", dir=output_dir.parent) as scratch:
            staged = Path(scratch) / "publish"
            staged.mkdir()
            with (staged / _MEMBERSHIP).open("wb") as membership:
                membership.write(_HEADER)
                for group_id, partition in sorted(assignments.items()):
                    membership.write(f"{group_id},{partition}\n".encode("ascii"))
            del assignments
            canonical, digest = _read_membership(staged / _MEMBERSHIP)
            manifest = _manifest(handoff, groups, canonical, digest, seed)
            (staged / _MANIFEST).write_bytes(_json_bytes(manifest) + b"\n")
            _publish(staged, output_dir, stage="split")
        return manifest
    except (OSError, KeyboardInterrupt) as exc:
        reason = "interrupted" if isinstance(exc, KeyboardInterrupt) else "filesystem_error"
        raise PreparationError("split", reason, "Could not complete the local split publication.") from None
