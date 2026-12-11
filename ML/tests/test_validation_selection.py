"""Exercise the validation-only winner handoff through the offline CLI."""

import hashlib
import json
import subprocess
import unittest

import numpy as np

from core.models import ann, decision_tree, logistic_regression
from prism_ml.validation_selection import SelectionMeasurement
from tests.test_experiments import ExperimentCLIFixture


class FitClock:
    def __init__(self, seconds):
        self.readings = iter((0, seconds))

    def __call__(self):
        return next(self.readings)


def fixture_peak(candidate_id):
    if candidate_id == "logistic_regression/baseline":
        return None
    if candidate_id.startswith("ann/"):
        return 4 * 1024**3 + 1
    return 4 * 1024**3


class ValidationSelectionCLITests(ExperimentCLIFixture, unittest.TestCase):
    def select(self, identity, output, *, expected=0, measurement=None):
        return self.invoke(
            "select-validation-winners", "--inputs-dir", self.bundle, "--inputs-id", identity,
            "--split-dir", self.root / "split", "--selected-dir", self.root / "budget/selected",
            "--output-dir", output, expected=expected, selection_measurement=measurement,
        )

    def test_freezes_exact_tied_fits_and_replays_with_only_training_and_validation(self):
        identity = self.snapshot()
        split = json.loads((self.root / "split/split_manifest.json").read_bytes())
        self.archive.unlink()
        (self.handoff / "grouped_rows.jsonl").unlink()
        (self.handoff / "cleaned_rows.jsonl").unlink()
        self.assertFalse((self.bundle / "test.npz").exists())

        output = self.root / "selection"
        self.select(identity, output)
        selection = json.loads((output / "selection.json").read_bytes())
        freeze = json.loads((output / "freeze.json").read_bytes())
        self.assertEqual(selection["status"], "scored")
        self.assertEqual(freeze["status"], "complete")
        self.assertEqual(freeze["inputs_id"], identity)
        self.assertEqual(freeze["inputs"]["split_ids"], {
            name: partition["split_id"] for name, partition in split["partitions"].items()
        })
        self.assertEqual(freeze["inputs"]["source_identity"], split["source_identity"])
        self.assertEqual(freeze["inputs"]["class_order"], ["normal", "fixture"])
        self.assertEqual(freeze["selection_sha256"], hashlib.sha256((output / "selection.json").read_bytes()).hexdigest())
        self.assertEqual([winner["family"] for winner in freeze["winners"]], [
            "logistic_regression", "decision_tree", "ann",
        ])
        tree = freeze["winners"][1]
        self.assertEqual(tree["candidate_id"], "decision_tree/baseline")
        self.assertEqual(
            tree["tied_candidate_ids"],
            ["decision_tree/baseline", "decision_tree/deeper", "decision_tree/deepest", "decision_tree/balanced"],
        )
        self.assertEqual(tree["validation"]["macro_f1"], 1.0)
        validators = (
            (logistic_regression.validate_logistic_regression_arrays, logistic_regression.predict_proba),
            (decision_tree.validate_decision_tree_arrays, decision_tree.predict_proba),
            (ann.validate_ann_arrays, ann.predict_proba),
        )
        with np.load(self.bundle / "validation.npz", allow_pickle=False) as arrays:
            features, labels = arrays["features"], arrays["labels"]
        for winner, (load, predict) in zip(freeze["winners"], validators, strict=True):
            artifact = winner["artifact"]
            path = output / artifact["path"]
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), artifact["sha256"])
            self.assertEqual(path.stat().st_size, artifact["bytes"])
            self.assertEqual(winner["resources"]["status"], "passed")
            with np.load(path, allow_pickle=False) as arrays:
                params = load(arrays, features.shape[1], 2)
            predicted = predict(features, params).argmax(axis=1)
            observed = [[int(((labels == actual) & (predicted == guess)).sum()) for guess in range(2)] for actual in range(2)]
            self.assertEqual(observed, winner["validation"]["confusion_matrix"])

        plan = selection["candidate_plan"]
        for family in ("logistic_regression", "decision_tree", "ann"):
            baseline, *comparisons = (candidate for candidate in plan if candidate["family"] == family)
            self.assertEqual(baseline["settings"]["imbalance_treatment"], "unweighted")
            self.assertEqual(len(comparisons), {"logistic_regression": 4, "decision_tree": 3, "ann": 2}[family])
            for comparison in comparisons:
                self.assertEqual(
                    sum(value != comparison["settings"][name] for name, value in baseline["settings"].items()), 1,
                )
            self.assertEqual(comparisons[-1]["candidate_id"], f"{family}/balanced")
            self.assertEqual(comparisons[-1]["settings"]["imbalance_treatment"], "balanced")

        replay_output = self.root / "replay"
        command = selection["command"].copy()
        command[command.index("--output-dir") + 1] = str(replay_output)
        replay = subprocess.run(command, cwd=selection["working_directory"], capture_output=True, text=True, check=False)
        self.assertEqual(replay.returncode, 0, replay.stderr)
        replay_freeze = json.loads((replay_output / "freeze.json").read_bytes())
        for first, second in zip(freeze["winners"], replay_freeze["winners"], strict=True):
            for key in ("candidate_id", "tied_candidate_ids", "validation", "model_revision", "artifact"):
                self.assertEqual(first[key], second[key], key)

    def test_rejects_changed_cohort_shared_state_and_provenance_before_creating_evidence(self):
        identity = self.snapshot()
        output = self.root / "rejected"
        manifest_path = self.bundle / "inputs.json"
        original_manifest = manifest_path.read_bytes()
        self.assertIn("identity_mismatch", self.select("0" * 64, output, expected=1))
        for path, reason in (
            (self.bundle / "validation.npz", "cohort_mismatch"),
            (self.root / "budget/selected/preprocessor.json", "selection_provenance_mismatch"),
            (self.root / "budget/selected/candidate_groups.csv", "selection_provenance_mismatch"),
        ):
            with self.subTest(file=path.name):
                original = path.read_bytes()
                path.write_bytes(original + b"changed")
                try:
                    self.assertIn(reason, self.select(identity, output, expected=1))
                    self.assertFalse(output.exists())
                finally:
                    path.write_bytes(original)

        split_path = self.root / "split/split_manifest.json"
        split = json.loads(split_path.read_bytes())
        split["partitions"]["test"]["split_id"] = "0" * 64
        original_split = split_path.read_bytes()
        split_path.write_text(json.dumps(split), encoding="utf-8")
        try:
            self.assertIn("split_manifest_mismatch", self.select(identity, output, expected=1))
            self.assertFalse(output.exists())
        finally:
            split_path.write_bytes(original_split)

        for field in ("class_order", "feature_order", "source_identity", "membership", "artifact_id"):
            with self.subTest(field=field):
                manifest = json.loads(original_manifest)
                if field == "source_identity":
                    manifest[field]["wamm_revision"] = "different_revision"
                elif field == "membership":
                    manifest["cohorts"]["train"][field]["sha256"] = "0" * 64
                elif field == "artifact_id":
                    manifest["cohorts"]["train"][field] = "0" * 64
                else:
                    manifest[field].reverse()
                altered = json.dumps(manifest).encode()
                manifest_path.write_bytes(altered)
                self.assertIn("selection_provenance_mismatch", self.select(hashlib.sha256(altered).hexdigest(), output, expected=1))
                self.assertFalse(output.exists())

    def test_synthetic_rows_are_refused_when_the_class_map_lacks_their_classes(self):
        identity = self.snapshot()
        output = self.root / "augmented"
        stderr = self.invoke(
            "select-validation-winners", "--inputs-dir", self.bundle, "--inputs-id", identity,
            "--split-dir", self.root / "split", "--selected-dir", self.root / "budget/selected",
            "--output-dir", output, "--synthetic-rows-per-class", "6", expected=1,
        )
        self.assertIn("augmentation_failed", stderr)
        self.assertFalse((output / "freeze.json").exists())

    def test_missing_and_excessive_peak_readings_cannot_make_a_winner(self):
        identity = self.snapshot()
        output = self.root / "over-budget"
        measurement = SelectionMeasurement(FitClock(1800), fixture_peak)
        self.assertIn("missing_eligible_family", self.select(identity, output, expected=1, measurement=measurement))
        self.assertFalse((output / "freeze.json").exists())
        selection = json.loads((output / "selection.json").read_bytes())
        self.assertEqual(selection["missing_families"], ["ann"])
        self.assertEqual(selection["measurement"]["method"]["mode"], "controlled_fixture")
        lr, lr_l2, _, _, _, tree, _, _, _, ann_fit, _, _ = selection["results"]
        self.assertEqual((lr["status"], lr["reason"]), ("incomplete", "missing_measurement"))
        self.assertEqual(lr_l2["status"], "eligible")
        self.assertEqual(tree["resources"], {"fit_wall_seconds": 1800, "peak_ram_bytes": 4 * 1024**3, "status": "passed"})
        self.assertEqual((ann_fit["status"], ann_fit["reason"]), ("excluded", "budget_exceeded"))
        self.assertEqual(ann_fit["resources"]["peak_ram_bytes"], 4 * 1024**3 + 1)

    def test_fits_longer_than_thirty_minutes_do_not_freeze(self):
        identity = self.snapshot()
        output = self.root / "time-budget"
        measurement = SelectionMeasurement(FitClock(1800.01), fixture_peak)
        self.select(identity, output, expected=1, measurement=measurement)
        self.assertFalse((output / "freeze.json").exists())
        selection = json.loads((output / "selection.json").read_bytes())
        self.assertEqual(selection["missing_families"], ["logistic_regression", "decision_tree", "ann"])
        for result in selection["results"]:
            self.assertEqual((result["status"], result["reason"]), ("excluded", "budget_exceeded"))
            self.assertEqual(result["resources"]["fit_wall_seconds"], 1800.01)
