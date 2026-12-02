"""Tests for M1 WAMM archive verification, cleaning, profiling, and safe recovery."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import lzma
from pathlib import Path
import sqlite3
import tempfile
import unittest

from core.contracts import LabelMap
from prism_ml.__main__ import main
from prism_ml.data_prep.wamm import (
    WAMM_SOURCE,
    SourceSpec,
    build_label_map,
    compute_archive_hashes,
)


def _compress_bytes(dest_xz: Path, raw_bytes: bytes) -> Path:
    with lzma.open(dest_xz, "wb") as dst:
        dst.write(raw_bytes)
    return dest_xz


def _build_sqlite_xz(
    dest_xz: Path,
    tables: list[tuple[str, str, str, list[tuple[object, object]]]],
) -> Path:
    with tempfile.TemporaryDirectory() as td:
        db_path = Path(td) / "fixture.db"
        con = sqlite3.connect(db_path)
        try:
            for table_name, col_req, col_lbl, rows in tables:
                con.execute(f'CREATE TABLE "{table_name}" ("{col_req}" TEXT, "{col_lbl}" TEXT)')
                con.executemany(
                    f'INSERT INTO "{table_name}" ("{col_req}", "{col_lbl}") VALUES (?, ?)',
                    rows,
                )
            con.commit()
        finally:
            con.close()
        return _compress_bytes(dest_xz, db_path.read_bytes())


class PrepareWorkflowTests(unittest.TestCase):
    def _run_cli(
        self,
        archive: Path,
        output_dir: Path,
        source: SourceSpec,
    ) -> tuple[int, str, str]:
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with redirect_stdout(out_buf), redirect_stderr(err_buf):
            code = main(
                ["prepare", "--archive", str(archive), "--output-dir", str(output_dir)],
                source=source,
            )
        return code, out_buf.getvalue(), err_buf.getvalue()

    def test_wamm_source_class_map_and_pinned_policy(self) -> None:
        self.assertEqual(WAMM_SOURCE.schema_policy, "pinned_combined_data")
        label_map, source_to_class = build_label_map(WAMM_SOURCE.label_mapping)
        self.assertEqual(len(label_map.classes), 9)
        self.assertEqual(label_map.classes[0].class_id, "normal")
        self.assertEqual(source_to_class["88 - OS Command Injection"], "os_command_injection")
        self.assertEqual(source_to_class["248 - Command Injection"], "command_injection")
        self.assertEqual(source_to_class["918 - SSRF"], "server_side_request_forgery")
        self.assertEqual(source_to_class["1336 - SSTI"], "server_side_template_injection")

    def test_cli_prepare_combined_data_canary_and_readme_deltas(self) -> None:
        canary = "PRISM_FIXTURE_TEXT_CANARY"
        fixture_mapping = {
            "000 - Normal": ("normal", "Normal"),
            "88 - OS Command Injection": ("os_command_injection", "OS Command Injection"),
            "248 - Command Injection": ("command_injection", "Command Injection"),
        }
        rows: list[tuple[object, object]] = [
            (f"GET /ok?x={canary} HTTP/1.1\r\nHost: local\r\n\r\n", "000 - Normal"),
            (f"GET /cmd?c=id;{canary} HTTP/1.1\r\nHost: local\r\n\r\n", "88 - OS Command Injection"),
            (f"POST /run HTTP/1.1\r\nHost: local\r\n\r\n{canary}", "248 - Command Injection"),
            ("   \t   ", None),
        ]

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            archive = _build_sqlite_xz(
                root / "fixture.db.xz",
                [("combined_data", "col1", "col2", rows)],
            )
            hashes = compute_archive_hashes(archive)
            source = SourceSpec(
                revision="fixture-rev",
                expected_git_blob=hashes.git_blob_sha1,
                label_mapping=fixture_mapping,
                schema_policy="pinned_combined_data",
                publisher_reported_counts={
                    "000 - Normal": 2,
                    "88 - OS Command Injection": 1,
                    "248 - Command Injection": 1,
                },
            )
            out_dir = root / "out"
            code, stdout, stderr = self._run_cli(archive, out_dir, source)

            self.assertEqual(code, 0, msg=stderr)
            self.assertEqual(stderr, "")
            self.assertNotIn(canary, stdout)

            receipt = json.loads((out_dir / "dataset_receipt.json").read_text(encoding="utf-8"))
            profile = json.loads((out_dir / "data_profile.json").read_text(encoding="utf-8"))
            report = json.loads((out_dir / "cleaning_report.json").read_text(encoding="utf-8"))
            label_map = LabelMap.from_dict(
                json.loads((out_dir / "labels.json").read_text(encoding="utf-8"))
            )

            self.assertEqual(receipt["observed_git_blob"], hashes.git_blob_sha1)
            self.assertEqual(receipt["archive_sha256"], hashes.sha256)
            self.assertEqual(receipt["source_schema"]["table_name"], "combined_data")
            self.assertEqual(
                receipt["source_schema"]["logical_mapping"],
                {"col1": "Full_HTTP_Request", "col2": "Label"},
            )
            self.assertEqual(
                receipt["readme_count_reconciliation"]["per_label"]["000 - Normal"]["delta"],
                -1,
            )
            self.assertEqual(
                {
                    "input_rows": report["input_rows"],
                    "retained_rows": report["retained_rows"],
                    "rejected_rows": report["rejected_rows"],
                },
                {"input_rows": 4, "retained_rows": 3, "rejected_rows": 1},
            )
            self.assertEqual(report["rejection_reasons"], {"blank_request": 1})
            self.assertEqual(label_map.classes[0].class_id, "normal")
            self.assertEqual(profile["retained_class_counts"]["os_command_injection"], 1)
            self.assertEqual(profile["retained_class_counts"]["command_injection"], 1)

            for artifact in ("dataset_receipt.json", "data_profile.json", "cleaning_report.json", "labels.json"):
                self.assertNotIn(canary, (out_dir / artifact).read_text(encoding="utf-8"))

            cleaned_rows = [
                json.loads(line)
                for line in (out_dir / "cleaned_rows.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(len(cleaned_rows), 3)
            self.assertTrue(all(canary in row["request_text"] for row in cleaned_rows))

    def test_logical_columns_rejection_order_partials_and_determinism(self) -> None:
        fixture_mapping = {
            "000 - Normal": ("normal", "Normal"),
            "66 - SQL Injection": ("sql_injection", "SQL Injection"),
        }
        rows: list[tuple[object, object]] = [
            (None, "000 - Normal"),  # null_request
            (b"\x89BLOB", "000 - Normal"),  # non_text_request
            ("   \n ", None),  # blank_request (beats missing_label)
            ("GET /missing-lbl HTTP/1.1\r\nHost: h\r\n\r\n", "   "),  # missing_label
            ("partial-request-no-http-line", "000 - Normal"),  # retained partial
            ("GET /sqli?id=1' HTTP/1.1\r\nHost: h\r\n\r\n", "66 - SQL Injection"),  # retained valid
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            archive = _build_sqlite_xz(
                root / "logical.db.xz",
                [("http_requests", "Full_HTTP_Request", "Label", rows)],
            )
            hashes = compute_archive_hashes(archive)
            source = SourceSpec(
                revision="fixture-rev",
                expected_git_blob=hashes.git_blob_sha1,
                label_mapping=fixture_mapping,
            )

            out_a = root / "run_a"
            out_b = root / "run_b"
            code_a, _, err_a = self._run_cli(archive, out_a, source)
            code_b, _, err_b = self._run_cli(archive, out_b, source)
            self.assertEqual(code_a, 0, msg=err_a)
            self.assertEqual(code_b, 0, msg=err_b)

            report = json.loads((out_a / "cleaning_report.json").read_text(encoding="utf-8"))
            self.assertEqual(
                report["rejection_reasons"],
                {
                    "null_request": 1,
                    "non_text_request": 1,
                    "blank_request": 1,
                    "missing_label": 1,
                },
            )
            self.assertEqual(report["missing_label_observations"], 2)

            profile = json.loads((out_a / "data_profile.json").read_text(encoding="utf-8"))
            self.assertEqual(profile["partial_requests"], 1)
            self.assertEqual(profile["recognized_methods"], {"GET": 1, "UNKNOWN": 1})

            self.assertEqual(
                (out_a / "cleaned_rows.jsonl").read_text(encoding="utf-8"),
                (out_b / "cleaned_rows.jsonl").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                (out_a / "labels.json").read_text(encoding="utf-8"),
                (out_b / "labels.json").read_text(encoding="utf-8"),
            )

    def test_failure_modes_and_existing_output_preservation(self) -> None:
        fixture_mapping = {
            "000 - Normal": ("normal", "Normal"),
            "66 - SQL Injection": ("sql_injection", "SQL Injection"),
        }

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            # 1. Wrong Git blob
            valid_arch = _build_sqlite_xz(
                root / "valid.db.xz",
                [("combined_data", "col1", "col2", [("GET / HTTP/1.1\r\n\r\n", "000 - Normal")])],
            )
            code, _, err = self._run_cli(
                valid_arch,
                root / "out_blob",
                SourceSpec(revision="rev", expected_git_blob="0" * 40, label_mapping=fixture_mapping),
            )
            self.assertNotEqual(code, 0)
            self.assertIn("verify_archive", err)
            failure = json.loads((root / "out_blob" / "failure_report.json").read_text(encoding="utf-8"))
            self.assertEqual(failure["reason"], "git_blob_mismatch")
            self.assertFalse((root / "out_blob" / "cleaned_rows.jsonl").exists())

            # 2. Damaged XZ bytes with matching fixture pin
            damaged_xz = root / "damaged.db.xz"
            damaged_xz.write_bytes(b"not-a-valid-xz-stream")
            damaged_hash = compute_archive_hashes(damaged_xz)
            code, _, err = self._run_cli(
                damaged_xz,
                root / "out_xz",
                SourceSpec(revision="rev", expected_git_blob=damaged_hash.git_blob_sha1, label_mapping=fixture_mapping),
            )
            self.assertNotEqual(code, 0)
            self.assertIn("extract_archive", err)

            # 3. Valid XZ with non-SQLite payload
            non_sqlite_xz = _compress_bytes(root / "nonsqlite.db.xz", b"plain text not sqlite")
            non_sqlite_hash = compute_archive_hashes(non_sqlite_xz)
            code, _, err = self._run_cli(
                non_sqlite_xz,
                root / "out_nonsql",
                SourceSpec(revision="rev", expected_git_blob=non_sqlite_hash.git_blob_sha1, label_mapping=fixture_mapping),
            )
            self.assertNotEqual(code, 0)
            self.assertIn("open_database", err)

            # 4. Ambiguous schema: two logical tables OR combined_data + logical table
            ambig_xz = _build_sqlite_xz(
                root / "ambig.db.xz",
                [
                    ("combined_data", "col1", "col2", [("GET / HTTP/1.1\r\n\r\n", "000 - Normal")]),
                    ("other", "Full_HTTP_Request", "Label", [("GET / HTTP/1.1\r\n\r\n", "000 - Normal")]),
                ],
            )
            ambig_hash = compute_archive_hashes(ambig_xz)
            code, _, err = self._run_cli(
                ambig_xz,
                root / "out_ambig",
                SourceSpec(revision="rev", expected_git_blob=ambig_hash.git_blob_sha1, label_mapping=fixture_mapping),
            )
            self.assertNotEqual(code, 0)
            self.assertIn("ambiguous_source_table", err)

            # 5. Pinned policy rejects logical-only table
            logical_only_xz = _build_sqlite_xz(
                root / "logical_only.db.xz",
                [("requests", "Full_HTTP_Request", "Label", [("GET / HTTP/1.1\r\n\r\n", "000 - Normal")])],
            )
            logical_hash = compute_archive_hashes(logical_only_xz)
            code, _, err = self._run_cli(
                logical_only_xz,
                root / "out_pinned_reject",
                SourceSpec(
                    revision="rev",
                    expected_git_blob=logical_hash.git_blob_sha1,
                    label_mapping=fixture_mapping,
                    schema_policy="pinned_combined_data",
                ),
            )
            self.assertNotEqual(code, 0)
            self.assertIn("missing_source_table", err)

            # 6. Missing columns
            bad_cols_xz = _build_sqlite_xz(
                root / "badcols.db.xz",
                [("combined_data", "col1", "wrong_col", [("GET / HTTP/1.1\r\n\r\n", "000 - Normal")])],
            )
            bad_cols_hash = compute_archive_hashes(bad_cols_xz)
            code, _, err = self._run_cli(
                bad_cols_xz,
                root / "out_badcols",
                SourceSpec(revision="rev", expected_git_blob=bad_cols_hash.git_blob_sha1, label_mapping=fixture_mapping),
            )
            self.assertNotEqual(code, 0)
            self.assertIn("inspect_schema", err)

            # 7. Missing expected class (no SQLi rows)
            missing_cls_hash = compute_archive_hashes(valid_arch)
            code, _, err = self._run_cli(
                valid_arch,
                root / "out_missing_cls",
                SourceSpec(revision="rev", expected_git_blob=missing_cls_hash.git_blob_sha1, label_mapping=fixture_mapping),
            )
            self.assertNotEqual(code, 0)
            self.assertIn("reconcile_labels", err)

            # 8. Non-text BLOB label counts as unverified_label (not missing_label)
            blob_lbl_xz = _build_sqlite_xz(
                root / "bloblbl.db.xz",
                [("combined_data", "col1", "col2", [("GET /PRISM_CANARY HTTP/1.1\r\n\r\n", b"\x00bad")])],
            )
            blob_lbl_hash = compute_archive_hashes(blob_lbl_xz)
            code, _, err = self._run_cli(
                blob_lbl_xz,
                root / "out_blob_lbl",
                SourceSpec(revision="rev", expected_git_blob=blob_lbl_hash.git_blob_sha1, label_mapping=fixture_mapping),
            )
            self.assertNotEqual(code, 0)
            self.assertIn("unverified_labels_observed", err)
            self.assertNotIn("PRISM_CANARY", err)

            # 9. Existing output directory is preserved untouched
            existing_out = root / "existing_out"
            existing_out.mkdir()
            sentinel = existing_out / "keep.txt"
            sentinel.write_text("do-not-overwrite", encoding="utf-8")
            code, _, err = self._run_cli(
                valid_arch,
                existing_out,
                SourceSpec(revision="rev", expected_git_blob=missing_cls_hash.git_blob_sha1, label_mapping=fixture_mapping),
            )
            self.assertNotEqual(code, 0)
            self.assertIn("output_dir_exists", err)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "do-not-overwrite")


if __name__ == "__main__":
    unittest.main()
