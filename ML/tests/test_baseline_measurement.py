"""Exercise candidate measurements and saved evidence through the ML CLI."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
import csv
from dataclasses import dataclass, replace
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from core.features import FEATURE_NAMES
from prism_ml.__main__ import main
from prism_ml.baseline_jobs import BASELINES, FitInput, MeasurementRuntime
from prism_ml.baseline_trainers import fit_ann, fit_decision_tree, fit_logistic_regression
from prism_ml.data_prep.wamm import SourceSpec, WAMM_LABEL_MAPPING, compute_archive_hashes
from tests.test_prepare import _build_sqlite_xz


REAL_ADAPTERS = {
    "logistic_regression": fit_logistic_regression,
    "decision_tree": fit_decision_tree,
    "ann": fit_ann,
}


@dataclass
class FixtureClock:
    readings: tuple[float, ...] = (10.0, 11.25, 20.0, 22.75)

    def __call__(self):
        now, *remaining = self.readings
        self.readings = tuple(remaining)
        return now


def fixture_peak(baseline):
    return {"logistic_regression": 100_000_000, "decision_tree": 200_000_000, "ann": 300_000_000}[baseline.model_id]


def limits_and_missing_peak(baseline):
    return {"logistic_regression": 4_294_967_296, "decision_tree": 4_294_967_297, "ann": None}[baseline.model_id]


def complete_fit(inputs, baseline):
    pass


def fail_then_exit(inputs, baseline):
    if baseline.model_id == "decision_tree":
        print("PRIVATE_TRAINER_OUTPUT")
        os.write(2, b"PRIVATE_TRAINER_NATIVE_OUTPUT\n")
        raise SystemExit("PRIVATE_TRAINER_ERROR")
    if baseline.model_id == "ann":
        os._exit(7)


def interrupt_second_fit(inputs, baseline):
    if baseline.model_id == "decision_tree":
        raise KeyboardInterrupt


@dataclass(frozen=True)
class FixtureFit:
    output: Path
    candidate_id: str
    artifact_id: str
    row_ids: tuple[str, ...]
    feature_names: tuple[str, ...]
    class_order: tuple[str, ...]
    feature_values: tuple[float, ...]

    def __call__(self, inputs, baseline):
        report = json.loads((self.output / "measurement.json").read_bytes())
        assert inputs.candidate_id == self.candidate_id
        assert inputs.artifact_id == self.artifact_id
        assert inputs.row_ids == self.row_ids
        assert inputs.feature_names == self.feature_names
        assert inputs.class_order == self.class_order
        np.testing.assert_array_equal(inputs.label_indices, np.repeat(np.arange(len(self.class_order)), 6))
        np.testing.assert_allclose(inputs.features[:, inputs.feature_names.index("log_request_length")], self.feature_values)
        assert not inputs.features.flags.writeable
        assert not inputs.label_indices.flags.writeable
        order = ("logistic_regression", "decision_tree", "ann")
        index = order.index(baseline.model_id)
        assert [fit["status"] for fit in report["fits"]] == (
            ["passed"] * index + ["running"] + ["pending"] * (len(order) - index - 1)
        )
        REAL_ADAPTERS[baseline.model_id](inputs, baseline)
        # An exclusive receipt catches duplicate successful calls. Compare the full matrix across workers.
        with (self.output / f"{baseline.model_id}.sha256").open("x", encoding="ascii") as receipt:
            receipt.write(hashlib.sha256(inputs.features.tobytes()).hexdigest())


class MeasurementCLITestCase(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.handoff = self.root / "handoff"
        self.split = self.root / "split"
        self.candidate = self.root / "pilot"
        self.output = self.root / "measurements"
        self.inputs = ("--handoff-dir", self.handoff, "--split-dir", self.split)
        self.measure_args = ("measure-baselines", *self.inputs, "--candidate-dir", self.candidate, "--output-dir", self.output)

    def prepare_fixture(self, rows, mapping, target_rows):
        archive = _build_sqlite_xz(self.root / "inert.db.xz", [("combined_data", "col1", "col2", rows)])
        self.source = SourceSpec("inert", compute_archive_hashes(archive).git_blob_sha1, mapping)
        self.invoke("prepare", "--archive", archive, "--output-dir", self.handoff)
        self.invoke("split", "--handoff-dir", self.handoff, "--output-dir", self.split)
        self.invoke("pilot", *self.inputs, "--target-rows", target_rows, "--output-dir", self.candidate)
        self.pilot = json.loads((self.candidate / "pilot_manifest.json").read_bytes())

    def invoke(self, *args, expected=0, **kwargs):
        stdout, stderr = io.StringIO(), io.StringIO()
        result: int | str | None
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                result = main(tuple(map(str, args)), source=self.source, **kwargs)
            except SystemExit as exc:
                result = exc.code
        if expected is not None:
            self.assertEqual(result, expected, stderr.getvalue())
        return stdout.getvalue() + stderr.getvalue()

    def report(self):
        return json.loads((self.output / "measurement.json").read_bytes())


class BaselineMeasurementTests(MeasurementCLITestCase):
    def setUp(self):
        super().setUp()
        mapping = {"Normal": ("normal", "Normal"), "Fixture": ("fixture", "Fixture")}
        training_requests = ("GET /a HTTP/1.1", "GET /bbbb HTTP/1.1")
        groups = [
            (request, label, 4) for request, label in zip(training_requests, mapping)
        ] + [
            (f"GET /held/{label}/{side}/longer HTTP/1.1", label, 1)
            for label in mapping for side in ("a", "b")
        ]
        rows = [(request, label) for request, label, count in groups for _ in range(count)]
        self.prepare_fixture(rows, mapping, 8)

    def test_real_adapters_propagate_an_invalid_training_label(self):
        features = np.array([[1.0]])
        labels = np.array([2], dtype=np.int64)
        features.setflags(write=False)
        labels.setflags(write=False)
        inputs = FitInput("fixture", "fixture", ("row",), ("feature",), ("normal", "fixture"), features, labels)
        for baseline in BASELINES:
            with self.subTest(model=baseline.model_id):
                with self.assertRaisesRegex(ValueError, "outside the ordered label map"):
                    REAL_ADAPTERS[baseline.model_id](inputs, baseline)

    def test_cli_records_inclusive_limits_and_missing_measurements(self):
        runtime = MeasurementRuntime(complete_fit, FixtureClock((10.0, 11.25, 20.0, 1820.0)), limits_and_missing_peak)
        output = self.invoke(*self.measure_args, measurement_runtime=runtime, expected=1)
        report = self.report()
        self.assertFalse(report["within_budget"])
        self.assertEqual(report["status"], "ineligible")
        first, second, third = report["fits"]
        self.assertEqual([item["status"] for item in report["fits"]], ["passed", "limit_exceeded", "incomplete"])
        self.assertEqual(first["fit_wall_seconds"], 1800.0)
        self.assertEqual(first["peak_ram_bytes"], 4_294_967_296)
        self.assertEqual(second["peak_ram_bytes"], 4_294_967_297)
        self.assertEqual(third["fit_wall_seconds"], 1800.0)
        self.assertIsNone(third["peak_ram_bytes"])
        self.assertIn("missing_measurement", output)

    def test_cli_preserves_failed_and_incomplete_fits_without_leaking_trainer_output(self):
        runtime = MeasurementRuntime(fail_then_exit, FixtureClock(), fixture_peak)
        before = {path: path.read_bytes() for directory in (self.split, self.candidate) for path in directory.iterdir()}
        output = self.invoke(*self.measure_args, measurement_runtime=runtime, expected=1)
        report = self.report()
        self.assertFalse(report["within_budget"])
        first, second, third = report["fits"]
        self.assertEqual(first["status"], "passed")
        self.assertEqual((second["status"], second["stage"], second["reason"]), ("failed", "fit", "fit_failed"))
        self.assertEqual(second["fit_wall_seconds"], 2.75)
        self.assertEqual(second["peak_ram_bytes"], 200_000_000)
        self.assertEqual((third["status"], third["stage"], third["reason"]), ("incomplete", "fit", "worker_exited"))
        self.assertEqual(third["preprocess_wall_seconds"], 1.25)
        self.assertIsNone(third["fit_wall_seconds"])
        self.assertIsNone(third["peak_ram_bytes"])
        self.assertNotIn("PRIVATE_TRAINER", output + json.dumps(report))
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        self.assertIn("output_dir_exists", self.invoke(*self.measure_args, measurement_runtime=runtime, expected=1))
        self.assertEqual(self.report(), report)

    def test_cli_preserves_completed_fits_when_interrupted(self):
        runtime = MeasurementRuntime(interrupt_second_fit, FixtureClock(), fixture_peak)
        self.invoke(*self.measure_args, measurement_runtime=runtime, expected=1)
        report = self.report()
        self.assertEqual(report["status"], "interrupted")
        self.assertFalse(report["within_budget"])
        self.assertEqual([item["status"] for item in report["fits"]], ["passed", "interrupted", "pending"])

    def test_cli_refuses_invalid_inputs_before_starting_any_fit(self):
        for path, reason in (
            (self.split / "split_manifest.json", "unsupported_or_incomplete"),
            (self.candidate / "pilot_manifest.json", "manifest_mismatch"),
            (self.candidate / "preprocessor.json", "COMPONENT_DIGEST_MISMATCH"),
        ):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                if path.name.endswith("_manifest.json"):
                    manifest = json.loads(original)
                    manifest["status"] = "incomplete"
                    path.write_text(json.dumps(manifest), encoding="utf-8")
                else:
                    path.write_bytes(original + b"\n")
                try:
                    output = self.output.with_name(path.stem + "-measurements")
                    result = self.invoke(*self.measure_args[:-1], output, expected=1)
                finally:
                    path.write_bytes(original)
                self.assertIn(reason, result)
                report = json.loads((output / "measurement.json").read_bytes())
                self.assertEqual(report["status"], "failed")
                self.assertEqual(report["reason"], reason)
                self.assertIsNone(report["candidate"])
                self.assertTrue(all(item["status"] == "pending" for item in report["fits"]))

    def test_cli_refuses_fitted_state_with_a_valid_file_digest(self):
        path = self.candidate / "preprocessor.json"
        artifact = json.loads(path.read_bytes())
        artifact["mean"][0] += 17
        payload = json.dumps(artifact).encode("utf-8")
        path.write_bytes(payload)
        self.pilot["shared"]["preprocessor"]["sha256"] = hashlib.sha256(payload).hexdigest()
        identity = json.dumps([self.pilot["candidate_id"], self.pilot["shared"]], sort_keys=True, separators=(",", ":"))
        self.pilot["artifact_id"] = hashlib.sha256(identity.encode("ascii")).hexdigest()
        (self.candidate / "pilot_manifest.json").write_text(json.dumps(self.pilot), encoding="utf-8")

        runtime = MeasurementRuntime(complete_fit, FixtureClock(), fixture_peak)
        result = self.invoke(*self.measure_args, measurement_runtime=runtime, expected=1)
        self.assertIn("fitted_state_mismatch", result)
        report = self.report()
        self.assertEqual(report["status"], "failed")
        self.assertFalse(report["within_budget"])
        first, *remaining = report["fits"]
        self.assertEqual(first["stage"], "candidate")
        self.assertEqual(first["preprocess_wall_seconds"], 1.25)
        self.assertIsNone(first["fit_wall_seconds"])
        self.assertTrue(all(item["status"] == "pending" for item in remaining))


class RealBaselineMeasurementTests(MeasurementCLITestCase):
    evidence_dir: Path | None = None

    def setUp(self):
        super().setUp()
        # Three disjoint whole groups per class let the split reserve both cohorts.
        # Six rows per group also give the default tree room to make a split.
        rows = [
            (f"GET /m45-fixture/{group}/{'x' * (class_index + 1)} HTTP/1.1", label)
            for class_index, label in enumerate(WAMM_LABEL_MAPPING)
            for group in ("amber", "cedar", "maple")
            for _ in range(6)
        ]
        self.prepare_fixture(rows, WAMM_LABEL_MAPPING, 54)
        self.input_files = {
            path: path.read_bytes()
            for directory in (self.handoff, self.split, self.candidate)
            for path in directory.iterdir()
        }

    def training_groups(self):
        membership = self.input_files[self.split / "group_membership.csv"].decode().splitlines()
        return {row["group_id"] for row in csv.DictReader(membership) if row["partition"] == "train"}

    def assert_real_run(self, report, output):
        self.assertEqual(report["method"]["mode"], "os_process_peak")
        self.assertEqual(report["method"]["clock"], "perf_counter")
        self.assertEqual(report["method"]["wall_time_unit"], "seconds")
        self.assertEqual(report["method"]["peak_ram_unit"], "bytes")
        self.assertEqual(report["method"]["scope"], "one_fresh_process_including_transform_and_native_threads")
        self.assertEqual(report["method"]["trainer_module"], "prism_ml.baseline_trainers")
        if platform.system() == "Windows":
            self.assertEqual(report["method"]["peak_ram"], "GetProcessMemoryInfo.PeakWorkingSetSize")
        else:
            self.assertTrue(report["method"]["peak_ram"].startswith("getrusage(RUSAGE_SELF).ru_maxrss"))

        self.assertEqual(report["candidate"], self.pilot)
        self.assertEqual(report["candidate"]["fitted_subset_id"], report["candidate"]["candidate_id"])
        split = json.loads(self.input_files[self.split / "split_manifest.json"])
        split_ids = {name: item["split_id"] for name, item in split["partitions"].items()}
        self.assertEqual(report["candidate"]["split_ids"], split_ids)
        self.assertEqual(report["candidate"]["split_run_id"], split["run_id"])
        self.assertEqual(len(set(split_ids.values())), 3)
        self.assertEqual([fit["model_id"] for fit in report["fits"]], ["logistic_regression", "decision_tree", "ann"])
        self.assertEqual(len({fit["worker_pid"] for fit in report["fits"]}), 3)
        for fit in report["fits"]:
            with self.subTest(model=fit["model_id"]):
                self.assertGreater(fit["worker_pid"], 0)
                self.assertNotEqual(fit["worker_pid"], os.getpid())
                self.assertEqual(fit["seed"], 116)
                self.assertEqual(fit["imbalance_treatment"], "unweighted")
                self.assertGreater(fit["preprocess_wall_seconds"], 0)
                self.assertGreater(fit["fit_wall_seconds"], 0)
                self.assertIs(type(fit["peak_ram_bytes"]), int)
                self.assertGreater(fit["peak_ram_bytes"], 0)
        self.assertEqual({path: path.read_bytes() for path in self.input_files}, self.input_files)
        self.assertNotIn("/m45-fixture/", output + json.dumps(report))

    def save_fixture_report(self, name):
        if self.evidence_dir is not None:
            (self.evidence_dir / name).write_bytes((self.output / "measurement.json").read_bytes())

    def test_cli_measures_all_three_real_trainers(self):
        output = self.invoke(*self.measure_args)
        report = self.report()
        self.assertEqual(report["status"], "complete")
        self.assertTrue(report["within_budget"])
        self.assert_real_run(report, output)

        candidate = report["candidate"]
        class_order = [class_id for class_id, _ in WAMM_LABEL_MAPPING.values()]
        self.assertEqual(candidate["class_order"], class_order)
        self.assertEqual(candidate["class_rows"], dict.fromkeys(class_order, 6))
        self.assertEqual(candidate["rows"], 54)
        self.assertEqual(candidate["feature_dimension"], len(FEATURE_NAMES))
        membership = csv.DictReader(self.input_files[self.candidate / "candidate_groups.csv"].decode().splitlines())
        self.assertEqual({row["group_id"] for row in membership}, self.training_groups())

        logistic, tree, ann = report["fits"]
        self.assertEqual([fit["status"] for fit in report["fits"]], ["passed"] * 3)
        self.assertEqual(logistic["settings"], {
            "optimizer": "gradient_descent", "epochs": 100, "learning_rate": 0.1, "l2": 0.01,
        })
        self.assertEqual(tree["settings"], {
            "criterion": "entropy", "max_depth": 8, "min_samples_split": 10, "min_samples_leaf": 5,
        })
        self.assertEqual(ann["settings"], {
            "hidden_units": 32, "hidden_activation": "relu", "optimizer": "adam",
            "epochs": 30, "batch_size": 256, "learning_rate": 0.001, "l2": 0.0,
        })
        self.invoke("verify-split", *self.inputs)
        self.save_fixture_report("complete.json")

    def test_cli_measures_one_sequential_fit_per_model_on_the_shared_input(self):
        groups = self.training_groups()
        rows = list(map(json.loads, self.input_files[self.handoff / "grouped_rows.jsonl"].splitlines()))
        preprocessor = json.loads(self.input_files[self.candidate / "preprocessor.json"])
        length = preprocessor["feature_names"].index("log_request_length")
        # Each row carries its log-scaled length, standardized with the saved mean and std.
        standardized_lengths = np.array([
            (np.log1p(len(row["request_text"].replace("\r\n", "\n"))) - preprocessor["mean"][length])
            / preprocessor["std"][length]
            for row in rows if row["group_id"] in groups
        ])
        fit = FixtureFit(
            self.output, self.pilot["candidate_id"], self.pilot["artifact_id"],
            tuple(row["row_id"] for row in rows if row["group_id"] in groups),
            tuple(preprocessor["feature_names"]), tuple(class_id for class_id, _ in WAMM_LABEL_MAPPING.values()),
            tuple(standardized_lengths),
        )
        self.invoke(*self.measure_args, measurement_runtime=MeasurementRuntime(fit, FixtureClock(), fixture_peak))

        report = self.report()
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["method"]["mode"], "controlled_fixture")
        self.assertEqual(report["candidate"], self.pilot)
        self.assertEqual([item["fit_wall_seconds"] for item in report["fits"]], [2.75] * 3)
        self.assertEqual([item["preprocess_wall_seconds"] for item in report["fits"]], [1.25] * 3)
        self.assertEqual([item["peak_ram_bytes"] for item in report["fits"]], [100_000_000, 200_000_000, 300_000_000])
        hashes = [(self.output / f"{baseline.model_id}.sha256").read_text(encoding="ascii") for baseline in BASELINES]
        self.assertEqual(len(set(hashes)), 1)
        self.assertNotIn(fit.row_ids[0], json.dumps(report))

    def test_cli_preserves_a_real_trainer_failure(self):
        logistic, tree, ann = BASELINES
        invalid_tree = replace(tree, settings={**tree.settings, "max_depth": -1})
        # Pass the invalid recipe to the real spawned adapter and keep the OS measurements enabled.
        with patch("prism_ml.measure_baselines.BASELINES", (logistic, invalid_tree, ann)):
            output = self.invoke(*self.measure_args, expected=1)

        report = self.report()
        self.assertEqual(report["status"], "ineligible")
        self.assertFalse(report["within_budget"])
        self.assertEqual(report["reason"], "one_or_more_fits_ineligible")
        self.assertEqual([fit["status"] for fit in report["fits"]], ["passed", "failed", "passed"])
        failure = report["fits"][1]
        self.assertEqual(failure["settings"]["max_depth"], -1)
        self.assertEqual((failure["stage"], failure["reason"]), ("fit", "fit_failed"))
        self.assertIn("[fit] decision_tree: fit_failed", output)
        self.assert_real_run(report, output)
        self.invoke("verify-split", *self.inputs)
        self.save_fixture_report("ineligible.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Replay M4.5 and retain the two real measurement reports.")
    parser.add_argument("--output-dir", type=Path, required=True, help="Fresh directory for aggregate fixture reports.")
    args = parser.parse_args()
    try:
        args.output_dir.mkdir(parents=True)
    except FileExistsError:
        parser.error("--output-dir must be a fresh directory")
    RealBaselineMeasurementTests.evidence_dir = args.output_dir
    unittest.main(argv=[parser.prog], defaultTest="RealBaselineMeasurementTests", verbosity=2)
