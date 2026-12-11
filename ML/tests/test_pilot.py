"""Training pilot publication and reuse through the offline CLI."""

from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from core.bundle_loader import load_bundle
from core.features import FEATURE_NAMES
from prism_ml.__main__ import main
from prism_ml.data_prep.wamm import SourceSpec, compute_archive_hashes
from tests.test_prepare import _build_sqlite_xz


def files(directory):
    return {path.name: path.read_bytes() for path in directory.iterdir()}


class PilotTests(unittest.TestCase):
    def invoke(self, *args, expected=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                result = main(tuple(map(str, args)), source=self.source)
            except SystemExit as exc:
                result = exc.code
        self.assertEqual(result, expected, stderr.getvalue())
        return stderr.getvalue()

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.handoff = self.root / "handoff"
        self.split = self.root / "split"
        self.inputs = ("--handoff-dir", self.handoff, "--split-dir", self.split)
        mapping = {label: (label.lower(), label) for label in ("Normal", "Zebra", "Alpha")}
        groups = [
            (f"GET /train/{1 + index * 11:d}/{label} HTTP/1.1", label, 14)
            for index, label in enumerate(mapping)
        ]
        groups.extend(
            (f"GET /held/{side}/{label}/{'x' * 500} HTTP/1.1", label, 3)
            for label in mapping for side in ("a", "b")
        )
        groups.extend((request, "Normal", 1) for request in ("partial blue", "partial gold"))
        rows = [(request, label) for request, label, count in groups for _ in range(count)]
        self.prepare("inert", mapping, rows, self.handoff, self.split)

    def prepare(self, name, mapping, rows, handoff, split):
        archive = _build_sqlite_xz(self.root / f"{name}.db.xz", [("combined_data", "col1", "col2", rows)])
        self.source = SourceSpec(name, compute_archive_hashes(archive).git_blob_sha1, mapping)
        self.invoke("prepare", "--archive", archive, "--output-dir", handoff)
        self.invoke("split", "--handoff-dir", handoff, "--output-dir", split)

    def test_cli_publishes_repeatable_train_only_artifacts_that_b2_loads(self):
        before = files(self.split)
        pilot, replay = self.root / "pilot", self.root / "replay"
        for output in (pilot, replay):
            self.invoke("pilot", *self.inputs, "--output-dir", output, "--target-rows", 43)
        self.assertEqual(files(pilot), files(replay))
        self.assertEqual(files(self.split), before)

        evidence = json.loads((pilot / "pilot_manifest.json").read_bytes())
        membership = (pilot / "candidate_groups.csv").read_bytes()
        groups = {entry["group_id"]: int(entry["rows"]) for entry in csv.DictReader(membership.decode().splitlines())}
        split_rows = csv.DictReader(before["group_membership.csv"].decode().splitlines())
        partitions = {entry["group_id"]: entry["partition"] for entry in split_rows}
        source_rows = [json.loads(line) for line in (self.handoff / "grouped_rows.jsonl").read_bytes().splitlines()]
        chosen = [row for row in source_rows if row["group_id"] in groups]
        held_out = [row for row in source_rows if partitions[row["group_id"]] != "train"]
        self.assertTrue(all(partitions[group] == "train" for group in groups))
        self.assertEqual(groups, Counter(row["group_id"] for row in chosen))
        self.assertEqual(evidence["class_rows"], Counter(row["class_id"] for row in chosen))
        self.assertEqual(set(evidence["class_rows"]), {"normal", "zebra", "alpha"})
        self.assertEqual(evidence["rows"], len(chosen))
        self.assertEqual(evidence["target_rows"], 43)
        self.assertEqual(evidence["budget_status"], "pending_qualification")
        self.assertEqual(evidence["membership"]["sha256"], hashlib.sha256(membership).hexdigest())
        self.assertNotIn(b"/train/", membership)

        bundle_manifest = {
            "bundle_schema_version": 1,
            "bundle_id": "pilot-shared-fixture",
            "dataset_revision": "inert",
            "split_ids": evidence["split_ids"],
            "feature_schema_version": evidence["feature_schema_version"],
            "label_schema_version": evidence["label_schema_version"],
            "shared": evidence["shared"],
            "models": {},
        }
        b2 = self.root / "b2"
        b2.mkdir()
        for ref in evidence["shared"].values():
            (b2 / ref["path"]).write_bytes((pilot / ref["path"]).read_bytes())
        (b2 / "manifest.json").write_text(json.dumps(bundle_manifest), encoding="utf-8")
        bundle = load_bundle(b2)
        self.assertIsNone(bundle.shared_reason)
        self.assertIsNotNone(bundle.label_map)
        self.assertIsNotNone(bundle.preprocessor)
        self.assertEqual(bundle.label_map.to_dict(), json.loads((self.handoff / "labels.json").read_bytes()))
        self.assertEqual([entry.class_id for entry in bundle.label_map.classes], ["normal", "alpha", "zebra"])
        self.assertEqual(evidence["class_order"], ["normal", "alpha", "zebra"])
        self.assertEqual(bundle.preprocessor.feature_names, FEATURE_NAMES)
        self.assertEqual(len(FEATURE_NAMES), evidence["feature_dimension"])
        lengths = [float(np.log1p(len(row["request_text"].replace("\r\n", "\n")))) for row in chosen]
        held_lengths = [float(np.log1p(len(row["request_text"].replace("\r\n", "\n")))) for row in held_out]
        self.assertGreater(np.mean(held_lengths), np.log1p(400))
        length_index = FEATURE_NAMES.index("log_request_length")
        self.assertAlmostEqual(bundle.preprocessor.mean[length_index], np.mean(lengths))
        self.assertAlmostEqual(bundle.preprocessor.std[length_index], np.std(lengths) or 1.0)
        self.assertNotAlmostEqual(bundle.preprocessor.mean[length_index], np.mean(lengths + held_lengths))
        requests = ["GET /health HTTP/1.1\r\nHost: example.test\r\n\r\n", "partial request"]
        vectors = bundle.preprocessor.transform(requests)
        self.assertEqual(vectors.shape, (2, len(FEATURE_NAMES)))
        self.assertTrue(np.isfinite(vectors).all())
        for vector, request in zip(vectors, requests):
            np.testing.assert_array_equal(vector, bundle.preprocessor.transform_one(request))

    def test_cli_resizes_candidates_and_rejects_tampering_without_replacing_exports(self):
        split_before = files(self.split)
        small, large = self.root / "small", self.root / "large"
        for target, output in ((1, small), (100, large)):
            self.invoke("pilot", *self.inputs, "--output-dir", output, "--target-rows", target)
            self.invoke("verify-pilot", *self.inputs, "--pilot-dir", output)
        small_before, large_before = files(small), files(large)
        small_evidence = json.loads(small_before["pilot_manifest.json"])
        large_evidence = json.loads(large_before["pilot_manifest.json"])
        self.assertNotEqual(small_evidence["candidate_id"], large_evidence["candidate_id"])
        self.assertNotEqual(small_evidence["artifact_id"], large_evidence["artifact_id"])
        self.assertEqual(small_evidence["fitted_subset_id"], small_evidence["candidate_id"])
        self.assertEqual(small_evidence["split_ids"], large_evidence["split_ids"])
        self.assertEqual(small_evidence["deviation_reason"], "class_coverage")
        self.assertEqual(large_evidence["deviation_reason"], "training_capacity")
        self.assertEqual(small_evidence["row_deviation"], small_evidence["rows"] - 1)
        self.assertEqual(set(small_evidence["class_rows"]), {"normal", "alpha", "zebra"})
        self.assertEqual(files(self.split), split_before)

        self.assertIn("output_dir_exists", self.invoke("pilot", *self.inputs, "--output-dir", large, expected=1))
        self.assertEqual(files(large), large_before)
        for filename in ("candidate_groups.csv", "preprocessor.json", "labels.json"):
            with self.subTest(filename=filename):
                (small / filename).write_bytes(small_before[filename] + b"\n")
                self.assertIn("COMPONENT_DIGEST_MISMATCH", self.invoke(
                    "verify-pilot", *self.inputs, "--pilot-dir", small, expected=1
                ))
                (small / filename).write_bytes(small_before[filename])

        def replace_preprocessor(payload):
            (small / "preprocessor.json").write_bytes(payload)
            evidence = json.loads(small_before["pilot_manifest.json"])
            evidence["shared"]["preprocessor"]["sha256"] = hashlib.sha256(payload).hexdigest()
            identity = json.dumps([evidence["candidate_id"], evidence["shared"]], sort_keys=True, separators=(",", ":"))
            evidence["artifact_id"] = hashlib.sha256(identity.encode("ascii")).hexdigest()
            (small / "pilot_manifest.json").write_text(json.dumps(evidence), encoding="utf-8")

        replace_preprocessor(large_before["preprocessor.json"])
        self.assertIn("fitted_state_mismatch", self.invoke("verify-pilot", *self.inputs, "--pilot-dir", small, expected=1))
        malformed = json.loads(small_before["preprocessor.json"])
        malformed["mean"][0] = 10**400
        replace_preprocessor(json.dumps(malformed).encode("utf-8"))
        self.assertIn("SHARED_ARTIFACT_INVALID", self.invoke("verify-pilot", *self.inputs, "--pilot-dir", small, expected=1))
        for filename in ("preprocessor.json", "pilot_manifest.json"):
            (small / filename).write_bytes(small_before[filename])

        split_manifest = self.split / "split_manifest.json"
        manifest = json.loads(split_before[split_manifest.name])
        manifest["partitions"]["train"]["split_id"] = "unverified"
        split_manifest.write_text(json.dumps(manifest), encoding="utf-8")
        failed = self.root / "failed"
        self.assertIn("split_manifest_mismatch", self.invoke("pilot", *self.inputs, "--output-dir", failed, expected=1))
        self.assertFalse(failed.exists())
        self.assertEqual(files(small), small_before)
        self.assertEqual(files(large), large_before)

    def test_cli_can_reach_resized_targets_with_uneven_and_mixed_groups(self):
        mapping = {label: (label.lower(), label) for label in ("Normal", "Fixture")}
        groups = {
            "small": ["Normal"] * 3,
            "mixed": ["Normal", "Fixture", "Fixture", "Fixture"],
            "medium": ["Normal"] * 12,
            "large": ["Normal"] * 19,
            "normal-hold-a": ["Normal"] * 7,
            "normal-hold-b": ["Normal"] * 7,
            "fixture-hold-a": ["Fixture"],
            "fixture-hold-b": ["Fixture"],
        }
        rows = [(f"GET /inert/{path} HTTP/1.1", label) for path, labels in groups.items() for label in labels]
        handoff, split = self.root / "uneven-handoff", self.root / "uneven-split"
        self.prepare("uneven", mapping, rows, handoff, split)
        for target, class_rows in ((4, {"normal": 1, "fixture": 3}), (23, {"normal": 20, "fixture": 3})):
            with self.subTest(target=target):
                output = self.root / f"candidate-{target}"
                self.invoke("pilot", "--handoff-dir", handoff, "--split-dir", split,
                            "--output-dir", output, "--target-rows", target)
                evidence = json.loads((output / "pilot_manifest.json").read_bytes())
                self.assertEqual(evidence["rows"], target)
                self.assertEqual(evidence["class_rows"], class_rows)
                self.assertIsNone(evidence["deviation_reason"])
