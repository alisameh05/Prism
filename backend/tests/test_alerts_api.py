"""Public FastAPI verification for saved alert reads."""

from dataclasses import replace
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

from fastapi.testclient import TestClient
import numpy as np

from backend.config import Settings
from backend.main import create_app
from backend.storage import connect_database
from backend.tests.api_contract import published_api_validator
from backend.tests.test_bundle_and_readiness import build_valid_bundle, write_valid_sample_pack


ALERTS = "/api/v1/alerts"
REFERENCE_TIME = "2026-12-02T16:30:00Z"


class SavedAlertsApiTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.settings = Settings(
            db_path=folder / "prism.sqlite3",
            bundle_dir=folder / "bundle",
            samples_dir=folder / "samples",
        )
        self.client = self.enterContext(
            TestClient(create_app(self.settings), base_url="http://127.0.0.1:8000"),
        )

    def read_alerts(self, **params):
        response = self.client.get(ALERTS, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(set(response.json()), {"error"})
        self.assertEqual(set(response.json()["error"]), {"code", "message"})
        self.assertEqual(response.json()["error"]["code"], code)
        self.assertEqual(response.headers["cache-control"], "no-store")

    def seed_alert(
        self, connection: sqlite3.Connection, key: str, *, endpoint: str | None = None,
        timestamp: str = REFERENCE_TIME, category: str = "legacy_attack", label: str | None = "Captured label",
        provider: str = "trained", mode: str = "manual", run_id: str | None = None,
    ):
        connection.execute(
            "INSERT INTO requests (request_id, analyzed_at, mode, model_id, model_revision, provider, "
            "classification, class_id, class_label, confidence, inference_time_ms, request_text, parsed_metadata, run_id) "
            "VALUES (?, ?, ?, 'ann', 'ann-saved-revision', ?, 'malicious', ?, ?, 0.81, 1.2, 'inert request', ?, ?)",
            (f"request-{key}", timestamp, mode, provider, category, label, json.dumps({"endpoint": endpoint}), run_id),
        )
        connection.execute(
            "INSERT INTO alerts (alert_id, request_id, analyzed_at, category, endpoint, confidence, "
            "model_id, model_revision, provider, mode, run_id) "
            "VALUES (?, ?, ?, ?, ?, 0.81, 'ann', 'ann-saved-revision', ?, ?, ?)",
            (f"alert-{key}", f"request-{key}", timestamp, category, endpoint, provider, mode, run_id),
        )

    def test_empty_database_returns_default_page_and_zero_cutoff(self):
        self.assertEqual(self.read_alerts(), {
            "rows": [],
            "matching_count": 0,
            "page": 1,
            "page_size": 25,
            "total_pages": 0,
            "scope": {"from_ts": None, "to_ts": None, "provider": "trained", "run_id": None},
            "as_of_commit_seq": 0,
        })

    def test_list_matches_published_response_schema(self):
        validator = published_api_validator("SavedAlertsPage")

        validator.validate(self.read_alerts())
        with connect_database(self.settings.db_path) as connection:
            self.seed_alert(connection, "known", endpoint="/fixture", timestamp="2026-12-02T16:30:00.000999Z")
            self.seed_alert(connection, "unknown", label=None, timestamp="1990-12-31T23:59:60.125Z")
        validator.validate(self.read_alerts(
            from_ts="1990-12-31T15:59:60-08:00", to_ts="2026-12-02T16:30:00.001Z", provider="all",
        ))
        validator.validate(self.read_alerts(page=2))

    def test_exact_endpoint_selector_and_explicit_unknown_flag(self):
        with connect_database(self.settings.db_path) as connection:
            self.seed_alert(connection, "representative", provider="mock", category="other", endpoint="/Path?k=Case")
            self.seed_alert(connection, "exact", endpoint="/Path?k=Case")
            self.seed_alert(connection, "path-case", endpoint="/path?k=Case")
            self.seed_alert(connection, "query-case", endpoint="/Path?k=case")
            self.seed_alert(connection, "query-absent", endpoint="/Path")
            self.seed_alert(connection, "unknown", label=None)
        known = ["alert-query-absent", "alert-query-case", "alert-path-case", "alert-exact"]
        for selector, flag, expected in (
            (None, None, ["alert-unknown", *known]),
            (None, "true", ["alert-unknown", *known]),
            (None, "false", known),
            ("alert-representative", None, ["alert-exact"]),
            ("alert-representative", "false", ["alert-exact"]),
            ("alert-representative", "true", ["alert-unknown", "alert-exact"]),
            ("unknown", None, ["alert-unknown"]),
            ("unknown", "true", ["alert-unknown"]),
        ):
            with self.subTest(selector=selector, flag=flag):
                params = {"category": "legacy_attack"}
                if selector is not None:
                    params["endpoint"] = selector
                if flag is not None:
                    params["include_unknown_endpoint"] = flag
                page = self.read_alerts(**params)
                self.assertEqual([row["alert_id"] for row in page["rows"]], expected)
                self.assertEqual(page["matching_count"], len(expected))
        row, = self.read_alerts(endpoint="alert-representative")["rows"]
        self.assertEqual(row, {
            "alert_id": "alert-exact", "request_id": "request-exact", "category": "legacy_attack",
            "category_label": "Captured label", "analyzed_at": "2026-12-02T16:30:00.000Z",
            "endpoint": "/Path?k=Case", "confidence": 0.81, "mode": "manual", "model_id": "ann",
            "model_version": "ann-saved-revision", "source": "trained", "run_id": None,
        })
        unknown, = self.read_alerts(endpoint="unknown")["rows"]
        self.assertIsNone(unknown["endpoint"])
        self.assertIsNone(unknown["category_label"])

    def test_time_bounds_and_commit_ties_with_legacy_timestamps(self):
        with connect_database(self.settings.db_path) as connection:
            self.seed_alert(connection, "upper", timestamp="2026-12-02T16:30:00.001+00:00")
            self.seed_alert(connection, "first-tie", timestamp="2026-12-02T18:30:00+02:00")
            self.seed_alert(connection, "between", timestamp="2026-12-02T16:30:00.000999Z")
            self.seed_alert(connection, "last-tie", timestamp="2026-12-02 16:30:00")
            self.seed_alert(connection, "below", timestamp="2026-12-02T16:29:59.999999Z")
        page = self.read_alerts(from_ts="2026-12-02T17:30:00+01:00", to_ts="2026-12-02T16:30:00.001Z")
        self.assertEqual(page["scope"], {
            "from_ts": "2026-12-02T16:30:00.000Z", "to_ts": "2026-12-02T16:30:00.001Z",
            "provider": "trained", "run_id": None,
        })
        self.assertEqual([(row["alert_id"], row["analyzed_at"]) for row in page["rows"]], [
            ("alert-between", "2026-12-02T16:30:00.000999Z"),
            ("alert-last-tie", "2026-12-02T16:30:00.000Z"),
            ("alert-first-tie", "2026-12-02T16:30:00.000Z"),
        ])
        self.assertEqual(page["matching_count"], 3)
        self.assertEqual(self.read_alerts(to_ts=REFERENCE_TIME)["rows"][0]["alert_id"], "alert-below")
        self.assertEqual(self.read_alerts(from_ts="2026-12-02T16:30:00.001Z")["rows"][0]["alert_id"], "alert-upper")

    def test_offset_leap_second_bounds_keep_the_utc_second_distinct(self):
        with connect_database(self.settings.db_path) as connection:
            self.seed_alert(connection, "after-leap", timestamp="1991-01-01T00:00:00Z")
            self.seed_alert(connection, "leap", timestamp="1990-12-31T23:59:60.125Z")
            self.seed_alert(connection, "before-leap", timestamp="1990-12-31T23:59:59.999Z")
        page = self.read_alerts(from_ts="1990-12-31T15:59:60-08:00", to_ts="1991-01-01T00:00:00Z")
        self.assertEqual(page["scope"]["from_ts"], "1990-12-31T23:59:60.000Z")
        self.assertEqual([(row["alert_id"], row["analyzed_at"]) for row in page["rows"]], [
            ("alert-leap", "1990-12-31T23:59:60.125Z"),
        ])

    def test_pages_stay_pinned_as_new_rows_and_providers_commit(self):
        with connect_database(self.settings.db_path) as connection:
            self.seed_alert(connection, "first", provider="mock", endpoint="/shared")
            self.seed_alert(connection, "second", provider="mock", endpoint="/shared")
        first = self.read_alerts(page_size=1)
        self.assertEqual(first["scope"]["provider"], "mock")
        self.assertEqual(first["rows"][0]["alert_id"], "alert-second")
        self.assertEqual((first["as_of_commit_seq"], first["matching_count"], first["total_pages"]), (2, 2, 2))

        with connect_database(self.settings.db_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            self.seed_alert(connection, "newest-and-representative", endpoint="/shared")
            self.assertEqual(self.read_alerts(page_size=1), first)
        pin = {"as_of_commit_seq": first["as_of_commit_seq"], "page_size": 1}
        second = self.read_alerts(page=2, **pin)
        self.assertEqual(second["scope"]["provider"], "mock")
        self.assertEqual(second["rows"][0]["alert_id"], "alert-first")
        self.assertEqual((second["page"], second["page_size"], second["matching_count"], second["total_pages"]), (2, 1, 2, 2))
        past_end = self.read_alerts(page=3, **pin)
        self.assertEqual(past_end, {**second, "page": 3, "rows": []})
        self.assertEqual(self.read_alerts(page=2, endpoint="alert-newest-and-representative", **pin), second)

        refreshed = self.read_alerts(page_size=100)
        self.assertEqual(refreshed["scope"]["provider"], "trained")
        self.assertEqual(refreshed["rows"][0]["alert_id"], "alert-newest-and-representative")
        self.assertEqual(refreshed["as_of_commit_seq"], 3)
        self.assertEqual(refreshed["page_size"], 100)
        self.assertEqual(self.read_alerts(provider="all")["matching_count"], 3)
        self.assertEqual(self.read_alerts(provider="mock")["matching_count"], 2)
        self.assertEqual(self.read_alerts(as_of_commit_seq=0)["total_pages"], 0)

    def test_errors_never_echo_input_or_sqlite_diagnostics(self):
        endpoint = "/PRIVATE_ENDPOINT_CANARY?q=INERT"
        with connect_database(self.settings.db_path) as connection:
            self.seed_alert(connection, "unknown")
            self.seed_alert(connection, "known", endpoint=endpoint)
        invalid_queries = (
            {"endpoint": endpoint}, {"endpoint": ""}, {"endpoint": "alert-unknown"},
            {"endpoint": "unknown", "include_unknown_endpoint": "false"}, {"include_unknown_endpoint": "yes"},
            {"page": "0"}, {"page": "1.0"}, {"page": "١"}, {"page_size": "101"},
            {"page": "9223372036854775808", "page_size": "100"}, {"as_of_commit_seq": "-1"},
            {"as_of_commit_seq": "3"}, {"provider": "other"}, {"category": " "}, {"run_id": ""},
            {"from_ts": "2026-12-02T16:30:00"}, {"from_ts": "2026-12-02T16:30:00.1234Z"},
            {"from_ts": "2026-12-02T16:30:00+01:60"}, {"from_ts": "2026-02-30T16:30:00Z"},
            {"from_ts": "1990-12-31T22:59:60Z"}, {"from_ts": "2026-12-31T23:59:60Z"},
            {"from_ts": "0001-01-01T00:00:00+01:00"},
            {"from_ts": REFERENCE_TIME, "to_ts": "2026-12-02T17:30:00+01:00"},
            {"from_ts": REFERENCE_TIME, "to_ts": "2026-12-02T16:29:59Z"}, {"extra": endpoint},
        )
        with self.assertLogs("prism.api") as captured:
            for params in invalid_queries:
                with self.subTest(params=params):
                    response = self.client.get(ALERTS, params=params)
                    self.assert_error(response, 422, "INVALID_INPUT")
                    self.assertNotIn("PRIVATE_ENDPOINT_CANARY", response.text)
            for slashes in ("/", "///"):
                response = self.client.get(ALERTS + slashes, params={"endpoint": endpoint}, follow_redirects=False)
                self.assert_error(response, 422, "INVALID_INPUT")
                self.assertNotIn("location", response.headers)
                self.assertNotIn("PRIVATE_ENDPOINT_CANARY", response.text)
            for key, value in {
                "from_ts": REFERENCE_TIME, "to_ts": REFERENCE_TIME, "provider": "all", "run_id": "run-1",
                "as_of_commit_seq": "0", "category": "legacy_attack", "endpoint": "alert-known",
                "include_unknown_endpoint": "true", "page": "1", "page_size": "1",
            }.items():
                with self.subTest(repeated=key):
                    self.assert_error(self.client.get(ALERTS, params=[(key, value), (key, value)]), 422, "INVALID_INPUT")
            for params in ({"endpoint": "alert-missing"}, {"run_id": "run-missing", "provider": "all"}):
                response = self.client.get(ALERTS, params=params)
                self.assert_error(response, 404, "RECORD_NOT_FOUND")
                self.assertNotIn(next(iter(params.values())), response.text)
            with connect_database(self.settings.db_path) as connection:
                connection.execute('ALTER TABLE alerts RENAME TO "PRIVATE_ENDPOINT_CANARY"')
            response = self.client.get(ALERTS, params={"endpoint": "alert-known"})
            self.assert_error(response, 500, "STORAGE_FAILED")
            self.assertNotIn("PRIVATE_ENDPOINT_CANARY", response.text)
            self.assertNotIn(str(self.settings.db_path), response.text)
        self.assertNotIn("PRIVATE_ENDPOINT_CANARY", "\n".join(captured.output))
        self.assertNotIn(str(self.settings.db_path), "\n".join(captured.output))

    def test_real_saves_across_modes_and_failed_or_normal_saves(self):
        manifest = build_valid_bundle(self.settings.bundle_dir, bias=np.array([0.0, 1.0]))
        write_valid_sample_pack(self.settings.samples_dir, manifest, samples=[
            {"sample_id": "sample-normal", "class_id": "normal", "request_text": "GET /fixture HTTP/1.1"},
            {"sample_id": "sample-malicious", "class_id": "sql_injection", "request_text": "inert sample"},
        ])
        settings = replace(self.settings, allow_mocks=True)
        with TestClient(create_app(settings), base_url="http://127.0.0.1:8000") as client:
            model_id = "logistic_regression"
            manual = client.post("/api/v1/predictions", json={
                "model_id": model_id, "request_text": "GET /Manual?name=Fixture HTTP/1.1",
            })
            self.assertEqual(manual.status_code, 200, manual.text)
            manual_receipt = manual.json()["save_receipt"]
            self.assertEqual(manual_receipt["save_status"], "saved")

            simulation_path = "/api/v1/runs/simulation"
            simulation = client.post(simulation_path, json={
                "operation_key": "alert-simulation", "model_id": model_id, "expected_model_version": "lr-fixture-1",
                "expected_source": "trained", "requests_per_second": 10,
            })
            self.assertEqual(simulation.status_code, 201, simulation.text)
            simulation_id = simulation.json()["run_id"]
            self.assertEqual(self.wait_for_completed(client, f"{simulation_path}/{simulation_id}")["saved_count"], 2)

            stage = client.post("/api/v1/bulk/validate", headers={"content-type": "text/csv"}, content=(
                "request\nGET /sample HTTP/1.1\nGET /health HTTP/1.1\n"
            ))
            self.assertEqual(stage.status_code, 200, stage.text)
            bulk_path = "/api/v1/runs/bulk"
            bulk = client.post(bulk_path, json={
                "operation_key": "alert-bulk", "staging_id": stage.json()["staging_id"],
                "model_id": "ann", "expected_model_version": "mock-ann-v1", "expected_source": "mock",
            })
            self.assertEqual(bulk.status_code, 201, bulk.text)
            bulk_id = bulk.json()["run_id"]
            bulk_attack, bulk_normal = self.wait_for_completed(client, f"{bulk_path}/{bulk_id}")["items"]["rows"]
            self.assertEqual(bulk_normal["prediction"]["classification"], "normal")
            self.assertEqual(bulk_normal["save_state"], "saved")
            self.assertIsNone(bulk_normal["alert_id"])

            with connect_database(settings.db_path) as connection:
                connection.execute("""CREATE TRIGGER reject_alert_save AFTER INSERT ON alerts
                    BEGIN SELECT RAISE(ABORT, 'PRIVATE_ROLLBACK_CANARY'); END""")
            with self.assertLogs("prism.api", level="WARNING") as captured:
                failed = client.post("/api/v1/predictions", json={
                    "model_id": model_id, "request_text": "GET /PRIVATE_ROLLBACK_CANARY HTTP/1.1",
                })
            self.assertEqual(failed.status_code, 200, failed.text)
            self.assertEqual(failed.json()["classification"], "malicious")
            self.assertEqual(failed.json()["save_receipt"]["save_status"], "failed")
            self.assertNotIn("PRIVATE_ROLLBACK_CANARY", failed.text)
            self.assertNotIn("PRIVATE_ROLLBACK_CANARY", "\n".join(captured.output))

        # The listing client has no loaded model artifacts. It reads the captured identities from SQLite.
        page = self.read_alerts(provider="all")
        published_api_validator("SavedAlertsPage").validate(page)
        self.assertEqual((page["matching_count"], page["as_of_commit_seq"]), (4, 5))
        self.assertCountEqual([row["mode"] for row in page["rows"]], ["manual", "simulation", "simulation", "bulk"])
        manual_row = next(row for row in page["rows"] if row["mode"] == "manual")
        self.assertEqual((manual_row["request_id"], manual_row["alert_id"]),
                         (manual_receipt["request_id"], manual_receipt["alert_id"]))
        bulk_page = self.read_alerts(run_id=bulk_id, category="malicious")
        self.assertEqual(bulk_page["scope"]["provider"], "mock")
        bulk_row, = bulk_page["rows"]
        self.assertEqual((bulk_row["request_id"], bulk_row["alert_id"], bulk_row["model_version"], bulk_row["source"]),
                         (bulk_attack["request_id"], bulk_attack["alert_id"], "mock-ann-v1", "mock"))
        self.assertEqual(self.read_alerts(run_id=bulk_id, provider="trained")["total_pages"], 0)
        simulation_page = self.read_alerts(run_id=simulation_id, category="sql_injection", endpoint="unknown")
        simulation_row, = simulation_page["rows"]
        self.assertEqual(simulation_page["scope"]["provider"], "trained")
        self.assertEqual((simulation_row["run_id"], simulation_row["mode"], simulation_row["category_label"]),
                         (simulation_id, "simulation", "SQL Injection"))
        self.assertEqual(self.read_alerts(run_id=simulation_id, category="malicious")["matching_count"], 0)

    def wait_for_completed(self, client, path):
        deadline = monotonic() + 5
        while True:
            response = client.get(path)
            self.assertEqual(response.status_code, 200, response.text)
            snapshot = response.json()
            if snapshot["state"] == "completed":
                return snapshot
            self.assertIn(snapshot["state"], {"starting", "running"})
            self.assertLess(monotonic(), deadline, "Run did not complete")
            sleep(0.01)

    def test_reopen_adds_the_alert_index_without_changing_saved_records(self):
        with connect_database(self.settings.db_path) as connection:
            connection.execute("DROP INDEX alerts_time_category_endpoint_idx")
            self.seed_alert(connection, "before-index", endpoint="/previous")
        before = self.read_alerts()
        with TestClient(create_app(self.settings), base_url="http://127.0.0.1:8000") as restarted:
            response = restarted.get(ALERTS)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), before)
            with connect_database(self.settings.db_path, read_only=True) as connection:
                columns = connection.execute("PRAGMA index_xinfo(alerts_time_category_endpoint_idx)").fetchall()
                self.assertEqual([(row[2], row[3]) for row in columns if row[5]],
                                 [("analyzed_at", 1), ("category", 0), ("endpoint", 0)])
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
