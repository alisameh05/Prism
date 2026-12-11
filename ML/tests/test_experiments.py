"""Observe M5 studies through the offline CLI and their evidence."""

from contextlib import redirect_stderr, redirect_stdout
from fractions import Fraction
from io import StringIO
import json
import math
from multiprocessing.process import BaseProcess
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from prism_ml.__main__ import main
from prism_ml.baseline_jobs import MeasurementRuntime
from prism_ml.data_prep.wamm import SourceSpec, compute_archive_hashes
from tests.test_prepare import _build_sqlite_xz
from tests.test_training_budget import FixtureJobs


class ExperimentCLIFixture:
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = root = Path(scratch.name)
        self.bundle = root / "experiment-inputs"
        mapping = {"Normal": ("normal", "Normal"), "Fixture": ("fixture", "Fixture")}
        rows = [
            (f"GET /{name}/{'x' * width} HTTP/1.1", label)
            for label, lengths in (("Normal", range(2, 14, 2)), ("Fixture", range(20, 32, 2)))
            for name, width in enumerate(lengths)
            for _ in range(2)
        ]
        archive = _build_sqlite_xz(root / "inert.db.xz", [("combined_data", "col1", "col2", rows)])
        self.archive = archive
        self.source = SourceSpec("inert", compute_archive_hashes(archive).git_blob_sha1, mapping)
        handoff, split, pilot, budget = (root / name for name in ("handoff", "split", "pilot", "budget"))
        self.handoff = handoff
        self.invoke("prepare", "--archive", archive, "--output-dir", handoff)
        self.invoke("split", "--handoff-dir", handoff, "--output-dir", split)
        paths = ("--handoff-dir", handoff, "--split-dir", split)
        self.invoke("pilot", *paths, "--target-rows", 8, "--output-dir", pilot)
        fixture = FixtureJobs({})
        runtime = MeasurementRuntime(fixture.fit, fixture.clock, fixture.memory)
        self.invoke("training-budget", *paths, "--pilot-dir", pilot, "--output-dir", budget, runtime=runtime)
        self.prepare_args = (*paths, "--pilot-dir", pilot, "--budget-dir", budget)
        self.runtime = runtime

    def invoke(self, *args, expected=0, runtime=None, **kwargs):
        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                code = main(tuple(map(str, args)), source=self.source, measurement_runtime=runtime, **kwargs)
            except SystemExit as exc:
                code = exc.code
        self.assertEqual(code, expected, stderr.getvalue())
        return stdout.getvalue() + stderr.getvalue()

    def snapshot(self):
        output = self.invoke(
            "prepare-experiment-inputs", *self.prepare_args, "--output-dir", self.bundle, runtime=self.runtime,
        )
        return output.strip().split()[-1]


