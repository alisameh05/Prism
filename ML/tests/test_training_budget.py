"""Qualify and reuse training subsets through the offline CLI."""

from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from prism_ml.__main__ import main
from prism_ml.baseline_jobs import MeasurementRuntime
from prism_ml.data_prep.wamm import SourceSpec, compute_archive_hashes
from prism_ml.training_budget import verify_selected_subset
from tests.test_prepare import _build_sqlite_xz


class FixtureJobs:
    def __init__(self, outcomes):
        self.outcomes = outcomes
        self.readings = iter((0.0, 1.0, 2.0))
        self.seconds = 1800.0
        self.peak = 4_294_967_296

    def clock(self):
        return next(self.readings, 2.0 + self.seconds)

    def fit(self, inputs, baseline):
        self.seconds, self.peak = self.outcomes.get(
            (len(inputs.row_ids), baseline.model_id), (1800.0, 4_294_967_296),
        )
        if self.seconds == "fail":
            self.seconds = 1.0
            raise RuntimeError("ignored trainer diagnostic")
        if self.seconds == "interrupt":
            self.seconds = 1.0
            raise KeyboardInterrupt

    def memory(self, baseline):
        return self.peak


class TrainingBudgetTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.handoff = self.root / "handoff"
        self.split = self.root / "split"
        self.pilot = self.root / "pilot"
        self.output = self.root / "budget"
        mapping = {label: (label.lower(), label) for label in ("Normal", "Fixture")}
        rows = [
            (f"GET /{label}/{name}/{'x' * count} HTTP/1.1", label)
            for label in mapping
            for name, count in (("amber", 14), ("blue", 9), ("copper", 6), ("gold", 3), ("lime", 2), ("pink", 1))
            for _ in range(count)
        ]
        archive = _build_sqlite_xz(self.root / "inert.db.xz", [("combined_data", "col1", "col2", rows)])
        self.source = SourceSpec("inert", compute_archive_hashes(archive).git_blob_sha1, mapping)
        self.invoke("prepare", "--archive", archive, "--output-dir", self.handoff)
        self.invoke("split", "--handoff-dir", self.handoff, "--output-dir", self.split)
        self.inputs = ("--handoff-dir", self.handoff, "--split-dir", self.split, "--pilot-dir", self.pilot)
        self.invoke("pilot", *self.inputs[:4], "--target-rows", 12, "--output-dir", self.pilot)

    def invoke(self, *args, expected=0, runtime=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                code = main(tuple(map(str, args)), source=self.source, measurement_runtime=runtime)
            except SystemExit as exc:
                code = exc.code
        self.assertEqual(code, expected, stderr.getvalue())
        return stdout.getvalue() + stderr.getvalue()

    def qualify(self, outcomes=None, *, expected=0, output=None):
        fixture = FixtureJobs(outcomes or {})
        self.runtime = MeasurementRuntime(fixture.fit, fixture.clock, fixture.memory)
        output = output or self.output
        self.invoke("training-budget", *self.inputs, "--output-dir", output, expected=expected, runtime=self.runtime)
        return json.loads((output / "training_budget_log.json").read_bytes())

    def verify(self, *, expected=0, allow_fixture=True):
        runtime = self.runtime if allow_fixture else None
        return self.invoke("verify-selected-subset", *self.inputs, "--budget-dir", self.output, expected=expected, runtime=runtime)

    def test_cli_grows_from_pilot_and_hands_off_full_train_with_inclusive_limits(self):
        log = self.qualify()
        self.assertEqual(log["status"], "qualified")
        self.assertEqual(log["method"]["mode"], "controlled_fixture")
        self.assertEqual(log["stop_reason"], "training_capacity_reached")
        attempts = log["attempts"]
        self.assertEqual([attempt["stage"] for attempt in attempts], ["pilot", "grow", "grow"])
        self.assertEqual([(a["target_rows"], a["actual_rows"]) for a in attempts], [(12, 12), (24, 26), (48, 49)])
        split = json.loads((self.split / "split_manifest.json").read_bytes())
        self.assertEqual(log["selected"]["actual_rows"], split["partitions"]["train"]["rows"])
        self.assertNotEqual(log["selected"]["candidate_id"], log["pilot"]["candidate_id"])
        for attempt in attempts:
            self.assertEqual(attempt["candidate"]["split_ids"], log["split_ids"])
            self.assertEqual(set(attempt["candidate"]["class_rows"]), {"normal", "fixture"})
            self.assertEqual([fit["status"] for fit in attempt["fits"]], ["passed"] * 3)
            self.assertEqual([fit["fit_wall_seconds"] for fit in attempt["fits"]], [1800.0] * 3)
            self.assertEqual([fit["peak_ram_bytes"] for fit in attempt["fits"]], [4_294_967_296] * 3)
        self.assertIn(log["selected"]["candidate_id"], self.verify())
        self.assertIn("fixture_measurement", self.verify(expected=1, allow_fixture=False))

        selected = verify_selected_subset(
            self.split, self.handoff, self.pilot, self.output, source=self.source, allow_controlled_fixture=True,
        )
        rows = selected.candidate.read_rows()
        selected_dir = self.output / "selected"
        with (self.split / "group_membership.csv").open() as stream:
            partitions = {entry["group_id"]: entry["partition"] for entry in csv.DictReader(stream)}
        with (selected_dir / "candidate_groups.csv").open() as stream:
            groups = {entry["group_id"]: int(entry["rows"]) for entry in csv.DictReader(stream)}
        self.assertEqual(set(groups), {group for group, partition in partitions.items() if partition == "train"})
        source_rows = [json.loads(line) for line in (self.handoff / "grouped_rows.jsonl").read_bytes().splitlines()]
        chosen = [row for row in source_rows if row["group_id"] in groups]
        self.assertEqual(Counter(row["group_id"] for row in chosen), groups)
        self.assertEqual(rows.row_ids, tuple(row["row_id"] for row in chosen))
        preprocessor = selected.candidate.pilot.preprocessor
        self.assertAlmostEqual(
            preprocessor.mean[preprocessor.feature_names.index("log_request_length")],
            sum(np.log1p(len(text.replace("\r\n", "\n"))) for text in rows.request_texts) / len(rows.request_texts),
        )
        self.assertEqual(selected.handoff["authoritative_preprocessor"], attempts[-1]["candidate"]["shared"]["preprocessor"])

    def test_cli_reduces_after_only_one_model_exceeds_fit_time(self):
        log = self.qualify({(12, "ann"): (1800.25, 4_294_967_296)})
        self.assertEqual(log["stop_reason"], "smaller_candidate_passed")
        pilot, smaller = log["attempts"]
        self.assertEqual([fit["status"] for fit in pilot["fits"]], ["passed", "passed", "limit_exceeded"])
        self.assertEqual((smaller["target_rows"], smaller["actual_rows"]), (6, 3))
        self.assertEqual(log["selected"], {"attempt": 2, "actual_rows": 3, "candidate_id": smaller["candidate_id"]})
        self.assertEqual(smaller["candidate"]["split_ids"], log["pilot"]["split_ids"])
        self.verify()

    def test_cli_reduces_for_a_known_time_overage_with_missing_peak(self):
        log = self.qualify({(12, "ann"): (1800.25, None)})
        self.assertEqual(log["attempts"][0]["fits"][-1]["reason"], "missing_measurement")
        self.assertEqual(log["selected"]["actual_rows"], 3)

    def test_cli_keeps_largest_pass_when_the_final_growth_exceeds_only_memory(self):
        log = self.qualify({(49, "decision_tree"): (1800.0, 4_294_967_297)})
        self.assertEqual(log["stop_reason"], "growth_candidate_ineligible")
        larger = log["attempts"][-1]
        self.assertEqual([fit["status"] for fit in larger["fits"]], ["passed", "limit_exceeded", "passed"])
        self.assertEqual(log["selected"]["actual_rows"], 26)
        self.verify()

    def test_cli_keeps_pilot_when_growth_fails_or_is_interrupted(self):
        for failure, fit_status, stop in (
            ("fail", "failed", "growth_candidate_ineligible"), ("interrupt", "interrupted", "interrupted"),
        ):
            with self.subTest(failure=failure):
                output = self.root / failure
                log = self.qualify({(26, "decision_tree"): (failure, 50)}, output=output)
                self.assertEqual(log["stop_reason"], stop)
                self.assertEqual(log["attempts"][1]["fits"][1]["status"], fit_status)
                self.assertEqual(log["selected"]["candidate_id"], log["pilot"]["candidate_id"])
                self.invoke("verify-selected-subset", *self.inputs, "--budget-dir", output, runtime=self.runtime)

    def test_cli_records_missing_peaks_and_a_budget_with_no_passing_candidate(self):
        log = self.qualify({(12, "ann"): (1800.0, None)}, expected=1)
        self.assertEqual(log["status"], "unqualified")
        self.assertIsNone(log["selected"])
        self.assertEqual(log["pilot_verification"], "verified")
        self.assertEqual(log["attempts"][0]["fits"][-1]["reason"], "missing_measurement")
        self.assertEqual(len(log["attempts"]), 1)
        self.assertIn("unqualified_budget", self.verify(expected=1))
        self.assertFalse((self.output / "selected").exists())

        output = self.root / "too-large"
        log = self.qualify({(size, "ann"): (1800.5, 90) for size in (12, 3)}, output=output, expected=1)
        self.assertEqual(log["status"], "unqualified")
        self.assertEqual(log["stop_reason"], "reduction_targets_exhausted")
        self.assertEqual([a["status"] for a in log["attempts"]], ["ineligible", "ineligible", "skipped", "skipped"])
        self.assertEqual([a["reason"] for a in log["attempts"][-2:]], ["candidate_already_measured"] * 2)

    def test_cli_preserves_frozen_inputs_on_retries_and_rejects_mismatched_handoffs(self):
        before = {path: path.read_bytes() for directory in (self.handoff, self.split, self.pilot) for path in directory.iterdir()}
        self.qualify({(12, "ann"): (1800.0, None)}, expected=1)
        before.update({path: path.read_bytes() for path in self.output.rglob("*") if path.is_file()})
        refused = self.invoke("training-budget", *self.inputs, "--output-dir", self.output, expected=1)
        self.assertIn("output_dir_exists", refused)
        self.output = self.root / "retry"
        self.qualify({(26, "decision_tree"): (1800.0, 4_294_967_297)})
        self.verify()
        self.assertEqual({path: path.read_bytes() for path in before}, before)

        wrong_pilot = self.root / "wrong-pilot"
        self.invoke("pilot", *self.inputs[:4], "--target-rows", 3, "--output-dir", wrong_pilot)
        mismatch = self.invoke(
            "verify-selected-subset", *self.inputs[:-1], wrong_pilot, "--budget-dir", self.output, expected=1,
            runtime=self.runtime,
        )
        self.assertIn("invalid_selected_subset", mismatch)

        selection_dir = self.output / "selected"
        for path, suffix, reason in (
            (selection_dir / "candidate_groups.csv", b"\n", "COMPONENT_DIGEST_MISMATCH"),
            (selection_dir / "preprocessor.json", b"\n", "COMPONENT_DIGEST_MISMATCH"),
            (selection_dir / "labels.json", b"\n", "COMPONENT_DIGEST_MISMATCH"),
            (self.output / "training_budget_log.json", b"{}", "invalid_selected_subset"),
        ):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                try:
                    path.write_bytes(original + suffix)
                    self.assertIn(reason, self.verify(expected=1))
                finally:
                    path.write_bytes(original)
        self.verify()
