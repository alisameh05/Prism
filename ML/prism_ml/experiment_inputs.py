"""Export verified train and validation arrays for sealed-test experiments."""

from dataclasses import dataclass
import hashlib
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import BadZipFile

import numpy as np
from numpy.typing import NDArray

from core.bundle_loader import load_shared_artifacts, read_verified_component, resolve_contained_file
from core.contracts import ArtifactValidationError, ComponentRef

from .data_prep.prepare import _publish
from .data_prep.wamm import PreparationError, SourceSpec, WAMM_SOURCE
from .frozen_split import verify_split_membership
from .measure_baselines import save_evidence
from .training_budget import verify_selected_subset
from .training_pilot import candidate_artifact_identity, candidate_identity

COHORTS = ("train", "validation")
INPUTS_MANIFEST = "inputs.json"


@dataclass(frozen=True)
class ExperimentInputs:
    directory: Path
    identity: str
    manifest: dict[str, Any]

    def load_cohort(self, name: str) -> tuple[NDArray[np.float64], NDArray[np.int64]]:
        """Verify the same bytes used to load a cohort, with no archive object decoding."""
        try:
            path = self.directory / f"{name}.npz"
            if path.is_symlink():
                raise ValueError
            expected = self.manifest["cohorts"][name]
            payload = path.read_bytes()
            if hashlib.sha256(payload).hexdigest() != expected["arrays_sha256"]:
                raise ValueError
            with np.load(BytesIO(payload), allow_pickle=False) as arrays:
                features, labels = arrays["features"], arrays["labels"]
            order = self.manifest["class_order"]
            rows = expected["rows"]
            if (
                features.dtype != np.float64
                or features.shape != (rows, len(self.manifest["feature_order"]))
                or not np.isfinite(features).all()
                or labels.dtype != np.int64
                or labels.shape != (rows,)
                or (labels < 0).any()
                or (labels >= len(order)).any()
            ):
                raise ValueError
            support = np.bincount(labels, minlength=len(order))
            if (support == 0).any() or dict(zip(order, map(int, support), strict=True)) != expected["class_rows"]:
                raise ValueError
            return features, labels
        except (OSError, KeyError, TypeError, ValueError, OverflowError, BadZipFile, EOFError):
            raise PreparationError("experiment_inputs", "cohort_mismatch", f"Cannot verify the {name} arrays.") from None


def open_experiment_inputs(directory: Path, identity: str) -> ExperimentInputs:
    """Check the manifest against the identity recorded when the source inputs were verified."""
    try:
        path = directory / INPUTS_MANIFEST
        if path.is_symlink():
            raise ValueError
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != identity:
            raise ValueError
        manifest = json.loads(payload)
        if manifest["inputs_version"] != 1 or set(manifest["cohorts"]) != set(COHORTS):
            raise ValueError
        order, features = manifest["class_order"], manifest["feature_order"]
        if len(order) < 2 or len(set(order)) != len(order) or not features or len(set(features)) != len(features):
            raise ValueError
    except (OSError, KeyError, TypeError, ValueError):
        raise PreparationError("experiment_inputs", "identity_mismatch", "Cannot verify the experiment inputs identity.") from None
    return ExperimentInputs(directory, identity, manifest)


def _verify_training_membership(payload: bytes, assignments: dict[str, str], train: dict[str, Any]) -> None:
    header, *groups = payload.decode("ascii").splitlines()
    if header != "group_id,rows" or len(groups) != train["groups"]:
        raise ValueError
    total_rows = 0
    previous_group = ""
    for entry in groups:
        group, count = entry.split(",")
        rows = int(count)
        if group <= previous_group or assignments.get(group) != "train" or rows <= 0:
            raise ValueError
        total_rows += rows
        previous_group = group
    if total_rows != train["rows"]:
        raise ValueError


