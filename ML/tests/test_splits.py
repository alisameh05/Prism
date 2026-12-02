"""Frozen split publication and reuse through the offline CLI."""

from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import csv
import hashlib
import io
from itertools import combinations
import json
from pathlib import Path
import tempfile
import unittest

from prism_ml.__main__ import main
from prism_ml.data_prep.wamm import SourceSpec, compute_archive_hashes
from tests.test_prepare import _build_sqlite_xz


class SplitTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def balanced_fixture(self, name="balanced", sizes=(14, 3, 3)):
        mapping = {"Normal": ("normal", "Normal"), "Fixture": ("fixture", "Fixture")}
        return self.fixture(name, mapping, [[label] * size for label in mapping for size in sizes])

    def fixture(self, name, mapping, groups):
        rows = [
            (f"GET /inert/{index} HTTP/1.1", label)
            for index, group in enumerate(groups)
            for label in group
        ]
        archive = _build_sqlite_xz(
            self.root / f"{name}.db.xz", [("combined_data", "col1", "col2", rows)]
        )
        source = SourceSpec("fixture", compute_archive_hashes(archive).git_blob_sha1, mapping)
        handoff = self.root / name
        self.run_cli(source, "prepare", "--archive", archive, "--output-dir", handoff)
        return handoff, source

    def run_cli(self, source, *args, expected=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                result = main(tuple(map(str, args)), source=source)
            except SystemExit as exc:
                result = exc.code
        self.assertEqual(result, expected, stderr.getvalue())
        return stderr.getvalue()

    def test_cli_freezes_exact_balance_and_replays_identical_artifacts(self):
        handoff, source = self.balanced_fixture()
        first, replay = self.root / "first", self.root / "replay"
        for output in (first, replay):
            self.run_cli(source, "split", "--handoff-dir", handoff, "--output-dir", output)
        self.assertEqual({p.name: p.read_bytes() for p in first.iterdir()},
                         {p.name: p.read_bytes() for p in replay.iterdir()})
        manifest = json.loads((first / "split_manifest.json").read_bytes())
        self.assertEqual(manifest["status"], "complete")
        self.assertEqual(manifest["retained_rows"], 40)
        self.assertEqual(len({entry["split_id"] for entry in manifest["partitions"].values()}), 3)
        for name, rows in (("train", 28), ("validation", 6), ("test", 6)):
            partition = manifest["partitions"][name]
            self.assertEqual(partition["rows"], rows)
            self.assertEqual(partition["actual_proportion"], partition["target_proportion"])
            self.assertEqual(partition["class_rows"], {"normal": rows // 2, "fixture": rows // 2})

        different = self.root / "different-seed"
        self.run_cli(source, "split", "--handoff-dir", handoff, "--output-dir", different, "--seed", 42)
        reseeded = json.loads((different / "split_manifest.json").read_bytes())
        self.assertEqual(reseeded["seed"], 42)
        self.assertNotEqual(reseeded["run_id"], manifest["run_id"])
        changed_handoff, changed_source = self.balanced_fixture("changed", sizes=(15, 3, 3))
        changed = self.root / "different-handoff"
        self.run_cli(changed_source, "split", "--handoff-dir", changed_handoff, "--output-dir", changed)
        changed_manifest = json.loads((changed / "split_manifest.json").read_bytes())
        self.assertNotEqual(changed_manifest["run_id"], manifest["run_id"])
        self.assertIn("split_input_mismatch", self.run_cli(
            changed_source, "verify-split", "--handoff-dir", changed_handoff, "--split-dir", first, expected=1
        ))

    def test_uneven_mixed_and_rare_classes_remain_exhaustive_and_disjoint(self):
        mapping = {"Normal": ("normal", "Normal"), "Rare": ("rare", "Rare")}
        handoff, source = self.fixture("mixed", mapping, [
            ["Normal"] * 23 + ["Rare"], ["Normal"] * 4, ["Normal"] * 2, ["Rare"], ["Rare"],
        ])
        output = self.root / "mixed-split"
        self.run_cli(source, "split", "--handoff-dir", handoff, "--output-dir", output)
        self.run_cli(source, "verify-split", "--handoff-dir", handoff, "--split-dir", output)
        manifest = json.loads((output / "split_manifest.json").read_bytes())
        membership = output / "group_membership.csv"
        self.assertEqual(manifest["membership"]["sha256"], hashlib.sha256(membership.read_bytes()).hexdigest())
        with membership.open(encoding="ascii", newline="") as stream:
            groups = {name: set() for name in ("train", "validation", "test")}
            for entry in csv.DictReader(stream):
                groups[entry["partition"]].add(entry["group_id"])
        for left, right in combinations(groups.values(), 2):
            self.assertFalse(left & right)

        with (handoff / "grouped_rows.jsonl").open(encoding="utf-8") as stream:
            rows = [json.loads(line) for line in stream]
        self.assertEqual(set.union(*groups.values()), {row["group_id"] for row in rows})
        reconciled = set()
        for name, member_groups in groups.items():
            assigned = [row for row in rows if row["group_id"] in member_groups]
            ids = {row["row_id"] for row in assigned}
            self.assertFalse(reconciled & ids)
            reconciled.update(ids)
            counts = Counter(row["class_id"] for row in assigned)
            self.assertEqual(set(counts), {"normal", "rare"})
            self.assertEqual(counts["rare"], 1)
            self.assertEqual(counts, manifest["partitions"][name]["class_rows"])
        self.assertEqual(len(reconciled), 32)
        self.assertNotIn(b"/inert/", membership.read_bytes())

    def test_rare_class_does_not_dominate_row_balance(self):
        mapping = {"Normal": ("normal", "Normal"), "Rare": ("rare", "Rare")}
        counts = [(0, 88), (0, 41), (1, 30), (3, 27), (14, 10), (0, 3), (0, 1), (1, 0), (1, 0)]
        handoff, source = self.fixture("imbalanced", mapping, [
            ["Rare"] * rare + ["Normal"] * normal for rare, normal in counts
        ])
        output = self.root / "balanced-split"
        self.run_cli(source, "split", "--handoff-dir", handoff, "--output-dir", output)
        manifest = json.loads((output / "split_manifest.json").read_bytes())
        self.assertEqual(
            {name: partition["rows"] for name, partition in manifest["partitions"].items()},
            {"train": 154, "validation": 33, "test": 33},
        )

    def test_three_groups_per_class_can_be_impossible_and_earlier_split_survives(self):
        handoff, source = self.balanced_fixture()
        earlier = self.root / "earlier"
        self.run_cli(source, "split", "--handoff-dir", handoff, "--output-dir", earlier)
        previous = (earlier / "split_manifest.json").read_bytes()
        mapping = {label: (label.lower(), label) for label in ("Normal", "A", "B", "C")}
        # Each triple out of these four groups must contain all three partitions.
        # Every pair occurs in a triple, so four different partitions would be needed.
        impossible, impossible_source = self.fixture("impossible", mapping, list(combinations(mapping, 3)))
        failed = self.root / "failed"
        self.assertIn("class_coverage_impossible", self.run_cli(
            impossible_source, "split", "--handoff-dir", impossible, "--output-dir", failed, expected=1
        ))
        self.assertFalse(failed.exists())
        self.assertIn("output_dir_exists", self.run_cli(
            impossible_source, "split", "--handoff-dir", impossible, "--output-dir", earlier, expected=1
        ))
        self.assertEqual((earlier / "split_manifest.json").read_bytes(), previous)
        self.run_cli(source, "verify-split", "--handoff-dir", handoff, "--split-dir", earlier)

    def test_invalid_m1_handoffs_fail_without_publication(self):
        handoff, source = self.balanced_fixture()
        manifest_path = handoff / "handoff.json"
        grouped = handoff / "grouped_rows.jsonl"
        original_manifest = manifest_path.read_bytes()
        original_rows = grouped.read_bytes()
        output = self.root / "invalid-split"

        def assert_rejected(reason):
            error = self.run_cli(source, "split", "--handoff-dir", handoff, "--output-dir", output, expected=1)
            self.assertIn(reason, error)
            self.assertNotIn("/inert/", error)
            self.assertFalse(output.exists())

        manifest_path.unlink()
        assert_rejected("missing_or_unsafe_artifact")
        for key, invalid in (("status", "failed"), ("handoff_version", 2), ("grouping_rule_version", "unknown")):
            manifest = json.loads(original_manifest)
            manifest[key] = invalid
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            assert_rejected("unsupported_or_incomplete")
        manifest_path.write_bytes(original_manifest)
        grouped.write_bytes(b"tampered")
        assert_rejected("digest_mismatch")

        for key, invalid, expected in (
            ("row_id", "invalid", "invalid_grouped_row"),
            ("row_id", json.loads(original_rows.splitlines()[1])["row_id"], "duplicate_row_id"),
            ("row_id", "e" * 64, "row_reconciliation_failed"),
            ("group_id", "invalid", "invalid_grouped_row"),
            ("group_id", "e" * 64, "row_reconciliation_failed"),
            ("class_id", "unknown", "invalid_grouped_row"),
            ("class_id", "fixture", "row_reconciliation_failed"),
        ):
            first, rest = original_rows.split(b"\n", maxsplit=1)
            row = json.loads(first)
            row[key] = invalid
            if invalid == "fixture":
                row["source_label"] = "Fixture"
            payload = json.dumps(row).encode() + b"\n" + rest
            grouped.write_bytes(payload)
            manifest = json.loads(original_manifest)
            manifest["artifacts"][grouped.name]["sha256"] = hashlib.sha256(payload).hexdigest()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            assert_rejected(expected)

    def test_reader_rejects_tampered_membership_and_evidence(self):
        handoff, source = self.balanced_fixture()
        output = self.root / "split"
        self.run_cli(source, "split", "--handoff-dir", handoff, "--output-dir", output)
        manifest_path = output / "split_manifest.json"
        original = manifest_path.read_bytes()
        manifest = json.loads(original)
        manifest["partitions"]["train"]["rows"] += 1
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        args = ("verify-split", "--handoff-dir", handoff, "--split-dir", output)
        self.assertIn("split_manifest_mismatch", self.run_cli(source, *args, expected=1))
        manifest_path.write_bytes(original)
        membership = output / "group_membership.csv"
        lines = membership.read_bytes().splitlines(keepends=True)
        membership.write_bytes(b"".join(lines + lines[-1:]))
        self.assertIn("invalid_membership", self.run_cli(source, *args, expected=1))
