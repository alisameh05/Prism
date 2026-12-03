"""Export verified train and validation arrays for sealed-test experiments."""

from dataclasses import dataclass
import hashlib
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np
from numpy.typing import NDArray

from .data_prep.prepare import _publish
from .data_prep.wamm import PreparationError, SourceSpec, WAMM_SOURCE
from .measure_baselines import save_evidence
from .training_budget import verify_selected_subset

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
        except (OSError, KeyError, TypeError, ValueError, OverflowError):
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
