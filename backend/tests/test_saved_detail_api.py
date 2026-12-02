import csv
from dataclasses import replace
import io
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from backend.config import Settings, load_settings
from backend.main import create_app
from backend.storage import connect_database
from backend.tests.api_contract import published_api_validator
from backend.tests.test_bundle_and_readiness import build_valid_bundle
from core.features import Preprocessor


REQUESTS = "/api/v1/requests"
ALERTS = "/api/v1/alerts"
MODEL_ID = "logistic_regression"
MULTILINE_TEXT = "POST /fixture HTTP/1.1\r\nHost: example.test\r\n\r\nfirst\nsecond\r\n"


class SavedDetailApiTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = load_settings({
            "PRISM_DB_PATH": str(root / "prism.sqlite3"),
            "PRISM_BUNDLE_DIR": str(root / "bundle"),
            "PRISM_SAMPLES_DIR": str(root / "samples"),
        })

    def client(self, settings: Settings | None = None):
        return TestClient(create_app(settings or self.settings), base_url="http://127.0.0.1:8000")

    def save_manual(self, client, request_text):
        response = client.post("/api/v1/predictions", json={"model_id": MODEL_ID, "request_text": request_text})
        self.assertEqual(response.status_code, 200, response.text)
        receipt = response.json()["save_receipt"]
        self.assertEqual(receipt["save_status"], "saved")
        return receipt

    def read_detail(self, client, route):
        response = client.get(route)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        detail = response.json()
        schema = "SavedRequestDetail" if route.startswith(REQUESTS) else "SavedAlertDetail"
        published_api_validator(schema).validate(detail)
        return detail

    def assert_safe_error(self, response, status, code, *private_values):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json()["error"]["code"], code)
        for value in private_values:
            self.assertNotIn(value, response.text)

    def test_normal_request_detail_returns_saved_summary_and_exact_text_without_an_alert(self):
        build_valid_bundle(self.settings.bundle_dir)
        with self.client() as client:
            receipt = self.save_manual(client, MULTILINE_TEXT)
            history = client.post(f"{REQUESTS}/query", json={}).json()
            summary, = history["rows"]
            detail = self.read_detail(client, f"{REQUESTS}/{receipt['request_id']}")

        self.assertEqual(summary["request_id"], receipt["request_id"])
        self.assertEqual(summary["verdict"], "normal")
        self.assertEqual((summary["model_version"], summary["source"]), ("lr-fixture-1", "trained"))
        self.assertEqual(detail, {
            "summary": summary,
            "request_text": MULTILINE_TEXT,
            "request_text_availability": "available",
            "reference_label": None,
            "alert_id": None,
        })

    def test_alerts_follow_exact_ids_for_identical_requests_hidden_by_history_filters(self):
        version = "lr-at-save"
        build_valid_bundle(self.settings.bundle_dir, model_version=version, bias=np.array([0.0, 1.0]))
        source = io.StringIO(newline="")
        csv.writer(source).writerows([
            ["request", "label"], [MULTILINE_TEXT, "Normal"], [MULTILINE_TEXT, "Normal"],
        ])
        with self.client() as client:
            stage = client.post("/api/v1/bulk/validate", headers={"content-type": "text/csv"}, content=source.getvalue())
            self.assertEqual(stage.status_code, 200, stage.text)
            run = client.post("/api/v1/runs/bulk", json={
                "operation_key": "saved-detail-bulk", "staging_id": stage.json()["staging_id"],
                "model_id": MODEL_ID, "expected_model_version": version, "expected_source": "trained",
            })
            self.assertEqual(run.status_code, 201, run.text)
            run_path = f"/api/v1/runs/bulk/{run.json()['run_id']}"
            deadline = time.monotonic() + 5
            while True:
                snapshot = client.get(run_path).json()
                if snapshot["state"] == "completed":
                    break
                if snapshot["state"] not in {"starting", "running"} or time.monotonic() >= deadline:
                    self.fail(f"Bulk save did not complete: {snapshot['state']}")
                time.sleep(0.01)
            first, second = snapshot["items"]["rows"]
            self.assertNotEqual(first["request_id"], second["request_id"])
            self.assertNotEqual(first["alert_id"], second["alert_id"])
            history = client.post(f"{REQUESTS}/query", json={"provider": "all"}).json()
            alerts = client.get(ALERTS, params={"provider": "all"}).json()

        requests_by_id = {row["request_id"]: row for row in history["rows"]}
        alerts_by_id = {row["alert_id"]: row for row in alerts["rows"]}
        unavailable_settings = replace(self.settings, bundle_dir=self.settings.bundle_dir.with_name("absent"))
        with self.client(unavailable_settings) as client:
            models = client.get("/api/v1/models").json()["models"]
            self.assertEqual(models[0]["status"], "unavailable")
            filtered = client.post(f"{REQUESTS}/query", json={"mode": "manual", "provider": "all"}).json()
            self.assertEqual(filtered["rows"], [])
            for item in (first, second):
                with self.subTest(request_id=item["request_id"]):
                    alert_id = item["alert_id"]
                    alert = self.read_detail(client, f"{ALERTS}/{alert_id}")
                    request_id = alert["summary"]["request_id"]
                    self.assertEqual(request_id, item["request_id"])
                    self.assertEqual(alert, {
                        "summary": alerts_by_id[alert_id],
                        "request": requests_by_id[request_id],
                        "request_availability": "available",
                    })
                    request = self.read_detail(client, f"{REQUESTS}/{request_id}")
                    self.assertEqual(request, {
                        "summary": alert["request"],
                        "request_text": MULTILINE_TEXT,
                        "request_text_availability": "available",
                        "reference_label": "Normal",
                        "alert_id": alert_id,
                    })
                    self.assertEqual(request["summary"]["verdict"], "malicious")
                    self.assertEqual(alert["summary"]["category"], "sql_injection")
                    self.assertEqual(alert["summary"]["category_label"], "SQL Injection")
            self.assertEqual(client.post(f"{REQUESTS}/query", json={"provider": "all"}).json(), history)
            self.assertEqual(client.get(ALERTS, params={"provider": "all"}).json(), alerts)

        build_valid_bundle(self.settings.bundle_dir, model_version="lr-replacement")
        with self.client() as client, patch.object(Preprocessor, "transform_one", autospec=True) as transform:
            models = client.get("/api/v1/models").json()["models"]
            self.assertEqual((models[0]["status"], models[0]["model_version"]), ("ready", "lr-replacement"))
            request = self.read_detail(client, f"{REQUESTS}/{first['request_id']}")
            alert = self.read_detail(client, f"{ALERTS}/{first['alert_id']}")
            self.assertEqual(request["summary"], requests_by_id[first["request_id"]])
            self.assertEqual(alert["summary"], alerts_by_id[first["alert_id"]])
            self.assertEqual(request["summary"]["model_version"], version)
            self.assertEqual(client.post(f"{REQUESTS}/query", json={"provider": "all"}).json(), history)
            self.assertEqual(client.get(ALERTS, params={"provider": "all"}).json(), alerts)
            transform.assert_not_called()

    def test_legacy_request_keeps_unknown_method_endpoint_and_missing_class_label(self):
        with self.client() as client:
            with connect_database(self.settings.db_path) as connection:
                connection.execute(
                    "INSERT INTO requests (request_id, analyzed_at, mode, model_id, model_revision, provider, "
                    "classification, class_id, confidence, inference_time_ms, request_text) "
                    "VALUES ('legacy-request', '2026-12-02T15:00:00Z', 'manual', 'ann', 'mock-ann-old', 'mock', "
                    "'normal', 'normal', 0.8, 1.2, ?)",
                    ("unparsed request\nkept as saved",),
                )
            detail = self.read_detail(client, f"{REQUESTS}/legacy-request")

        self.assertEqual(detail["summary"], {
            "request_id": "legacy-request", "analyzed_at": "2026-12-02T15:00:00.000Z", "method": "UNKNOWN",
            "endpoint": None, "mode": "manual", "model_id": "ann", "model_name": "Artificial Neural Network",
            "model_version": "mock-ann-old", "source": "mock", "verdict": "normal", "class_id": "normal",
            "class_label": None, "confidence": 0.8, "inference_time_ms": 1.2, "run_id": None,
        })
        self.assertEqual(detail["request_text"], "unparsed request\nkept as saved")
        self.assertIsNone(detail["reference_label"])
        self.assertIsNone(detail["alert_id"])

    def test_readable_records_keep_metadata_when_related_evidence_is_unavailable(self):
        def without_request_text(path, *, read_only):
            connection = connect_database(path, read_only=read_only)

            def redact_text(action, table, column, *_):
                if action == sqlite3.SQLITE_READ and (table, column) == ("requests", "request_text"):
                    return sqlite3.SQLITE_IGNORE
                return sqlite3.SQLITE_OK

            # SQLite returns NULL for this projected field without modifying the saved row.
            connection.set_authorizer(redact_text)
            return connection

        def without_linked_request(path, *, read_only):
            connection = connect_database(path, read_only=read_only)
            # Hide the linked row for this read connection while leaving another saved request visible.
            connection.execute(
                "CREATE TEMP VIEW requests AS SELECT * FROM main.requests "
                "WHERE request_id NOT IN (SELECT request_id FROM main.alerts WHERE endpoint = '/fixture')"
            )
            return connection

        build_valid_bundle(self.settings.bundle_dir, bias=np.array([0.0, 1.0]))
        with self.client() as client:
            receipt = self.save_manual(client, MULTILINE_TEXT)
            self.save_manual(client, "POST /other HTTP/1.1")
            request_path = f"{REQUESTS}/{receipt['request_id']}"
            alert_path = f"{ALERTS}/{receipt['alert_id']}"
            request = self.read_detail(client, request_path)
            alert = self.read_detail(client, alert_path)

            with patch("backend.request_storage.connect_database", side_effect=without_request_text):
                detail = self.read_detail(client, request_path)
            self.assertEqual(detail, {**request, "request_text": None, "request_text_availability": "unavailable"})

            with patch("backend.alert_storage.connect_database", side_effect=without_linked_request):
                detail = self.read_detail(client, alert_path)
            self.assertEqual(detail, {
                "summary": {**alert["summary"], "category_label": None},
                "request": None,
                "request_availability": "unavailable",
            })
            self.assertEqual(detail["summary"]["request_id"], receipt["request_id"])
            self.assertEqual(self.read_detail(client, request_path), request)
            self.assertEqual(self.read_detail(client, alert_path), alert)
            with connect_database(self.settings.db_path) as connection:
                self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_unknown_ids_and_failed_reads_return_distinct_safe_errors(self):
        missing = "missing-private-id"
        canary = "PRIVATE_STORAGE_DIAGNOSTIC"
        build_valid_bundle(self.settings.bundle_dir, bias=np.array([0.0, 1.0]))
        with self.client() as client:
            receipt = self.save_manual(client, MULTILINE_TEXT)
            for path, wrong_id in ((REQUESTS, receipt["alert_id"]), (ALERTS, receipt["request_id"])):
                for unknown_id in (missing, wrong_id):
                    self.assert_safe_error(client.get(f"{path}/{unknown_id}"), 404, "RECORD_NOT_FOUND", unknown_id)
                self.assert_safe_error(client.get(f"{path}/private%20id"), 422, "INVALID_INPUT", "private id")
            for path, saved_id in ((REQUESTS, receipt["request_id"]), (ALERTS, receipt["alert_id"])):
                self.assert_safe_error(client.get(f"{path}/{saved_id}%2F/"), 422, "INVALID_INPUT", saved_id)

            def fail_read(path, *, read_only):
                connection = connect_database(path, read_only=read_only)

                def deny_read(action, table, column, *_):
                    if action == sqlite3.SQLITE_READ and table == "requests" and column in {
                        "request_text", "parsed_metadata",
                    }:
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK

                connection.set_authorizer(deny_read)
                return connection

            # The SQLite authorization failure and the stored IDs stay out of the response and log.
            with self.assertLogs("prism.api", level="ERROR") as log:
                for module, path, record_id in (
                    ("request_storage", REQUESTS, receipt["request_id"]),
                    ("alert_storage", ALERTS, receipt["alert_id"]),
                ):
                    with patch(f"backend.{module}.connect_database", side_effect=fail_read):
                        response = client.get(f"{path}/{record_id}")
                    self.assert_safe_error(response, 500, "STORAGE_FAILED", record_id, str(self.settings.db_path))
                    self.assertNotIn("prohibited", response.text)
                with patch("backend.alert_storage.connect_database", side_effect=sqlite3.OperationalError(canary)):
                    response = client.get(f"{ALERTS}/{receipt['alert_id']}")
                self.assert_safe_error(response, 500, "STORAGE_FAILED", canary)
            self.assertNotIn(canary, "\n".join(log.output))
            self.assertNotIn("prohibited", "\n".join(log.output))
            self.assertNotIn(str(self.settings.db_path), "\n".join(log.output))

    def test_unreadable_stored_detail_value_returns_storage_failed(self):
        canary = "PRIVATE_UNREADABLE_EVIDENCE"
        with self.client() as client:
            with connect_database(self.settings.db_path) as connection:
                connection.execute(
                    "INSERT INTO requests (request_id, analyzed_at, mode, model_id, model_revision, provider, "
                    "classification, class_id, confidence, inference_time_ms, request_text) "
                    "VALUES ('unreadable-request', '2026-12-02T15:00:00Z', 'manual', 'ann', 'mock-ann-old', 'mock', "
                    "'normal', 'normal', 0.8, 1.2, ?)",
                    (sqlite3.Binary(canary.encode("utf-8")),),
                )
            with self.assertLogs("prism.api", level="ERROR") as log:
                response = client.get(f"{REQUESTS}/unreadable-request")
            self.assert_safe_error(response, 500, "STORAGE_FAILED", canary)
            self.assertNotIn(canary, "\n".join(log.output))
