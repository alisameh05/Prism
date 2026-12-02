"""Public FastAPI verification for committed Request History."""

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
from backend.tests.test_bundle_and_readiness import build_valid_bundle, write_valid_sample_pack


QUERY = "/api/v1/requests/query"
TIME = "2026-12-02T16:30:00Z"


class RequestHistoryApiTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.settings = Settings(
            db_path=folder / "prism.sqlite3", bundle_dir=folder / "bundle", samples_dir=folder / "samples",
        )
        self.client = self.enterContext(TestClient(create_app(self.settings), base_url="http://127.0.0.1:8000"))

    def query(self, **filters):
        response = self.client.post(QUERY, json=filters)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(set(response.json()), {"error"})
        self.assertEqual(set(response.json()["error"]), {"code", "message"})
        self.assertEqual(response.json()["error"]["code"], code)
        self.assertEqual(response.headers["cache-control"], "no-store")

    def seed_request(
        self, db: sqlite3.Connection, request_id, *, text="Inert request", metadata=None, timestamp=TIME,
        source="trained", verdict="normal", class_id="normal", label=None, revision="ann-r1",
        confidence=0.8, duration=1.2, cursor=None, model_name=None,
    ):
        db.execute(
            "INSERT INTO requests (commit_cursor, request_id, analyzed_at, mode, model_id, model_revision, provider, "
            "classification, class_id, class_label, confidence, inference_time_ms, request_text, parsed_metadata, "
            "model_name, reference_label) VALUES (?, ?, ?, 'manual', 'ann', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'fixture-reference')",
            (cursor, request_id, timestamp, revision, source, verdict, class_id, label, confidence, duration, text,
             json.dumps(metadata) if metadata is not None else None, model_name),
        )

    def matching_ids(self, **filters):
        return [row["request_id"] for row in self.query(**filters)["rows"]]

    def test_empty_database_returns_default_page_and_zero_cutoff(self):
        self.assertEqual(self.query(), {
            "rows": [], "matching_count": 0, "page": 1, "page_size": 25, "total_pages": 0,
            "scope": {"from_ts": None, "to_ts": None, "provider": "trained", "run_id": None},
            "as_of_commit_seq": 0,
        })

    def test_search_matches_literal_text_or_endpoint_with_ascii_case_folding(self):
        with connect_database(self.settings.db_path) as db:
            self.seed_request(db, "req-text", text="Fixture's A%_ CAFÉ")
            self.seed_request(db, "req-endpoint", metadata={"endpoint": "/CaFÉ/Fixture's-A%_"})
            self.seed_request(db, "req-wildcards", text="Fixture's ABC CAFÉ")
            self.seed_request(db, "req-different-unicode", text="FIxture's a%_ café")
            self.seed_request(db, "req-byte-limit", text="é" * 512)
        for search, ids in (
            ("  FIXTURE'S A%_ CaFÉ\t", ["req-text"]),
            ("  /CAfÉ/fixture's-a%_ ", ["req-endpoint"]),
            ("%_", ["req-different-unicode", "req-endpoint", "req-text"]),
            ("café", ["req-different-unicode"]),
            ("e\u0301", []),
            ("é" * 512, ["req-byte-limit"]),
        ):
            with self.subTest(search=search[:50]):
                self.assertEqual(self.matching_ids(search=search), ids)
        self.assertEqual(self.query(search=" \t\r\n "), self.query())

    def test_summary_uses_captured_values_and_malicious_class_ids(self):
        with connect_database(self.settings.db_path) as db:
            self.seed_request(db, "req-old", revision="ann-r1", verdict="malicious", class_id="retired_attack",
                              label="Retired label", model_name="ANN demo edition",
                              metadata={"method": "POST", "endpoint": "/fixture"})
            self.seed_request(db, "req-new", revision="ann-r2")
        self.assertEqual(self.query()["rows"], [
            {
                "request_id": "req-new", "analyzed_at": "2026-12-02T16:30:00.000Z", "method": "UNKNOWN",
                "endpoint": None, "mode": "manual", "model_id": "ann", "model_name": "Artificial Neural Network",
                "model_version": "ann-r2", "source": "trained", "verdict": "normal", "class_id": "normal",
                "class_label": None, "confidence": 0.8, "inference_time_ms": 1.2, "run_id": None,
            },
            {
                "request_id": "req-old", "analyzed_at": "2026-12-02T16:30:00.000Z", "method": "POST",
                "endpoint": "/fixture", "mode": "manual", "model_id": "ann", "model_name": "ANN demo edition",
                "model_version": "ann-r1", "source": "trained", "verdict": "malicious", "class_id": "retired_attack",
                "class_label": "Retired label", "confidence": 0.8, "inference_time_ms": 1.2, "run_id": None,
            },
        ])
        self.assertEqual(self.matching_ids(category="retired_attack"), ["req-old"])
        self.assertEqual(self.matching_ids(category="Retired label"), [])
        self.assertEqual(self.matching_ids(category="RETIRED_ATTACK"), [])
        self.assertEqual(self.matching_ids(category="normal"), [])
        self.assertEqual(self.matching_ids(category="retired_attack", verdict="normal"), [])

    def test_all_sorts_break_ties_by_descending_commit_sequence(self):
        with connect_database(self.settings.db_path) as db:
            self.seed_request(db, "req-high", timestamp="2026-12-02T16:30:00.1Z", confidence=0.9, duration=5)
            self.seed_request(db, "req-first-tie", timestamp="2026-12-02T18:30:00+02:00")
            self.seed_request(db, "req-last-tie", timestamp="2026-12-02 16:30:00")
            self.seed_request(db, "req-low", timestamp="2026-12-02T16:29:59.999999Z", confidence=0.7, duration=0.1)
        for sort in ("timestamp", "confidence", "inference_time_ms"):
            with self.subTest(sort=sort):
                self.assertEqual(self.matching_ids(sort_by=sort, sort_order="asc"),
                                 ["req-low", "req-last-tie", "req-first-tie", "req-high"])
                self.assertEqual(self.matching_ids(sort_by=sort, sort_order="desc"),
                                 ["req-high", "req-last-tie", "req-first-tie", "req-low"])
        self.assertEqual(self.matching_ids(), ["req-high", "req-last-tie", "req-first-tie", "req-low"])

    def test_date_bounds_normalize_offsets_and_keep_legacy_precision(self):
        with connect_database(self.settings.db_path) as db:
            self.seed_request(db, "req-before", timestamp="2026-12-02T16:29:59.999999Z")
            self.seed_request(db, "req-lower", timestamp="2026-12-02 16:30:00")
            self.seed_request(db, "req-between", timestamp="2026-12-02T16:30:00.000999Z")
            self.seed_request(db, "req-upper", timestamp="2026-12-02T11:30:00.001-05:00")
        page = self.query(from_ts="2026-12-02T17:30:00+01:00", to_ts="2026-12-02T16:30:00.001Z")
        self.assertEqual(page["scope"], {
            "from_ts": "2026-12-02T16:30:00.000Z", "to_ts": "2026-12-02T16:30:00.001Z",
            "provider": "trained", "run_id": None,
        })
        self.assertEqual([(row["request_id"], row["analyzed_at"]) for row in page["rows"]], [
            ("req-between", "2026-12-02T16:30:00.000999Z"), ("req-lower", "2026-12-02T16:30:00.000Z"),
        ])
        self.assertEqual(self.matching_ids(to_ts=TIME), ["req-before"])
        self.assertEqual(self.matching_ids(from_ts="2026-12-02T16:30:00.001Z"), ["req-upper"])

    def test_pinned_pages_keep_the_population_and_count_across_concurrent_writes(self):
        with connect_database(self.settings.db_path) as db:
            self.seed_request(db, "req-first", source="mock", confidence=0.6)
            self.seed_request(db, "req-second", source="mock", confidence=0.9)
        sort = {"sort_by": "confidence", "sort_order": "asc", "page_size": 1}
        first = self.query(**sort)
        self.assertEqual((first["as_of_commit_seq"], first["matching_count"], first["total_pages"]), (2, 2, 2))
        self.assertEqual(first["rows"][0]["request_id"], "req-first")
        self.assertEqual(first["scope"]["provider"], "mock")

        with connect_database(self.settings.db_path) as writer:
            writer.execute("BEGIN IMMEDIATE")
            self.seed_request(writer, "req-newest", confidence=0.1)
            self.assertEqual(self.query(**sort), first)
        pin = {**sort, "as_of_commit_seq": first["as_of_commit_seq"]}
        second = self.query(page=2, **pin)
        self.assertEqual(second["scope"]["provider"], "mock")
        self.assertEqual(second["rows"][0]["request_id"], "req-second")
        self.assertEqual((second["page"], second["page_size"], second["matching_count"], second["total_pages"]), (2, 1, 2, 2))
        self.assertEqual(self.query(page=3, **pin), {**second, "page": 3, "rows": []})
        self.assertEqual(self.query(page=2**63, **pin), {**second, "page": 2**63, "rows": []})

        refreshed = self.query(page_size=100)
        self.assertEqual((refreshed["scope"]["provider"], refreshed["as_of_commit_seq"], refreshed["page_size"]),
                         ("trained", 3, 100))
        self.assertEqual(self.matching_ids(), ["req-newest"])
        self.assertEqual(self.matching_ids(provider="mock"), ["req-second", "req-first"])
        self.assertEqual(self.matching_ids(provider="all"), ["req-newest", "req-second", "req-first"])
        self.assertEqual(self.query(as_of_commit_seq=0)["total_pages"], 0)
        empty = self.query(from_ts="2026-12-03T00:00:00Z", category="unused")
        self.assertEqual((empty["scope"]["provider"], empty["matching_count"], empty["as_of_commit_seq"]), ("trained", 0, 3))

    def test_invalid_queries_use_safe_errors_and_keep_values_out_of_diagnostics(self):
        canary = "PRIVATE_QUERY_CANARY"
        for request in (
            self.client.post(QUERY, content="{}"),
            self.client.post(QUERY, headers={"content-type": "text/plain"}, content=canary),
        ):
            self.assert_error(request, 415, "UNSUPPORTED_MEDIA_TYPE")
        headers = {"content-type": "application/json; charset=utf-8"}
        malformed = (b"", b'{"search":', b'{"search":"\xff"}', b'{"page":NaN}')
        for content in malformed:
            self.assert_error(self.client.post(QUERY, headers=headers, content=content), 400, "INVALID_JSON")
        for query in (
            [], None, "string", {"search": 1}, {"search": " " * 1025}, {"search": "é" * 513},
            {"mode": "automatic"}, {"model_id": canary}, {"verdict": "legitimate"}, {"category": " "},
            {"provider": "active"}, {"run_id": ""}, {"sort_by": canary}, {"sort_order": "DESC"},
            {"page": 0}, {"page": "1"}, {"page": True}, {"page": 1.0}, {"page": 2**63 + 1, "page_size": 1},
            {"page_size": 0}, {"page_size": 101}, {"as_of_commit_seq": -1}, {"as_of_commit_seq": 1},
            {"as_of_commit_seq": 2**63}, {"as_of_commit_seq": 0.0},
            {"from_ts": "2026-12-02T16:30:00"}, {"to_ts": "2026-12-02T16:30:00.1234Z"},
            {"from_ts": "2026-02-30T00:00:00Z"}, {"from_ts": "2026-12-02T16:30:00+01:60"},
            {"from_ts": TIME, "to_ts": "2026-12-02T18:30:00+02:00"},
            {"from_ts": TIME, "to_ts": "2026-12-02T16:29:59Z"}, {"extra": canary},
        ):
            with self.subTest(query=repr(query)[:66]):
                response = self.client.post(QUERY, headers=headers, content=json.dumps(query))
                self.assert_error(response, 422, "INVALID_INPUT")
                self.assertNotIn(canary, response.text)
        for content in (
            '{"search":"PRIVATE_QUERY_CANARY","sear\\u0063h":"fixture"}', '{"page":1,"page":1}',
            '{"search":"\\ud800"}', '{"page":' + '9' * 5000 + '}',
        ):
            response = self.client.post(QUERY, headers=headers, content=content)
            self.assert_error(response, 422, "INVALID_INPUT")
            self.assertNotIn(canary, response.text)
        for path in (QUERY, QUERY + "/", QUERY + "///"):
            response = self.client.post(path, params={"search": canary}, json={}, follow_redirects=False)
            self.assert_error(response, 422, "INVALID_INPUT")
            self.assertNotIn("location", response.headers)
            self.assertNotIn(canary, response.text)
        missing = self.client.post(QUERY, json={"run_id": canary, "provider": "all"})
        self.assert_error(missing, 404, "RECORD_NOT_FOUND")
        self.assertNotIn(canary, missing.text)

        with connect_database(self.settings.db_path) as db:
            db.execute(f'ALTER TABLE requests RENAME TO "{canary}"')
        with self.assertLogs("prism.api", level="ERROR") as captured:
            failed = self.client.post(QUERY, json={"search": canary})
        self.assert_error(failed, 500, "STORAGE_FAILED")
        for value in (canary, str(self.settings.db_path)):
            self.assertNotIn(value, failed.text)
            self.assertNotIn(value, "\n".join(captured.output))

    def test_versioned_boundary_checks_host_and_supplied_origin(self):
        self.assert_error(self.client.post(QUERY, headers={"host": "invalid.test"}, json={}), 400, "INVALID_HOST")
        self.assert_error(self.client.post(QUERY, headers={"origin": "http://other.test"}, json={}),
                          403, "ORIGIN_FORBIDDEN")
        allowed = self.client.post(QUERY, headers={"origin": self.settings.allowed_origin}, json={})
        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertEqual(allowed.headers["cache-control"], "no-store")

    def test_queries_saved_predictions_from_all_modes_after_models_become_unavailable(self):
        manifest = build_valid_bundle(self.settings.bundle_dir, bias=np.array([0.0, 1.0]))
        write_valid_sample_pack(self.settings.samples_dir, manifest, samples=[
            {"sample_id": "sample-normal", "class_id": "normal", "request_text": "GET /fixture HTTP/1.1"},
            {"sample_id": "sample-malicious", "class_id": "sql_injection", "request_text": "inert sample"},
        ])
        settings = replace(self.settings, allow_mocks=True)
        with TestClient(create_app(settings), base_url="http://127.0.0.1:8000") as writer:
            model_id = "logistic_regression"
            manual = writer.post("/api/v1/predictions", json={
                "model_id": model_id, "request_text": "GET /Manual?private=Fixture HTTP/1.1",
            })
            self.assertEqual(manual.status_code, 200, manual.text)
            receipt = manual.json()["save_receipt"]
            self.assertEqual(receipt["save_status"], "saved")

            simulation = writer.post("/api/v1/runs/simulation", json={
                "operation_key": "history-simulation", "model_id": model_id,
                "expected_model_version": "lr-fixture-1", "expected_source": "trained", "requests_per_second": 10,
            })
            self.assertEqual(simulation.status_code, 201, simulation.text)
            simulation_id = simulation.json()["run_id"]
            self.assertEqual(self.wait_for_run(writer, "simulation", simulation_id)["saved_count"], 2)

            staged = writer.post("/api/v1/bulk/validate", headers={"content-type": "text/csv"},
                                 content="request\nGET /sample HTTP/1.1\nGET /health HTTP/1.1\n")
            self.assertEqual(staged.status_code, 200, staged.text)
            bulk = writer.post("/api/v1/runs/bulk", json={
                "operation_key": "history-bulk", "staging_id": staged.json()["staging_id"],
                "model_id": "ann", "expected_model_version": "mock-ann-v1", "expected_source": "mock",
            })
            self.assertEqual(bulk.status_code, 201, bulk.text)
            bulk_id = bulk.json()["run_id"]
            bulk_samples = self.wait_for_run(writer, "bulk", bulk_id)["items"]["rows"]

            with connect_database(settings.db_path) as db:
                db.execute("""CREATE TRIGGER reject_history_save AFTER INSERT ON alerts
                    BEGIN SELECT RAISE(ABORT, 'PRIVATE_FAILED_SAVE'); END""")
            with self.assertLogs("prism.api", level="ERROR") as captured:
                failed = writer.post("/api/v1/predictions", json={
                    "model_id": model_id, "request_text": "GET /PRIVATE_FAILED_SAVE HTTP/1.1",
                })
            self.assertEqual(failed.status_code, 200, failed.text)
            self.assertEqual(failed.json()["save_receipt"]["save_status"], "failed")
            self.assertNotIn("PRIVATE_FAILED_SAVE", "\n".join(captured.output))

        models = self.client.get("/api/v1/models").json()["models"]
        self.assertTrue(all(model["status"] == "unavailable" for model in models))
        history = self.query(provider="all")
        self.assertEqual((history["as_of_commit_seq"], history["matching_count"]), (5, 5))
        self.assertCountEqual([row["mode"] for row in history["rows"]],
                              ["manual", "simulation", "simulation", "bulk", "bulk"])
        with connect_database(self.settings.db_path, read_only=True) as db:
            self.assertCountEqual(db.execute("SELECT model_name FROM requests").fetchall(),
                                  [("Logistic Regression",)] * 3 + [("Artificial Neural Network",)] * 2)
        self.assertEqual(self.matching_ids(provider="all", search="PRIVATE_FAILED_SAVE"), [])
        self.assertEqual(self.matching_ids(
            search="private=fixture", mode="manual", model_id="logistic_regression",
            verdict="malicious", category="sql_injection",
        ), [receipt["request_id"]])
        self.assertEqual(self.matching_ids(search="private=fixture", mode="simulation"), [])
        self.assertEqual(self.matching_ids(search="private=fixture", model_id="decision_tree"), [])
        self.assertEqual(self.matching_ids(search="private=fixture", provider="mock"), [])

        saved_bulk = self.query(run_id=bulk_id, mode="bulk", model_id="ann")
        self.assertEqual(saved_bulk["scope"]["provider"], "mock")
        self.assertCountEqual([row["request_id"] for row in saved_bulk["rows"]],
                              [sample["request_id"] for sample in bulk_samples])
        normal_bulk, = self.query(run_id=bulk_id, verdict="normal")["rows"]
        self.assertEqual((normal_bulk["endpoint"], normal_bulk["source"], normal_bulk["model_version"]),
                         ("/health", "mock", "mock-ann-v1"))
        empty = self.query(run_id=bulk_id, provider="trained")
        self.assertEqual((empty["scope"]["provider"], empty["matching_count"], empty["total_pages"]), ("trained", 0, 0))
        self.assertEqual(self.query(run_id=bulk_id, provider="all")["matching_count"], 2)
        self.assertEqual(self.query(run_id=bulk_id, category="missing")["scope"]["provider"], "mock")

        saved_simulation = self.query(run_id=simulation_id, category="sql_injection")
        self.assertEqual((saved_simulation["scope"]["provider"], saved_simulation["matching_count"]), ("trained", 2))
        self.assertTrue(all(row["run_id"] == simulation_id for row in saved_simulation["rows"]))

    def wait_for_run(self, client, mode, run_id):
        deadline = monotonic() + 5
        while True:
            response = client.get(f"/api/v1/runs/{mode}/{run_id}")
            self.assertEqual(response.status_code, 200, response.text)
            snapshot = response.json()
            if snapshot["state"] == "completed":
                return snapshot
            self.assertIn(snapshot["state"], {"starting", "running"})
            self.assertLess(monotonic(), deadline, "Run did not complete")
            sleep(0.01)

    def test_indexes_on_fresh_and_reopened_database_preserve_ids_cursor_and_alert_links(self):
        indexes = {
            "requests_time_commit_idx": [("analyzed_at", 1), ("commit_cursor", 1)],
            "requests_mode_model_class_idx": [("mode", 0), ("model_id", 0), ("classification", 0), ("class_label", 0)],
            "requests_run_commit_idx": [("run_id", 0), ("commit_cursor", 1)],
        }
        with connect_database(self.settings.db_path) as db:
            self.assert_request_indexes(db, indexes)
            for index in indexes:
                db.execute(f"DROP INDEX {index}")
            db.execute("CREATE INDEX requests_analyzed_at_idx ON requests(analyzed_at)")
            db.execute("CREATE INDEX requests_run_cursor_idx ON requests(run_id, commit_cursor)")
            self.seed_request(db, "req-with-alert", verdict="malicious", class_id="old_attack", cursor=7)
            self.seed_request(db, "req-after-gap", cursor=15)
            db.execute(
                "INSERT INTO alerts (alert_id, request_id, analyzed_at, category, confidence, "
                "model_id, model_revision, provider, mode) "
                "VALUES ('alt-linked', 'req-with-alert', ?, 'old_attack', 0.8, 'ann', 'ann-r1', 'trained', 'manual')",
                (TIME,),
            )
        before = self.query()
        self.assertEqual(before["as_of_commit_seq"], 15)
        self.assertEqual(self.matching_ids(as_of_commit_seq=7), ["req-with-alert"])
        alert_response = self.client.get("/api/v1/alerts")
        self.assertEqual(alert_response.status_code, 200, alert_response.text)
        alert, = alert_response.json()["rows"]
        self.assertEqual((alert["alert_id"], alert["request_id"]), ("alt-linked", "req-with-alert"))

        with connect_database(self.settings.db_path) as db:
            db.execute("ALTER TABLE requests DROP COLUMN model_name")
            db.execute("PRAGMA user_version = 7")

        with TestClient(create_app(self.settings), base_url="http://127.0.0.1:8000") as restarted:
            history = restarted.post(QUERY, json={})
            self.assertEqual(history.status_code, 200, history.text)
            self.assertEqual(history.json(), before)
            pinned = restarted.post(QUERY, json={"as_of_commit_seq": 7})
            self.assertEqual(pinned.json()["rows"], [before["rows"][1]])
            self.assertEqual(restarted.get("/api/v1/alerts").json(), alert_response.json())
            with connect_database(self.settings.db_path, read_only=True) as db:
                self.assert_request_indexes(db, indexes)
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def assert_request_indexes(self, db, indexes):
        for index, columns in indexes.items():
            with self.subTest(index=index):
                info = db.execute(f"PRAGMA index_xinfo({index})").fetchall()
                self.assertEqual([(row[2], row[3]) for row in info if row[5]], columns)
