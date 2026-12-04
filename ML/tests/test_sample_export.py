"""Exercise held-out sample export through the CLI and production readers."""

from contextlib import redirect_stderr, redirect_stdout
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.services.sample_pack import validate_sample_pack
from backend.tests.test_bundle_and_readiness import build_valid_bundle, make_client
from core.bundle_loader import load_bundle
from prism_ml.__main__ import main
from prism_ml.data_prep.wamm import SourceSpec, compute_archive_hashes
from tests.test_prepare import _build_sqlite_xz


class SampleExportTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        rows = [
            (f'POST /inert/{index} HTTP/1.1\r\nX-Note: "café, tea"\r\n\r\nline one\nline two', label)
            for index, label in enumerate(["Organic"] * 6 + ["Fixture"] * 6)
        ]
        self.prepare_inputs(self.root, rows)

    def prepare_inputs(self, root, rows):
        root.mkdir(exist_ok=True)
        self.handoff, self.split, self.bundle = (root / name for name in ("handoff", "split", "bundle"))
        classes = {"Organic": ("normal", "Normal"), "Fixture": ("fixture", "Fixture")}
        archive = _build_sqlite_xz(root / "fixture.db.xz", [("combined_data", "col1", "col2", rows)])
        self.source = SourceSpec("sample-fixture", compute_archive_hashes(archive).git_blob_sha1, classes)
        self.invoke("prepare", "--archive", archive, "--output-dir", self.handoff)
        self.invoke("split", "--handoff-dir", self.handoff, "--output-dir", self.split)
        split_manifest = json.loads((self.split / "split_manifest.json").read_bytes())
        self.split_ids = {name: partition["split_id"] for name, partition in split_manifest["partitions"].items()}
        labels = json.loads((self.handoff / "labels.json").read_bytes())
        manifest = build_valid_bundle(self.bundle, classes=labels["classes"], training_requests=["GET /inert HTTP/1.1"])
        manifest.update(dataset_revision=self.source.revision, split_ids=self.split_ids)
        (self.bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        with (self.split / "group_membership.csv").open(encoding="utf-8", newline="") as stream:
            partitions = {row["group_id"]: row["partition"] for row in csv.DictReader(stream)}
        grouped = [json.loads(line) for line in (self.handoff / "grouped_rows.jsonl").read_bytes().splitlines()]
        self.rows = {row["row_id"]: (partitions[row["group_id"]], row) for row in grouped}

    def invoke(self, *args, expected=0):
        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                status = main(tuple(map(str, args)), source=self.source)
            except SystemExit as exc:
                status = exc.code
        self.assertEqual(status, expected, stderr.getvalue())
        diagnostics = stdout.getvalue() + stderr.getvalue()
        self.assertNotIn("/inert/", diagnostics)
        return diagnostics

    def samples(self, command, output, *, expected=0):
        directory_arg = "--output-dir" if command == "export-samples" else "--samples-dir"
        return self.invoke(
            command, "--handoff-dir", self.handoff, "--split-dir", self.split, "--bundle-dir", self.bundle,
            directory_arg, output, expected=expected,
        )

    @staticmethod
    def pack_id(pack):
        identity = {key: pack[key] for key in ("dataset_revision", "split", "split_id", "samples")}
        canonical = json.dumps(identity, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return f"sha256:{sha256(canonical).hexdigest()}"

    def read_pack(self, output):
        return validate_sample_pack(
            output, dataset_revision=self.source.revision, split_ids=self.split_ids,
            label_map=load_bundle(self.bundle).label_map,
        )

    def test_replays_verified_samples_and_uploads_original_text_and_references(self):
        first, replay = self.root / "samples", self.root / "replay"
        for output in (first, replay):
            self.samples("export-samples", output)
        self.samples("verify-samples", first)
        self.assertEqual({file.name for file in first.iterdir()}, {"sample-pack.json", "demo_bulk.csv"})
        for file in first.iterdir():
            self.assertEqual(file.read_bytes(), (replay / file.name).read_bytes())

        pack = json.loads((first / "sample-pack.json").read_bytes())
        self.assertEqual(pack["sample_pack_id"], self.pack_id(pack))
        self.assertEqual({sample["class_id"] for sample in pack["samples"]}, {"normal", "fixture"})
        self.assertEqual(len({sample["sample_id"] for sample in pack["samples"]}), len(pack["samples"]))
        for sample in pack["samples"]:
            partition, source = self.rows[sample["sample_id"]]
            self.assertEqual(partition, "test")
            self.assertEqual(sample["request_text"], source["request_text"])
            self.assertEqual(sample["class_id"], source["class_id"])

        self.assertEqual(self.read_pack(first).readiness.status, "ready")
        csv_path = first / "demo_bulk.csv"
        with csv_path.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream)
            self.assertEqual(reader.fieldnames, ["Full_HTTP_Request", "Label"])
            self.assertEqual(list(reader), [
                {"Full_HTTP_Request": sample["request_text"], "Label": sample["class_id"]} for sample in pack["samples"]
            ])
        with make_client(self.bundle, samples_dir=first, allow_mocks="false") as client:
            response = client.post("/api/v1/bulk/validate", files={"file": (csv_path.name, csv_path.read_bytes(), "text/csv")})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["usable_records"], len(pack["samples"]))
            self.assertEqual(response.json()["label_coverage"]["eligible_count"], len(pack["samples"]))

        _, _, csv_rows = csv_path.read_bytes().partition(b"\r\n")
        csv_path.write_bytes(b'\xef\xbb\xbf"Full_HTTP_Request","Label"\r\n' + csv_rows)
        self.samples("verify-samples", first)

    def test_rejects_rehashed_training_identity_text_and_reference_changes(self):
        output = self.root / "samples"
        self.samples("export-samples", output)
        path = output / "sample-pack.json"
        original = path.read_bytes()
        first, second = json.loads(original)["samples"]
        train = next(
            row for partition, row in self.rows.values()
            if partition == "train" and row["class_id"] == first["class_id"]
        )
        for name, samples in (
            ("training member", [{"sample_id": train["row_id"], "class_id": train["class_id"],
                                  "request_text": train["request_text"]}, second]),
            ("changed text", [{**first, "request_text": train["request_text"]}, second]),
            ("changed references", [{**first, "class_id": second["class_id"]}, {**second, "class_id": first["class_id"]}]),
        ):
            with self.subTest(name=name):
                pack = {**json.loads(original), "samples": samples}
                pack["sample_pack_id"] = self.pack_id(pack)
                path.write_text(json.dumps(pack), encoding="utf-8")
                self.assertEqual(self.read_pack(output).readiness.status, "ready")
                self.assertIn("test_membership_mismatch", self.samples("verify-samples", output, expected=1))

        path.write_bytes(original)
        csv_path = output / "demo_bulk.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("Full_HTTP_Request", "Label"))
            writer.writerow((train["request_text"], train["class_id"]))
            writer.writerow((second["request_text"], second["class_id"]))
        self.assertIn("demo_csv_mismatch", self.samples("verify-samples", output, expected=1))

    def test_reader_rejects_invalid_text_and_declared_provenance(self):
        output = self.root / "samples"
        self.samples("export-samples", output)
        path = output / "sample-pack.json"
        original = path.read_bytes()
        first, second = json.loads(original)["samples"]
        for changes in (
            {"samples": [{**first, "request_text": " \t\n"}, second]},
            {"samples": [{**first, "request_text": "é" * 32768 + "x"}, second]},
            {"samples": [{**first, "sample_id": second["sample_id"]}, second]},
            {"samples": [{**first, "class_id": "unknown"}, second]},
            {"samples": [{**first, "class_id": second["class_id"]}, second]},
            {"dataset_revision": "another-dataset"},
            {"split_id": self.split_ids["train"]},
        ):
            with self.subTest(changed_field=next(iter(changes))):
                pack = {**json.loads(original), **changes}
                pack["sample_pack_id"] = self.pack_id(pack)
                path.write_text(json.dumps(pack), encoding="utf-8")
                self.assertIn("sample_pack_invalid", self.samples("verify-samples", output, expected=1))

        pack = json.loads(original)
        pack["samples"][0]["request_text"] = "\ud800"
        path.write_text(json.dumps(pack), encoding="utf-8")
        self.assertIn("sample_pack_invalid", self.samples("verify-samples", output, expected=1))

    def test_export_enforces_the_utf8_boundary_and_leaves_no_partial_output(self):
        def rows_with_attack_size(attack_size):
            rows = []
            for index, label in enumerate(["Organic"] * 6 + ["Fixture"] * 6):
                prefix = f"POST /inert/{index:02} HTTP/1.1\r\n\r\n"
                limit = 65536 if label == "Organic" else attack_size
                pairs, odd = divmod(limit - len(prefix), 2)
                rows.append((prefix + "é" * pairs + "x" * odd, label))
            return rows

        accepted = self.root / "accepted"
        self.prepare_inputs(self.root / "at-limit", rows_with_attack_size(65536))
        self.samples("export-samples", accepted)
        snapshot = self.read_pack(accepted).snapshot
        self.assertIsNotNone(snapshot)
        self.assertEqual([len(sample.request_text.encode("utf-8")) for sample in snapshot.samples], [65536, 65536])

        rejected = self.root / "rejected"
        self.prepare_inputs(self.root / "above-limit", rows_with_attack_size(65537))
        self.assertIn("sample_coverage_missing", self.samples("export-samples", rejected, expected=1))
        self.assertFalse(rejected.exists())
        self.assertIn("output_dir_exists", self.samples("export-samples", accepted, expected=1))

    def test_export_rejects_a_bundle_bound_to_a_different_test_split(self):
        manifest_path = self.bundle / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        manifest["split_ids"]["test"] = "different-frozen-test"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        output = self.root / "wrong-split"
        self.assertIn("bundle_split_mismatch", self.samples("export-samples", output, expected=1))
        self.assertFalse(output.exists())
