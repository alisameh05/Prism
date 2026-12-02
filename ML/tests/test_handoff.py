"""Reader and publication tests using an inert compressed archive."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import tempfile
from threading import Barrier
import unittest

from prism_ml.data_prep.handoff import verify_handoff
from prism_ml.data_prep.prepare import _publish, prepare
from prism_ml.data_prep.wamm import PreparationError, SourceSpec, compute_archive_hashes
from tests.test_prepare import _build_sqlite_xz


class HandoffTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        mapping = {"Normal": ("normal", "Normal"), "Fixture": ("fixture", "Fixture")}
        rows = [
            (f"GET /lesson/{class_index}/{i} HTTP/1.1", label)
            for class_index, label in enumerate(mapping) for i in range(3)
        ]
        archive = _build_sqlite_xz(self.root / "inert.db.xz", [("combined_data", "col1", "col2", rows)])
        self.source = SourceSpec("fixture", compute_archive_hashes(archive).git_blob_sha1, mapping)
        self.directory = self.root / "output"
        prepare(archive, self.directory, source=self.source)
        self.manifest_path = self.directory / "handoff.json"

    def read(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def write(self, path, data):
        path.write_text(json.dumps(data), encoding="utf-8")

    def assertFailure(self, reason):
        with self.assertRaises(PreparationError) as caught:
            verify_handoff(self.directory, source=self.source)
        self.assertEqual(caught.exception.reason, reason)

    def test_every_digest_and_cleaned_only_rejection(self):
        manifest = self.read(self.manifest_path)
        for name, entry in manifest["artifacts"].items():
            self.assertEqual(entry["path"], name)
            self.assertEqual(entry["sha256"], hashlib.sha256((self.directory / name).read_bytes()).hexdigest())
        self.assertEqual(verify_handoff(self.directory, source=self.source).retained_rows, 6)
        self.manifest_path.unlink()
        self.assertFailure("missing_or_unsafe_artifact")

    def test_modified_and_missing_artifact(self):
        grouped = self.directory / "grouped_rows.jsonl"
        grouped.write_text("inert tampering\n", encoding="utf-8")
        self.assertFailure("digest_mismatch")
        grouped.unlink()
        self.assertFailure("missing_or_unsafe_artifact")

    def test_bad_version_status_and_paths(self):
        original = self.read(self.manifest_path)
        for key, value in (("handoff_version", True), ("status", "failed"), ("grouping_rule_version", "unknown")):
            self.write(self.manifest_path, {**original, key: value})
            self.assertFailure("unsupported_or_incomplete")
        for path in ("../grouped_rows.jsonl", self.root.as_posix(), r"..\grouped_rows.jsonl"):
            original["artifacts"]["grouped_rows.jsonl"]["path"] = path
            self.write(self.manifest_path, original)
            self.assertFailure("missing_or_unsafe_artifact")

    def test_digests_alone_cannot_override_source_or_class_gate(self):
        original = self.read(self.manifest_path)
        with self.assertRaises(PreparationError) as caught:
            verify_handoff(self.directory, source=replace(self.source, revision="another"))
        self.assertEqual(caught.exception.reason, "source_identity_mismatch")
        self.write(self.manifest_path, {**original, "source_identity": {}})
        self.assertFailure("source_identity_mismatch")
        report_path = self.directory / "cleaning_report.json"
        report = self.read(report_path)
        report["grouping"]["groups_per_class"]["fixture"] = 2
        self.write(report_path, report)
        original["artifacts"]["cleaning_report.json"]["sha256"] = hashlib.sha256(report_path.read_bytes()).hexdigest()
        self.write(self.manifest_path, original)
        self.assertFailure("insufficient_groups")


class PublicationTests(unittest.TestCase):
    def test_racing_publications_leave_one_intact_result(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            destination = root / "out"
            barrier = Barrier(2)

            def publish(label):
                staged = root / label
                staged.mkdir()
                (staged / label).touch()
                barrier.wait(timeout=5)
                try:
                    _publish(staged, destination)
                except PreparationError as exc:
                    return exc.reason
                return label

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(publish, ("first", "second")))
            self.assertIn("output_dir_exists", results)
            winner = next(result for result in results if result != "output_dir_exists")
            self.assertEqual([path.name for path in destination.iterdir()], [winner])
