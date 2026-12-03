"""Exercise indexed attachments through the loopback FastAPI routes."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend.tests.api_contract import published_api_validator
from backend.tests.test_bundle_and_readiness import (
    build_valid_bundle,
    default_ann_arrays,
    default_decision_tree_arrays,
    make_client,
    update_benchmark_digest,
    write_valid_benchmark_evidence,
)


BENCHMARK = "/api/v1/benchmark"
FILES = "/api/v1/evidence/files"


class EvidenceFilesApiTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(self.enterContext(TemporaryDirectory()))
        self.bundle = self.workspace / "bundle"
        manifest = build_valid_bundle(
            self.bundle, decision_tree=default_decision_tree_arrays(), ann=default_ann_arrays(),
        )
        self.artifact = write_valid_benchmark_evidence(self.bundle, manifest)
        self.root = self.bundle / "evidence"
        self.root.mkdir()

    def install_index(self, *files, historical=False, verify=True):
        artifact = json.loads(self.artifact.read_bytes())
        artifact["files"] = list(files)
        if historical:
            artifact["models"]["ann"]["model_version"] = "ann-historical"
        self.artifact.write_text(json.dumps(artifact), encoding="utf-8")
        if verify:
            update_benchmark_digest(self.bundle)

    def assert_unavailable(self, response):
        self.assertEqual(response.status_code, 404, response.text)
        self.assertEqual(response.json(), {"error": {
            "code": "EVIDENCE_FILE_UNAVAILABLE", "message": "The requested evidence file is unavailable.",
        }})
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn("content-disposition", response.headers)

    def test_public_index_links_to_an_exact_attachment(self):
        folder = self.root / "private-reports"
        folder.mkdir()
        content = b"model,seconds\r\nann,0.125\r\n"
        (folder / "results export.csv").write_bytes(content)
        self.install_index({
            "file_id": "Results_1", "relative_path": "private-reports/results export.csv", "title": "Timing results",
        })

        with make_client(self.bundle) as client:
            benchmark = client.get(BENCHMARK)
            self.assertEqual(benchmark.status_code, 200, benchmark.text)
            self.assertEqual(benchmark.headers["cache-control"], "no-store")
            self.assertNotIn("private-reports", benchmark.text)
            self.assertNotIn("relative_path", benchmark.text)
            payload = benchmark.json()
            published_api_validator("BenchmarkResponse").validate(payload)
            self.assertEqual(payload["files"], [{
                "file_id": "Results_1", "title": "Timing results", "availability": "available",
                "url": f"{FILES}/Results_1",
            }])
            download = client.get(payload["files"][0]["url"])

        self.assertEqual(download.status_code, 200, download.text)
        self.assertEqual(download.content, content)
        self.assertEqual(download.headers["content-type"], "text/csv")
        self.assertEqual(download.headers["content-disposition"], 'attachment; filename="results_export.csv"')
        self.assertEqual(download.headers["x-content-type-options"], "nosniff")
        self.assertEqual(download.headers["cache-control"], "no-store")

    def test_historical_index_keeps_available_files_and_rechecks_missing_siblings(self):
        content = b"\x00\xff historical export\r\n"
        (self.root / "historical.dat").write_bytes(content)
        longest_id = "a" * 128
        self.install_index(
            {"file_id": longest_id, "relative_path": "historical.dat", "title": "Historical export"},
            {"file_id": "missing", "relative_path": "private-missing.txt", "title": "Missing instructions"},
            historical=True,
        )

        with make_client(self.bundle) as client:
            benchmark = client.get(BENCHMARK)
            self.assertEqual(benchmark.status_code, 200, benchmark.text)
            self.assertNotIn("private-missing.txt", benchmark.text)
            payload = benchmark.json()
            self.assertFalse(payload["evidence_is_current"])
            published_api_validator("BenchmarkResponse").validate(payload)
            self.assertEqual(payload["files"], [
                {"file_id": longest_id, "title": "Historical export", "availability": "available",
                 "url": f"{FILES}/{longest_id}"},
                {"file_id": "missing", "title": "Missing instructions", "availability": "unavailable", "url": None},
            ])
            self.assert_unavailable(client.get(f"{FILES}/missing"))
            download = client.get(payload["files"][0]["url"])
            self.assertEqual(download.content, content)
            self.assertEqual(download.headers["content-type"], "application/octet-stream")
            (self.root / "historical.dat").unlink()
            self.assert_unavailable(client.get(payload["files"][0]["url"]))

    def test_unverified_artifact_and_unreferenced_artifact_do_not_authorize_downloads(self):
        (self.root / "private-export.txt").write_bytes(b"private fixture bytes")
        self.install_index({
            "file_id": "report", "relative_path": "private-export.txt", "title": "Report",
        }, verify=False)
        manifest_path = self.bundle / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())

        for has_reference in (True, False):
            with self.subTest(has_reference=has_reference):
                if not has_reference:
                    del manifest["benchmark"]
                    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                with make_client(self.bundle) as client:
                    self.assertEqual(client.get(BENCHMARK).json()["error"]["code"], "EVIDENCE_UNAVAILABLE")
                    self.assert_unavailable(client.get(f"{FILES}/report"))

    def test_only_unique_case_sensitive_ids_with_valid_entries_can_download(self):
        (self.root / "report.txt").write_bytes(b"available fixture bytes")
        (self.root / "private-unindexed.txt").write_bytes(b"unindexed fixture bytes")
        self.install_index(
            {"file_id": "A", "relative_path": "report.txt", "title": "Report"},
            {"file_id": "Duplicate", "relative_path": "report.txt", "title": "Duplicate"},
            {"file_id": "Duplicate"},
            {"file_id": "bad-title", "relative_path": "report.txt", "title": " "},
            {"file_id": "bad-path", "relative_path": 1, "title": "Invalid path"},
            {"file_id": "b" * 129, "relative_path": "report.txt", "title": "Overlong ID"},
            {"file_id": "slash/id", "relative_path": "report.txt", "title": "Invalid ID"},
            None,
        )

        with make_client(self.bundle) as client:
            files = client.get(BENCHMARK).json()["files"]
            self.assertEqual(files, [
                {"file_id": "A", "title": "Report", "availability": "available", "url": f"{FILES}/A"},
                {"file_id": "bad-path", "title": "Invalid path", "availability": "unavailable", "url": None},
            ])
            for file_id in ("a", "Duplicate", "bad-title", "bad-path", "private-unindexed", "b" * 129,
                            "slash%2Fid", "%C3%A9", ""):
                with self.subTest(file_id=file_id):
                    self.assert_unavailable(client.get(f"{FILES}/{file_id}"))
            rejected = client.get(f"{FILES}/A", headers={"host": "example.test"})
            self.assertEqual(rejected.status_code, 400)
            self.assertEqual(rejected.json()["error"]["code"], "INVALID_HOST")
            self.assertEqual(rejected.headers["cache-control"], "no-store")
            self.assertEqual(client.get(f"{FILES}/A").content, b"available fixture bytes")

    def test_paths_must_resolve_to_regular_files_strictly_below_evidence_root(self):
        private = self.bundle / "private-outside.txt"
        private.write_bytes(b"outside fixture bytes")
        (self.root / "folder").mkdir()
        self.install_index(*[
            {"file_id": file_id, "relative_path": path, "title": "Unavailable fixture"}
            for file_id, path in (
                ("parent", "../private-outside.txt"), ("absolute", private.as_posix()),
                ("directory", "folder"), ("root", "."), ("drive", "C:/private.txt"),
            )
        ])

        with make_client(self.bundle) as client:
            benchmark = client.get(BENCHMARK)
            self.assertNotIn("private-outside.txt", benchmark.text)
            entries = benchmark.json()["files"]
            self.assertEqual(len(entries), 5)
            for entry in entries:
                self.assertEqual(entry["availability"], "unavailable")
                self.assertIsNone(entry["url"])
                self.assert_unavailable(client.get(f"{FILES}/{entry['file_id']}"))

    def test_unreadable_file_is_unavailable(self):
        private = self.root / "private-unreadable.txt"
        private.write_bytes(b"unreadable fixture bytes")
        self.install_index({"file_id": "blocked", "relative_path": private.name, "title": "Blocked"})
        if os.name == "nt":
            import msvcrt

            locked = self.enterContext(private.open("r+b"))
            msvcrt.locking(locked.fileno(), msvcrt.LK_NBLCK, private.stat().st_size)
        else:
            private.chmod(0)
            self.addCleanup(private.chmod, 0o600)
        try:
            private.read_bytes()
        except OSError:
            pass
        else:
            self.skipTest("The fixture remains readable under the current user.")

        with make_client(self.bundle) as client:
            self.assertEqual(client.get(BENCHMARK).json()["files"], [
                {"file_id": "blocked", "title": "Blocked", "availability": "unavailable", "url": None},
            ])
            self.assert_unavailable(client.get(f"{FILES}/blocked"))

    def make_symlink(self, link, target, *, directory=False):
        try:
            link.symlink_to(target, target_is_directory=directory)
        except (NotImplementedError, OSError) as error:
            self.skipTest(f"Symlinks are unavailable in the fixture directory ({type(error).__name__}).")

    def make_directory_link(self, link, target):
        if os.name == "nt":
            from _winapi import CreateJunction

            CreateJunction(str(target), str(link))
        else:
            self.make_symlink(link, target, directory=True)

    def test_symlinks_are_checked_against_the_resolved_evidence_root(self):
        outside = self.bundle / "private-outside.txt"
        outside.write_bytes(b"outside fixture bytes")
        inside = self.root / "inside.txt"
        inside.write_bytes(b"inside fixture bytes")
        self.make_symlink(self.root / "in-link.txt", inside)
        self.make_symlink(self.root / "out-link.txt", outside)
        self.install_index(
            {"file_id": "inside", "relative_path": "in-link.txt", "title": "Inside"},
            {"file_id": "outside", "relative_path": "out-link.txt", "title": "Outside"},
        )

        with make_client(self.bundle) as client:
            benchmark = client.get(BENCHMARK)
            self.assertNotIn("private-outside.txt", benchmark.text)
            entries = {entry["file_id"]: entry for entry in benchmark.json()["files"]}
            self.assertEqual(entries["outside"]["availability"], "unavailable")
            self.assertEqual(client.get(entries["inside"]["url"]).content, b"inside fixture bytes")
            self.assert_unavailable(client.get(f"{FILES}/outside"))

    def test_linked_directories_must_resolve_within_their_roots(self):
        self.root.rmdir()
        inside = self.bundle / "attachments"
        outside = self.workspace / "external-attachments"
        for folder in (inside, outside):
            folder.mkdir()
        (inside / "report.txt").write_bytes(b"inside fixture bytes")
        (outside / "report.txt").write_bytes(b"outside fixture bytes")
        self.make_directory_link(self.root, inside)
        self.make_directory_link(inside / "linked", outside)
        self.install_index(
            {"file_id": "report", "relative_path": "report.txt", "title": "Report"},
            {"file_id": "linked-report", "relative_path": "linked/report.txt", "title": "Linked report"},
        )

        with make_client(self.bundle) as client:
            self.assertEqual(client.get(f"{FILES}/report").content, b"inside fixture bytes")
            self.assert_unavailable(client.get(f"{FILES}/linked-report"))
            if os.name == "nt":
                self.root.rmdir()
            else:
                self.root.unlink()
            self.make_directory_link(self.root, outside)
            self.assertEqual(client.get(BENCHMARK).json()["files"][0]["availability"], "unavailable")
            self.assert_unavailable(client.get(f"{FILES}/report"))

    def test_download_rechecks_containment_after_opening_file(self):
        reports = self.root / "reports"
        external = self.workspace / "external-reports"
        reports.mkdir()
        external.mkdir()
        indexed = reports / "report.txt"
        indexed.write_bytes(b"inside fixture bytes")
        (external / indexed.name).write_bytes(b"outside fixture bytes")
        self.install_index({"file_id": "report", "relative_path": "reports/report.txt", "title": "Report"})
        indexed = indexed.resolve()
        original_open = Path.open

        def open_after_directory_change(path, *args, **kwargs):
            if path == indexed:
                reports.rename(self.root / "previous-reports")
                self.make_directory_link(reports, external)
            return original_open(path, *args, **kwargs)

        with make_client(self.bundle) as client:
            with patch.object(Path, "open", open_after_directory_change):
                self.assert_unavailable(client.get(f"{FILES}/report"))