class ExperimentCLITests(ExperimentCLIFixture, unittest.TestCase):
    def run_study(self, output, identity, *settings, expected=0):
        return self.invoke(
            "experiment", "ann-optimizers", "--inputs-dir", self.bundle, "--inputs-id", identity,
            "--output-dir", output, *settings, expected=expected,
        )

    def replay(self, report):
        output = self.root / "replay"
        command = report["command"].copy()
        command[command.index("--output-dir") + 1] = str(output)
        completed = subprocess.run(command, cwd=report["working_directory"], capture_output=True, text=True, check=False)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return json.loads((output / "experiment.json").read_bytes())

    def test_tree_complexity_cli_replays_both_sweeps_and_retains_identical_fits(self):
        identity = self.snapshot()
        output = self.root / "tree-complexity"
        self.invoke(
            "experiment", "tree-complexity", "--inputs-dir", self.bundle, "--inputs-id", identity,
            "--output-dir", output, "--max-depths", 0, 1, 2, 8, "--min-samples-splits", 10, 17, 20,
        )
        report = json.loads((output / "experiment.json").read_bytes())
        replay = self.replay(report)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["inputs_id"], identity)
        self.assertEqual(set(report["inputs"]["cohorts"]), {"train", "validation"})
        for key in ("status", "inputs", "inputs_id", "fixed_settings", "sweeps", "code"):
            self.assertEqual(report[key], replay[key], key)
        self.assertEqual(report["fixed_settings"]["criterion"], "entropy")
        self.assertEqual(report["fixed_settings"]["min_samples_leaf"], 5)

        expected = {
            # Configured depth, configured minimum split, realized depth, nodes, leaves.
            "depth-0": (0, 10, 0, 1, 1),
            "depth-1": (1, 10, 1, 3, 2),
            "depth-2": (2, 10, 1, 3, 2),
            "depth-8": (8, 10, 1, 3, 2),
            "split-10": (8, 10, 1, 3, 2),
            "split-17": (8, 17, 0, 1, 1),
            "split-20": (8, 20, 0, 1, 1),
        }
        self.assertEqual(report["sweeps"]["max_depth"]["candidates"], [0, 1, 2, 8])
        self.assertEqual(report["sweeps"]["min_samples_split"]["candidates"], [10, 17, 20])
        self.assertEqual(set(report["variants"]), set(expected))
        for name, (depth_limit, split_limit, depth, nodes, leaves) in expected.items():
            variant = report["variants"][name]
            self.assertEqual(variant["status"], "complete")
            self.assertEqual(variant["settings"], {
                **report["fixed_settings"], "max_depth": depth_limit, "min_samples_split": split_limit,
            })
            self.assertEqual(variant["structure"], {"depth": depth, "node_count": nodes, "leaf_count": leaves})
            for cohort, per_class in (("training", 8), ("validation", 2)):
                self.assertAlmostEqual(variant[cohort]["macro_f1"], 1.0 if depth else 1 / 3)
                self.assertEqual(variant[cohort]["confusion_matrix"], [
                    [per_class, 0], [0, per_class] if depth else [per_class, 0],
                ])
            for key in ("settings", "structure", "training", "validation", "model_revision"):
                self.assertEqual(variant[key], replay["variants"][name][key], (name, key))
            journal = json.loads((output / variant["checkpoint"]).read_bytes())
            self.assertEqual(journal["structure"], variant["structure"])

        variants = report["variants"]
        self.assertEqual(variants["depth-1"]["model_revision"], variants["split-10"]["model_revision"])
        self.assertEqual(variants["depth-0"]["model_revision"], variants["split-20"]["model_revision"])
        self.assertNotEqual(variants["depth-0"]["model_revision"], variants["depth-1"]["model_revision"])
        for evidence, path in ((report, output), (replay, self.root / "replay")):
            self.assert_tree_plot_matches_report(evidence, path)

    def assert_tree_plot_matches_report(self, report, output):
        plot = (output / report["plot"]).read_text(encoding="utf-8")
        for label in ("Realized node count", "Macro F1", "Training", "Validation"):
            self.assertIn(label, plot)
        namespace = {"svg": "http://www.w3.org/2000/svg"}
        parser = ElementTree.XMLParser(target=ElementTree.TreeBuilder(insert_comments=True))
        image = ElementTree.fromstring(plot, parser=parser)

        def axis_coordinates(panel, coordinate):
            ticks = {}
            for tick in panel.findall(f".//svg:g", namespace):
                if tick.get("id", "").startswith(f"{coordinate}tick_"):
                    label = next(item.text for item in tick.iter() if item.tag is ElementTree.Comment)
                    ticks[float(label)] = float(tick.find(".//svg:use", namespace).get(coordinate))
            low, high = min(ticks), max(ticks)
            return low, ticks[low], (ticks[high] - ticks[low]) / (high - low)

        panels = [image.find(f".//svg:g[@id='axes_{number}']", namespace) for number in (1, 2)]
        y_label, y_origin, y_scale = axis_coordinates(panels[0], "y")
        for field, panel in zip(("max_depth", "min_samples_split"), panels, strict=True):
            x_label, x_origin, x_scale = axis_coordinates(panel, "x")
            names = report["sweeps"][field]["variants"]
            for cohort in ("training", "validation"):
                series = panel.find(f".//svg:g[@id='{field}-{cohort}']", namespace)
                points = series.findall(".//svg:use", namespace)
                self.assertEqual(len(points), len(names))
                for marker, name in zip(points, names, strict=True):
                    variant = report["variants"][name]
                    nodes, score = variant["structure"]["node_count"], variant[cohort]["macro_f1"]
                    self.assertAlmostEqual(float(marker.get("x")), x_origin + (nodes - x_label) * x_scale, places=4)
                    self.assertAlmostEqual(float(marker.get("y")), y_origin + (score - y_label) * y_scale, places=4)

    def test_tree_complexity_rejects_invalid_candidate_grids(self):
        output = self.root / "rejected"
        for flag, candidates in (
            ("--max-depths", (4,)), ("--max-depths", (4, 4)), ("--max-depths", (0, -1)),
            ("--min-samples-splits", (10,)), ("--min-samples-splits", (10, 10)), ("--min-samples-splits", (1, 10)),
        ):
            with self.subTest(flag=flag, candidates=candidates):
                error = self.invoke(
                    "experiment", "tree-complexity", "--inputs-dir", self.bundle, "--inputs-id", "0" * 64,
                    "--output-dir", output, flag, *candidates, expected=1,
                )
                self.assertIn("invalid_tree_candidates", error)
                self.assertFalse(output.exists())

    def test_ann_widths_cli_exports_and_replays_equal_epoch_curves(self):
        identity = self.snapshot()
        output = self.root / "widths"
        self.invoke(
            "experiment", "ann-widths", "--inputs-dir", self.bundle, "--inputs-id", identity,
            "--output-dir", output, "--hidden-widths", 4, 8, "--epochs", 5, "--batch-size", 4,
        )
        report = json.loads((output / "experiment.json").read_bytes())
        replay = self.replay(report)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["changed_variable"], "hidden_width")
        self.assertEqual(report["inputs_id"], identity)
        self.assertEqual(set(report["inputs"]["cohorts"]), {"train", "validation"})
        for key in ("status", "inputs_id", "inputs", "changed_variable", "fixed_settings", "protocol", "code"):
            self.assertEqual(report[key], replay[key], key)
        self.assertEqual(report["protocol"]["hidden_widths"], [4, 8])
        self.assertEqual(report["fixed_settings"]["epochs"], 5)
        self.assertEqual(report["fixed_settings"]["optimizer"], "adam")
        self.assertEqual(report["fixed_settings"]["seed"], 116)
        self.assertEqual(report["fixed_settings"]["batch_order_seed"], 116)
        self.assertEqual(report["fixed_settings"]["effective_batch_size"], 4)
        self.assertEqual(set(report["variants"]), {"width-4", "width-8"})
        self.assertNotEqual(report["variants"]["width-4"]["model_revision"], report["variants"]["width-8"]["model_revision"])
        for width in (4, 8):
            name = f"width-{width}"
            variant, rerun = report["variants"][name], replay["variants"][name]
            self.assertEqual(variant["status"], "complete")
            self.assertEqual(variant["settings"], {**report["fixed_settings"], "hidden_width": width})
            self.assertEqual(variant["settings"], rerun["settings"])
            self.assertEqual(variant["optimizer_settings"], rerun["optimizer_settings"])
            self.assertEqual(variant["optimizer_settings"], report["variants"]["width-4"]["optimizer_settings"])
            self.assertEqual(variant["model_revision"], rerun["model_revision"])
            self.assertEqual([point["epoch"] for point in variant["epochs"]], [1, 2, 3, 4, 5])
            for left, right in zip(variant["epochs"], rerun["epochs"], strict=True):
                self.assertEqual(left["epoch"], right["epoch"])
                for loss in ("training_loss", "validation_loss"):
                    self.assertTrue(math.isfinite(left[loss]))
                    self.assertTrue(math.isclose(left[loss], right[loss], rel_tol=1e-10, abs_tol=1e-12))
            journal = json.loads((output / variant["checkpoint"]).read_bytes())
            self.assertEqual(journal["epochs"], variant["epochs"])

        plot = (output / report["plot"]).read_text(encoding="utf-8")
        for label in ("Width 4 · training", "Width 4 · validation", "Width 8 · training", "Width 8 · validation",
                      "Epoch", "Mean cross-entropy"):
            self.assertIn(label, plot)

    def test_ann_widths_cli_rejects_duplicate_or_nonpositive_widths(self):
        output = self.root / "rejected"
        for widths in ((8, 8), (0, 8), (8, -1)):
            with self.subTest(widths=widths):
                error = self.invoke(
                    "experiment", "ann-widths", "--inputs-dir", self.bundle, "--inputs-id", "0" * 64,
                    "--output-dir", output, "--hidden-widths", *widths, expected=1,
                )
                self.assertIn("invalid_widths", error)
                self.assertFalse(output.exists())

    def test_l2_cli_runs_and_replays_a_controlled_pair_for_each_model(self):
        identity = self.snapshot()
        output = self.root / "regularization"
        self.invoke(
            "experiment", "l2-regularization", "--inputs-dir", self.bundle, "--inputs-id", identity,
            "--output-dir", output, "--positive-l2", 1.0, "--lr-epochs", 5, "--ann-epochs", 5,
        )
        report = json.loads((output / "experiment.json").read_bytes())
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["inputs_id"], identity)
        self.assertEqual(report["changed_variable"], "l2")
        self.assertEqual(report["protocol"]["l2_values"], [0.0, 1.0])
        self.assertIn("Biases are excluded", report["protocol"]["penalty"])
        self.assertEqual(set(report["comparisons"]), {"logistic_regression", "ann"})
        replay = self.replay(report)
        for key in ("status", "inputs_id", "inputs", "changed_variable", "protocol", "code"):
            self.assertEqual(report[key], replay[key], key)
        for model, optimizer in (("logistic_regression", "gradient_descent"), ("ann", "adam")):
            comparison = report["comparisons"][model]
            final = comparison["final"]
            self.assertEqual(final["epoch"], 5)
            control, regularized = (report["variants"][comparison["variants"][level]] for level in ("zero", "positive"))
            self.assertEqual(control["settings"]["optimizer"], optimizer)
            self.assertEqual(control["settings"]["l2"], 0.0)
            self.assertEqual(regularized["settings"], {**control["settings"], "l2": 1.0})
            self.assertEqual(control["optimizer_settings"], regularized["optimizer_settings"])
            self.assertNotEqual(control["model_revision"], regularized["model_revision"])
            gaps, scores = {}, {}
            for level, name in comparison["variants"].items():
                variant, rerun = report["variants"][name], replay["variants"][name]
                self.assertEqual(variant["status"], "complete")
                self.assertEqual(rerun["status"], "complete")
                self.assertRegex(variant["model_revision"], r"^sha256:[0-9a-f]{64}$")
                self.assertEqual(rerun["model_revision"], variant["model_revision"])
                self.assertEqual(rerun["settings"], variant["settings"])
                self.assertEqual(rerun["optimizer_settings"], variant["optimizer_settings"])
                self.assertEqual([point["epoch"] for point in variant["epochs"]], [1, 2, 3, 4, 5])
                for left, right in zip(variant["epochs"], rerun["epochs"], strict=True):
                    self.assertEqual(left["epoch"], right["epoch"])
                    for loss in ("training_loss", "validation_loss"):
                        self.assertTrue(math.isfinite(left[loss]))
                        self.assertTrue(math.isclose(left[loss], right[loss], rel_tol=1e-10, abs_tol=1e-12))
                point = variant["epochs"][-1]
                gaps[level] = point["validation_loss"] - point["training_loss"]
                matrix = variant["validation"]["confusion_matrix"]
                self.assertEqual(matrix, rerun["validation"]["confusion_matrix"])
                scores[level] = self.fixture_macro_f1(report, matrix)
                self.assertAlmostEqual(variant["validation"]["macro_f1"], scores[level], places=12)
                self.assertAlmostEqual(rerun["validation"]["macro_f1"], scores[level], places=12)
                for summary in (final, replay["comparisons"][model]["final"]):
                    self.assertAlmostEqual(summary[level]["loss_gap"], gaps[level], places=12)
                    self.assertAlmostEqual(summary[level]["validation_macro_f1"], scores[level], places=12)
            for summary in (final, replay["comparisons"][model]["final"]):
                delta = summary["positive_minus_zero"]
                self.assertAlmostEqual(delta["loss_gap"], gaps["positive"] - gaps["zero"], places=12)
                self.assertAlmostEqual(delta["validation_macro_f1"], scores["positive"] - scores["zero"], places=12)
            plot = (output / comparison["plot"]).read_text(encoding="utf-8")
            for label in ("L2 = 0.0 · training", "L2 = 0.0 · validation", "L2 = 1.0 · training",
                          "L2 = 1.0 · validation", "Epoch", "Mean cross-entropy"):
                self.assertIn(label, plot)

    def test_l2_cli_rejects_nonpositive_or_nonfinite_coefficients(self):
        output = self.root / "rejected"
        for coefficient in (0, -1, "inf", "nan"):
            with self.subTest(coefficient=coefficient):
                error = self.invoke(
                    "experiment", "l2-regularization", "--inputs-dir", self.bundle, "--inputs-id", "0" * 64,
                    "--output-dir", output, "--positive-l2", coefficient, expected=1,
                )
                self.assertIn("invalid_l2", error)
                self.assertFalse(output.exists())

    def fixture_macro_f1(self, report, matrix):
        recorded = report["inputs"]["cohorts"]["validation"]["class_rows"]
        actual = [sum(row) for row in matrix]
        self.assertEqual(actual, [recorded[label] for label in report["inputs"]["class_order"]])
        # For the two-class fixture, both off-diagonal cells count as errors for either class.
        normal, fixture = matrix[0][0], matrix[1][1]
        errors = matrix[1][0] + matrix[0][1]
        return float((Fraction(2 * normal, 2 * normal + errors) + Fraction(2 * fixture, 2 * fixture + errors)) / 2)

    def test_cli_compares_two_optimizers_with_only_train_and_validation_inputs(self):
        identity = self.snapshot()
        (self.handoff / "grouped_rows.jsonl").unlink()
        (self.handoff / "cleaned_rows.jsonl").unlink()
        output = self.root / "comparison"
        self.run_study(output, identity, "--epochs", 3, "--batch-size", 4)
        report = json.loads((output / "experiment.json").read_bytes())
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["inputs_id"], identity)
        self.assertEqual(report["changed_variable"], "optimizer")
        self.assertEqual(report["inputs"]["class_order"], ["normal", "fixture"])
        self.assertEqual(set(report["inputs"]["cohorts"]), {"train", "validation"})
        self.assertEqual(set(report["variants"]), {"gradient_descent", "adam"})
        for variant in report["variants"].values():
            self.assertEqual([point["epoch"] for point in variant["epochs"]], [1, 2, 3])
            self.assertEqual(variant["status"], "complete")
        self.assertTrue((output / report["plot"]).is_file())

    def test_replayed_observations_agree_and_metrics_reconcile_independently(self):
        identity = self.snapshot()
        output = self.root / "first"
        # The fixture's schema v2 features start both optimizers below 0.69. At 0.60 Adam reaches the target
        # at epoch 2 and gradient descent stays above it.
        self.run_study(output, identity, "--epochs", 5, "--batch-size", 4, "--loss-target", 0.6)
        first = json.loads((output / "experiment.json").read_bytes())
        second = self.replay(first)
        for key in ("inputs_id", "inputs", "changed_variable", "fixed_settings", "protocol", "code"):
            self.assertEqual(first[key], second[key], key)
        self.assertEqual(first["fixed_settings"]["batch_size"], 4)
        self.assertEqual(first["fixed_settings"]["learning_rate"], 0.001)
        self.assertEqual(
            first["variants"]["adam"]["optimizer_settings"],
            {"beta1": 0.9, "beta2": 0.999, "epsilon": 1e-8, "bias_correction": True},
        )
        statuses = set()
        for optimizer, variant in first["variants"].items():
            rerun = second["variants"][optimizer]
            matrix = variant["validation"]["confusion_matrix"]
            self.assertEqual(matrix, rerun["validation"]["confusion_matrix"])
            expected_f1 = self.fixture_macro_f1(first, matrix)
            self.assertAlmostEqual(variant["validation"]["macro_f1"], expected_f1, places=12)
            self.assertAlmostEqual(rerun["validation"]["macro_f1"], expected_f1, places=12)
            self.assertEqual(rerun["convergence"], variant["convergence"])
            epochs = variant["epochs"]
            qualifying_epochs = {point["epoch"] for point in epochs if point["validation_loss"] <= 0.6}
            expected_epoch = min(qualifying_epochs, default=None)
            expected_status = "unreached" if expected_epoch is None else "reached"
            self.assertEqual(variant["convergence"], {"first_epoch": expected_epoch, "status": expected_status})
            statuses.add(expected_status)
            for left, right in zip(epochs, rerun["epochs"], strict=True):
                self.assertEqual(left["epoch"], right["epoch"])
                for loss in ("training_loss", "validation_loss"):
                    self.assertTrue(math.isclose(left[loss], right[loss], rel_tol=1e-10, abs_tol=1e-12))
        self.assertEqual(statuses, {"reached", "unreached"})

        plot = (output / first["plot"]).read_text(encoding="utf-8")
        for label in ("Gradient descent · training", "Adam · validation", "Mean cross-entropy", "Validation target"):
            self.assertIn(label, plot)

    def test_cli_refuses_changed_input_identities_before_fitting(self):
        identity = self.snapshot()
        output = self.root / "rejected"
        self.assertIn("identity_mismatch", self.run_study(output, "0" * 64, expected=1))
        validation = self.bundle / "validation.npz"
        validation.write_bytes(validation.read_bytes() + b"changed")
        self.assertIn("cohort_mismatch", self.run_study(output, identity, expected=1))
        self.assertFalse(output.exists())
        for path, reason in (
            (self.root / "budget/selected/candidate_groups.csv", "COMPONENT_DIGEST_MISMATCH"),
            (self.root / "budget/selected/preprocessor.json", "COMPONENT_DIGEST_MISMATCH"),
            (self.root / "budget/selected/labels.json", "COMPONENT_DIGEST_MISMATCH"),
            (self.root / "split/split_manifest.json", "split_manifest_mismatch"),
        ):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                changed = original + b"\n"
                if path.name == "split_manifest.json":
                    manifest = json.loads(original)
                    manifest["partitions"]["validation"]["split_id"] = "0" * 64
                    changed = json.dumps(manifest).encode()
                path.write_bytes(changed)
                try:
                    error = self.invoke(
                        "prepare-experiment-inputs", *self.prepare_args, "--output-dir", output,
                        expected=1, runtime=self.runtime,
                    )
                    self.assertIn(reason, error)
                    self.assertFalse(output.exists())
                finally:
                    path.write_bytes(original)

    def test_cli_keeps_completed_variant_when_the_other_fit_overflows(self):
        identity = self.snapshot()
        output = self.root / "incomplete"
        self.assertIn("incomplete", self.run_study(
            output, identity, "--learning-rate", "1e80", "--batch-size", 4, "--epochs", 4, expected=1,
        ))
        report = json.loads((output / "experiment.json").read_bytes())
        self.assertEqual(report["status"], "incomplete")
        gradient_descent, adam = (report["variants"][name] for name in ("gradient_descent", "adam"))
        self.assertEqual(gradient_descent["status"], "failed")
        self.assertEqual(gradient_descent["reason"], "fit_or_scoring_failed")
        self.assertEqual(adam["status"], "complete")
        self.assertEqual(len(adam["epochs"]), 4)
        self.assertIsNotNone(adam["validation"]["macro_f1"])
        saved = json.loads((output / adam["checkpoint"]).read_bytes())
        self.assertEqual(saved["epochs"], adam["epochs"])
        self.assertTrue((output / report["plot"]).exists())

    def test_cli_keeps_a_finished_variant_if_the_coordinator_is_interrupted(self):
        identity = self.snapshot()
        output = self.root / "interrupted"
        original_join = BaseProcess.join
        joined = 0

        def interrupt_second_join(process, *args, **kwargs):
            nonlocal joined
            original_join(process, *args, **kwargs)
            joined += 1
            if joined == 2:
                raise KeyboardInterrupt

        with patch.object(BaseProcess, "join", interrupt_second_join):
            self.run_study(output, identity, "--epochs", 2, expected=1)
        report = json.loads((output / "experiment.json").read_bytes())
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["reason"], "study_interrupted")
        self.assertTrue((output / report["plot"]).exists())
        for variant in report["variants"].values():
            self.assertEqual(variant["status"], "complete")
            self.assertIsNotNone(variant["validation"]["macro_f1"])
            journal = json.loads((output / variant["checkpoint"]).read_bytes())
            self.assertEqual(journal["validation"], variant["validation"])
            self.assertEqual(journal["resources"], variant["resources"])
