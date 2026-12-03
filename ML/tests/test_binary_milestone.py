"""Binary target preparation through the offline milestone command."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from core.features import FEATURE_NAMES
from prism_ml.__main__ import main
from prism_ml.binary_milestone import load_binary_inputs
from prism_ml.data_prep.wamm import SourceSpec, compute_archive_hashes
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

    def invoke(self, *args, expected=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = main(tuple(map(str, args)), source=self.source)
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
                lengths[partition_by_group[row["group_id"]]] = len(row["request_text"])
        length_feature = FEATURE_NAMES.index("request_length")
        # Train has one group of repeated requests, so the saved length std is 1.
        np.testing.assert_array_equal(inputs.train.features[:, length_feature], np.zeros(5))
        np.testing.assert_array_equal(inputs.validation.features[:, length_feature],
                                      np.full(5, lengths["validation"] - lengths["train"]))

    def assert_rejected(self, reason, output):
        stdout, stderr = self.invoke("binary-milestone", *self.inputs, "--output-dir", output, expected=1)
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
        self.assert_rejected("[pilot] COMPONENT_DIGEST_MISMATCH", failed)
        self.assertFalse(failed.exists())
        self.assertEqual(completed.read_bytes(), before)

    def test_rejects_preprocessor_with_mismatched_fitted_state_after_digest_check(self):
        preprocessor = self.pilot / "preprocessor.json"
        fitted = json.loads(preprocessor.read_bytes())
        fitted["mean"][FEATURE_NAMES.index("request_length")] += 1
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