def verify_selection_inputs(inputs: ExperimentInputs, split_dir: Path, selected_dir: Path) -> dict[str, Any]:
    """Reconcile the pinned M2 snapshot with metadata and artifacts only."""
    manifest = inputs.manifest
    try:
        split, assignments = verify_split_membership(split_dir, manifest["split_run_id"])
        selected_dir = selected_dir.resolve(strict=True)
        handoff_path = resolve_contained_file(selected_dir, "selected_subset.json", missing_code="COMPONENT_MISSING")
        handoff = json.loads(handoff_path.read_bytes())
        selected = handoff["candidate"]
        shared = manifest["shared"]
        partitions = split["partitions"]
        split_ids = {name: partition["split_id"] for name, partition in partitions.items()}
        train, validation = (manifest["cohorts"][name] for name in COHORTS)
        membership = ComponentRef(**train["membership"])
        if (
            manifest["source_identity"] != split["source_identity"]
            or manifest["class_order"] != split["classes"]
            or train["split_id"] != split_ids["train"]
            or any(validation[key] != partitions["validation"][key] for key in ("split_id", "rows", "groups", "class_rows"))
            or train["candidate_id"] != candidate_identity(split_ids["train"], membership.sha256)
            or train["artifact_id"] != candidate_artifact_identity(train["candidate_id"], shared)
            or any(selected[key] != train[key] for key in ("candidate_id", "artifact_id", "membership", "rows", "groups", "class_rows"))
            or selected["split_ids"] != split_ids
            or selected["split_run_id"] != manifest["split_run_id"]
            or selected["shared"] != shared
            or handoff["authoritative_preprocessor"] != shared["preprocessor"]
            or handoff["selected_subset_version"] != 1
            or any(handoff[key] != manifest["selection"][key] for key in ("measurement_mode", "budget_log_canonical_sha256"))
        ):
            raise ValueError
        _verify_training_membership(
            read_verified_component(selected_dir, membership, missing_code="COMPONENT_MISSING"), assignments, train,
        )
        preprocessor, labels = load_shared_artifacts(
            selected_dir, ComponentRef(**shared["preprocessor"]), ComponentRef(**shared["labels"]),
            feature_schema_version=manifest["feature_schema_version"],
            label_schema_version=manifest["label_schema_version"],
        )
        if (
            list(preprocessor.feature_names) != manifest["feature_order"]
            or [entry.class_id for entry in labels.classes] != manifest["class_order"]
        ):
            raise ValueError
    except (OSError, KeyError, TypeError, ValueError, ArtifactValidationError):
        raise PreparationError(
            "experiment_inputs", "selection_provenance_mismatch",
            "The split, training membership or shared state does not match the verified snapshot.",
        ) from None
    for name in COHORTS:
        inputs.load_cohort(name)
    return {**manifest, "split_ids": split_ids, "split_membership": split["membership"]}


def prepare_experiment_inputs(
    handoff_dir: Path, split_dir: Path, pilot_dir: Path, budget_dir: Path, output_dir: Path, *,
    source: SourceSpec = WAMM_SOURCE, allow_controlled_fixture: bool = False,
) -> str:
    """Verify M2 provenance and publish only the selected training and frozen validation arrays."""
    if output_dir.exists() or output_dir.is_symlink():
        raise PreparationError("experiment_inputs", "output_dir_exists", "Supply a fresh output directory.")
    selected = verify_selected_subset(
        split_dir, handoff_dir, pilot_dir, budget_dir,
        source=source, allow_controlled_fixture=allow_controlled_fixture,
    )
    split, candidate = selected.split, selected.candidate
    pilot = candidate.pilot
    train = pilot.manifest
    validation = split.manifest["partitions"]["validation"]
    manifest = {
        "inputs_version": 1,
        "source_identity": split.handoff.source_identity,
        "split_run_id": split.manifest["run_id"],
        "selection": {
            "measurement_mode": selected.handoff["measurement_mode"],
            "budget_log_canonical_sha256": selected.handoff["budget_log_canonical_sha256"],
        },
        "shared": train["shared"],
        "feature_schema_version": train["feature_schema_version"],
        "label_schema_version": train["label_schema_version"],
        "feature_order": list(pilot.preprocessor.feature_names),
        "class_order": [entry.class_id for entry in pilot.label_map.classes],
        "cohorts": {
            "train": {
                **{key: train[key] for key in ("candidate_id", "artifact_id", "membership", "rows", "groups", "class_rows")},
                "split_id": split.split_ids["train"],
            },
            "validation": {key: validation[key] for key in ("split_id", "rows", "groups", "class_rows")},
        },
    }
    try:
        output_dir.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".experiment-inputs-", dir=output_dir.parent) as scratch:
            staged = Path(scratch) / "publish"
            staged.mkdir()
            for name, read_rows in zip(COHORTS, (candidate.read_rows, split.read_validation_rows), strict=True):
                rows = read_rows()
                features = pilot.preprocessor.transform(rows.request_texts)
                labels = np.asarray(rows.label_indices, dtype=np.int64)
                del rows
                path = staged / f"{name}.npz"
                np.savez(path, features=features, labels=labels)
                del features, labels
                with path.open("rb") as arrays:
                    manifest["cohorts"][name]["arrays_sha256"] = hashlib.file_digest(arrays, "sha256").hexdigest()
            save_evidence(staged / INPUTS_MANIFEST, manifest)
            identity = hashlib.sha256((staged / INPUTS_MANIFEST).read_bytes()).hexdigest()
            inputs = open_experiment_inputs(staged, identity)
            for name in COHORTS:
                inputs.load_cohort(name)
            _publish(staged, output_dir, stage="experiment_inputs")
    except (OSError, ValueError, FloatingPointError, OverflowError):
        raise PreparationError("experiment_inputs", "export_failed", "Could not export the verified experiment inputs.") from None
    return identity
