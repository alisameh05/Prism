"""Binary target preparation through the offline milestone command."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from core.features import FEATURE_NAMES
from prism_ml.__main__ import main
from prism_ml.binary_metrics import binary_validation_metrics
from prism_ml.binary_milestone import load_binary_inputs, run_binary_decision_tree
from prism_ml.data_prep.wamm import SourceSpec, compute_archive_hashes
from prism_ml.trainers.train_binary_lr import BinaryLogisticGradientCheck
from tests.test_prepare import _build_sqlite_xz


class BinaryMilestoneTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.handoff, self.split, self.pilot = (self.root / name for name in ("handoff", "split", "pilot"))
        self.output = self.root / "binary"
        split_inputs = ("--handoff-dir", self.handoff, "--split-dir", self.split)
        self.inputs = (*split_inputs, "--pilot-dir", self.pilot)
        self.requests = (
            "GET /orchard HTTP/1.1",
            "HEAD /linen-PRISM_BINARY_CANARY HTTP/1.1",
            "OPTIONS /meadow/clearing/wildflowers HTTP/1.1",
        )
        labels = {name: (name.lower(), name) for name in ("Normal", "Alpha", "Zebra")}
        rows = [
            (request, label)
            for request in self.requests
            for label in ("Normal", "Zebra", "Normal", "Alpha", "Zebra")
        ]
        archive = _build_sqlite_xz(self.root / "inert.db.xz", [("combined_data", "col1", "col2", rows)])
        self.source = SourceSpec("inert-binary", compute_archive_hashes(archive).git_blob_sha1, labels)
        self.invoke("prepare", "--archive", archive, "--output-dir", self.handoff)
        self.invoke("split", "--handoff-dir", self.handoff, "--output-dir", self.split)
        self.invoke("pilot", *split_inputs, "--output-dir", self.pilot, "--target-rows", 5)

    def invoke(self, *args, expected=0, source=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = main(tuple(map(str, args)), source=source or self.source)
            except SystemExit as exc:
                code = exc.code
        self.assertEqual(code, expected, err.getvalue())
        return out.getvalue(), err.getvalue()

    def test_command_reconciles_binary_counts_and_verified_cohort_ids(self):
        stdout, _ = self.invoke("binary-milestone", *self.inputs, "--output-dir", self.output)
        report = json.loads((self.output / "binary_inputs.json").read_bytes())
        split = json.loads((self.split / "split_manifest.json").read_bytes())
        pilot = json.loads((self.pilot / "pilot_manifest.json").read_bytes())

        self.assertEqual(report["class_order"], ["normal", "malicious"])
        self.assertEqual(report["source_class_order"], ["normal", "alpha", "zebra"])
        self.assertEqual(report["target_by_class_id"], {"normal": 0, "alpha": 1, "zebra": 1})
        self.assertEqual(report["pilot"]["candidate_id"], pilot["candidate_id"])
        self.assertEqual(report["pilot"]["artifact_id"], pilot["artifact_id"])
        self.assertEqual(report["validation"]["split_id"], split["partitions"]["validation"]["split_id"])
        self.assertEqual(report["shared"], pilot["shared"])
        for cohort in (report["pilot"], report["validation"]):
            self.assertEqual((cohort["rows"], cohort["groups"]), (5, 1))
            self.assertEqual(cohort["class_rows"], {"normal": 2, "malicious": 3})
        self.assertIn("normal=2, malicious=3", stdout)
        self.assertNotIn("PRISM_BINARY_CANARY", stdout + json.dumps(report))

    def test_loaded_arrays_preserve_row_order_and_transform_validation_without_refitting(self):
        inputs = load_binary_inputs(self.handoff, self.split, self.pilot, source=self.source)
        for cohort in (inputs.train, inputs.validation):
            self.assertEqual(cohort.features.shape, (5, len(FEATURE_NAMES)))
            np.testing.assert_array_equal(cohort.targets, [0, 1, 0, 1, 1])

        partition_by_group = dict(line.split(",") for line in
                                  (self.split / "group_membership.csv").read_text().splitlines()[1:])
        lengths = {}
        with (self.handoff / "grouped_rows.jsonl").open(encoding="utf-8") as rows:
            for line in rows:
                row = json.loads(line)
                lengths[partition_by_group[row["group_id"]]] = float(np.log1p(len(row["request_text"].replace("\r\n", "\n"))))
        length_feature = FEATURE_NAMES.index("log_request_length")
        # Train has one group of repeated requests, so the saved length std is 1.
        np.testing.assert_allclose(inputs.train.features[:, length_feature], np.zeros(5), rtol=0, atol=1e-12)
        np.testing.assert_allclose(inputs.validation.features[:, length_feature],
                                   np.full(5, lengths["validation"] - lengths["train"]), rtol=0, atol=1e-12)

    def test_command_fits_binary_targets_and_scores_verified_validation(self):
        self.invoke("binary-milestone", *self.inputs, "--decision-tree", "--output-dir", self.output)
        report = json.loads((self.output / "binary_decision_tree.json").read_bytes())
        inputs = json.loads((self.output / "binary_inputs.json").read_bytes())

        self.assertEqual(report["inputs"], inputs)
        self.assertEqual(inputs["pilot"]["class_rows"], {"normal": 2, "malicious": 3})
        self.assertEqual(report["settings"], {
            "criterion": "entropy", "imbalance_treatment": "unweighted", "max_depth": 8,
            "min_samples_split": 10, "min_samples_leaf": 5, "seed": 116,
        })
        self.assertEqual(report["tree"], {"depth": 0, "node_count": 1})
        # The two attack classes win only after combining them into one target.
        # All five validation rows reach the same leaf, against labels 0, 1, 0, 1, 1.
        scores = report["validation_metrics"]
        self.assertEqual(scores["support"], {"normal": 2, "malicious": 3})
        self.assertEqual(scores["confusion_counts"], {"tn": 0, "fp": 2, "fn": 0, "tp": 3})
        self.assertEqual(scores["accuracy"], 3 / 5)
        self.assertEqual(scores["malicious_precision"], 3 / 5)
        self.assertEqual(scores["malicious_recall"], 1)
        self.assertEqual(scores["malicious_f1"], 6 / 8)
        self.assertNotIn("PRISM_BINARY_CANARY", json.dumps(report))

    def test_relabeling_only_verified_validation_preserves_fixed_probe_decisions(self):
        membership = (self.split / "group_membership.csv").read_text().splitlines()[1:]
        validation_group = next(line.split(",")[0] for line in membership if line.endswith(",validation"))
        rows = [json.loads(line) for line in (self.handoff / "grouped_rows.jsonl").read_text().splitlines()]
        validation_request = next(row["request_text"] for row in rows if row["group_id"] == validation_group)
        relabeled_rows = [
            (request, label)
            for request in self.requests
            for label in ("Normal", "Zebra", "Normal", "Alpha", "Normal" if request == validation_request else "Zebra")
        ]
        archive = _build_sqlite_xz(self.root / "relabeled.db.xz", [("combined_data", "col1", "col2", relabeled_rows)])
        source = SourceSpec("relabeled-binary", compute_archive_hashes(archive).git_blob_sha1, self.source.label_mapping)
        handoff, split, pilot = (self.root / f"relabeled-{name}" for name in ("handoff", "split", "pilot"))
        self.invoke("prepare", "--archive", archive, "--output-dir", handoff, source=source)
        self.invoke("split", "--handoff-dir", handoff, "--output-dir", split, source=source)
        self.invoke("pilot", "--handoff-dir", handoff, "--split-dir", split, "--output-dir", pilot,
                    "--target-rows", 5, source=source)

        original = load_binary_inputs(self.handoff, self.split, self.pilot, source=self.source)
        relabeled = load_binary_inputs(handoff, split, pilot, source=source)
        np.testing.assert_array_equal(original.train.features, relabeled.train.features)
        np.testing.assert_array_equal(original.train.targets, relabeled.train.targets)
        np.testing.assert_array_equal(original.validation.features, relabeled.validation.features)
        np.testing.assert_array_equal(relabeled.validation.targets, [0, 1, 0, 1, 0])

        tree, report = run_binary_decision_tree(original)
        changed_tree, changed_report = run_binary_decision_tree(relabeled)
        probe = np.concatenate((original.train.features[:1], original.validation.features[:1]))
        np.testing.assert_array_equal(tree.predict_proba(probe).argmax(axis=1), [1, 1])
        np.testing.assert_array_equal(changed_tree.predict_proba(probe), tree.predict_proba(probe))
        self.assertEqual(report["validation_metrics"]["confusion_counts"], {"tn": 0, "fp": 2, "fn": 0, "tp": 3})
        self.assertEqual(changed_report["validation_metrics"]["confusion_counts"], {"tn": 0, "fp": 3, "fn": 0, "tp": 2})

    def test_binary_metrics_keep_zero_denominators_null_in_json(self):
        normal = np.array([0, 0, 0], dtype=np.int64)
        report = json.loads(json.dumps(binary_validation_metrics(normal, normal), allow_nan=False))
        self.assertEqual(report["confusion_counts"], {"tn": 3, "fp": 0, "fn": 0, "tp": 0})
        self.assertEqual(report["accuracy"], 1.0)
        for ratio in ("malicious_precision", "malicious_recall", "malicious_f1"):
            self.assertIsNone(report[ratio])
        self.assertEqual(report["undefined_metrics"], {
            "malicious_precision": "No predicted malicious rows.",
            "malicious_recall": "No reference malicious rows.",
            "malicious_f1": "No reference or predicted malicious rows.",
        })

    def test_command_fits_and_reports_frozen_validation(self):
        stdout, _ = self.invoke("binary-milestone", *self.inputs, "--logistic-regression", "--output-dir", self.output)
        report_path = self.output / "binary_logistic_regression.json"
        report = json.loads(report_path.read_bytes())
        self.assertEqual(report["inputs"], json.loads((self.output / "binary_inputs.json").read_bytes()))
        self.assertEqual(report["inputs"]["pilot"]["class_rows"], {"normal": 2, "malicious": 3})
        self.assertEqual(report["inputs"]["validation"]["class_rows"], {"normal": 2, "malicious": 3})
        self.assertEqual(report["validation_metrics"]["confusion_counts"], {"tn": 0, "fp": 2, "fn": 0, "tp": 3})
        self.assertEqual(report["validation_metrics"]["accuracy"], 0.6)
        self.assertEqual(report["validation_metrics"]["malicious_precision"], 0.6)
        self.assertEqual(report["validation_metrics"]["malicious_recall"], 1.0)
        self.assertEqual(report["validation_metrics"]["malicious_f1"], 0.75)
        self.assertLess(report["loss_history"][-1], report["loss_history"][0])
        self.assertEqual(len(report["loss_history"]), report["settings"]["epochs"] + 1)
        self.assertTrue(report["gradient_check"]["passed"])
        self.assertIn("binary_logistic_regression.json", stdout)
        self.assertNotIn("PRISM_BINARY_CANARY", stdout + json.dumps(report))
        self.assertFalse((self.output / "binary_milestone_evidence.json").exists())

        replay = self.root / "replay"
        self.invoke("binary-milestone", *self.inputs, "--logistic-regression", "--output-dir", replay)
        self.assertEqual(report_path.read_bytes(), (replay / report_path.name).read_bytes())

    def test_command_publishes_both_requested_models_with_shared_inputs(self):
        self.invoke("binary-milestone", *self.inputs, "--logistic-regression", "--decision-tree",
                    "--output-dir", self.output)
        expected_files = {"binary_inputs.json", "binary_decision_tree.json", "binary_logistic_regression.json"}
        self.assertEqual({path.name for path in self.output.iterdir()}, expected_files)
        inputs = json.loads((self.output / "binary_inputs.json").read_bytes())
        for model in ("decision_tree", "logistic_regression"):
            report = json.loads((self.output / f"binary_{model}.json").read_bytes())
            self.assertEqual(report["model_id"], model)
            self.assertEqual(report["inputs"], inputs)
            self.assertEqual(report["validation_metrics"]["confusion_counts"], {"tn": 0, "fp": 2, "fn": 0, "tp": 3})

    def test_command_qualifies_three_models_on_one_verified_fixture(self):
        args = ("binary-milestone", *self.inputs, "--all-models", "--output-dir")
        stdout, _ = self.invoke(*args, self.output)
        path = self.output / "binary_milestone_evidence.json"
        self.assertEqual(list(self.output.iterdir()), [path])
        payload = path.read_bytes()
        report = json.loads(payload)
        self.assertEqual(report["binary_milestone_version"], 1)
        pilot = json.loads((self.pilot / "pilot_manifest.json").read_bytes())
        split = json.loads((self.split / "split_manifest.json").read_bytes())
        inputs = report["inputs"]
        self.assertEqual(inputs["pilot"]["artifact_id"], pilot["artifact_id"])
        self.assertEqual(inputs["shared"], pilot["shared"])
        self.assertEqual(inputs["validation"]["split_id"], split["partitions"]["validation"]["split_id"])
        self.assertNotIn(split["partitions"]["test"]["split_id"], payload.decode())
        self.assertEqual(inputs["target_by_class_id"], {"normal": 0, "alpha": 1, "zebra": 1})
        check = report["gradient_check"]
        self.assertTrue(check["passed"])
        self.assertEqual(check["components_checked"], 4)
        self.assertLess(check["maximum_absolute_error"], 1e-5)

        self.assertEqual(set(report["models"]), {"logistic_regression", "decision_tree", "ann"})
        for model in report["models"].values():
            self.assertEqual(model["settings"]["seed"], 116)
            self.assertTrue(model["decision_rule"])
            self.assertEqual(model["train_support"], {"normal": 2, "malicious": 3})
            metrics = model["validation_metrics"]
            tn, fp, fn, tp = (metrics["confusion_counts"][key] for key in ("tn", "fp", "fn", "tp"))
            self.assertEqual((tn + fp, fn + tp), (2, 3))
            self.assertEqual(metrics["confusion_matrix"]["counts"], [[tn, fp], [fn, tp]])
            self.assertEqual(metrics["accuracy"], (tn + tp) / 5)
            self.assertEqual(metrics["malicious_recall"], tp / 3)
            self.assertEqual(metrics["malicious_f1"], 2 * tp / (2 * tp + fp + fn))
            if tp + fp:
                self.assertEqual(metrics["malicious_precision"], tp / (tp + fp))
            else:
                self.assertIsNone(metrics["malicious_precision"])
                self.assertTrue(metrics["undefined_metrics"]["malicious_precision"])
        self.assertNotIn("PRISM_BINARY_CANARY", stdout + payload.decode())
        self.assertNotRegex(payload.decode(), r'"(?:request_text|predictions|features|targets)"\s*:')

        replay = self.root / "replay"
        self.invoke(*args, replay)
        self.assertEqual((replay / path.name).read_bytes(), payload)
        self.assert_rejected("output_dir_exists", self.output, "--all-models")
        self.assertEqual(path.read_bytes(), payload)

    def test_failed_gradient_check_or_fit_never_publishes_reports(self):
        at_threshold = BinaryLogisticGradientCheck(1e-6, 1e-5, 1e-5, 4)
        with patch("prism_ml.binary_milestone.check_binary_logistic_gradient", return_value=at_threshold):
            self.assert_rejected("gradient_check_failed", self.output, "--logistic-regression")
            self.assert_rejected("gradient_check_failed", self.output, "--logistic-regression", "--decision-tree")
            self.assert_rejected("[binary_milestone] gradient_check_failed", self.output, "--all-models")
        self.assertFalse(self.output.exists())

        with patch("prism_ml.binary_milestone.fit_binary_logistic", side_effect=FloatingPointError):
            self.assert_rejected("logistic_fit_failed", self.output, "--logistic-regression")
        self.assertFalse(self.output.exists())

        with patch("prism_ml.binary_ann.fit", side_effect=FloatingPointError("PRISM_BINARY_CANARY")):
            self.assert_rejected("[binary_ann] fit_failed", self.output, "--all-models")
        self.assertFalse(self.output.exists())

    def assert_rejected(self, reason, output, *options):
        stdout, stderr = self.invoke("binary-milestone", *self.inputs, *options, "--output-dir", output, expected=1)
        self.assertEqual(stdout, "")
        self.assertIn(reason, stderr)
        self.assertNotIn("PRISM_BINARY_CANARY", stderr)

    def test_rejects_crossed_pilot_membership_and_preserves_prior_output(self):
        self.invoke("binary-milestone", *self.inputs, "--output-dir", self.output)
        completed = self.output / "binary_inputs.json"
        before = completed.read_bytes()
        self.assert_rejected("[binary_milestone] output_dir_exists", self.output)

        membership = (self.split / "group_membership.csv").read_text().splitlines()
        validation_group = next(line.split(",")[0] for line in membership if line.endswith(",validation"))
        (self.pilot / "candidate_groups.csv").write_bytes(f"group_id,rows\n{validation_group},5\n".encode())
        failed = self.root / "failed"
        self.assert_rejected("[pilot] COMPONENT_DIGEST_MISMATCH", failed, "--all-models")
        self.assertFalse(failed.exists())
        self.assertEqual(completed.read_bytes(), before)

    def test_rejects_preprocessor_with_mismatched_fitted_state_after_digest_check(self):
        preprocessor = self.pilot / "preprocessor.json"
        fitted = json.loads(preprocessor.read_bytes())
        fitted["mean"][FEATURE_NAMES.index("log_request_length")] += 1
        payload = json.dumps(fitted).encode()
        preprocessor.write_bytes(payload)

        manifest_path = self.pilot / "pilot_manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        manifest["shared"]["preprocessor"]["sha256"] = hashlib.sha256(payload).hexdigest()
        artifact_identity = json.dumps([manifest["candidate_id"], manifest["shared"]],
                                       sort_keys=True, separators=(",", ":"))
        manifest["artifact_id"] = hashlib.sha256(artifact_identity.encode()).hexdigest()
        manifest_path.write_bytes(json.dumps(manifest).encode())
        self.assert_rejected("[pilot] fitted_state_mismatch", self.output)
        self.assertFalse(self.output.exists())

    def test_rejects_unknown_class_even_when_handoff_and_split_digests_match(self):
        grouped = self.handoff / "grouped_rows.jsonl"
        first, rest = grouped.read_bytes().split(b"\n", maxsplit=1)
        row = json.loads(first)
        row["class_id"] = "PRISM_BINARY_CANARY"
        payload = json.dumps(row).encode() + b"\n" + rest
        grouped.write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()

        handoff_path = self.handoff / "handoff.json"
        handoff = json.loads(handoff_path.read_bytes())
        handoff["artifacts"][grouped.name]["sha256"] = digest
        handoff_path.write_bytes(json.dumps(handoff).encode())
        split_path = self.split / "split_manifest.json"
        split = json.loads(split_path.read_bytes())
        split["m1_artifact_sha256"][grouped.name] = digest
        split_path.write_bytes(json.dumps(split).encode())

        self.assert_rejected("[split] invalid_grouped_row", self.output)
        self.assertFalse(self.output.exists())
