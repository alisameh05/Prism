from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.storage import SCHEMA_VERSION, StorageError, connect_database, initialize_database


class TestDurableStorage(unittest.TestCase):
    def test_schema_v1_migrates_without_losing_requests_or_commit_cursor(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.sqlite3"
            legacy = sqlite3.connect(path)
            try:
                connection = legacy
                connection.execute(
                    "CREATE TABLE requests (commit_cursor INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "request_id TEXT NOT NULL UNIQUE, analyzed_at TEXT NOT NULL, mode TEXT NOT NULL, "
                    "model_id TEXT NOT NULL, model_revision TEXT NOT NULL, provider TEXT NOT NULL, "
                    "classification TEXT NOT NULL, class_id TEXT NOT NULL, confidence REAL NOT NULL, "
                    "inference_time_ms REAL NOT NULL, request_text TEXT NOT NULL, parsed_metadata TEXT, "
                    "reference_label TEXT, run_id TEXT)"
                )
                connection.execute(
                    "INSERT INTO requests (request_id, analyzed_at, mode, model_id, model_revision, "
                    "provider, classification, class_id, confidence, inference_time_ms, request_text) "
                    "VALUES ('req_prior_b1', '2026-01-01T00:00:00Z', 'manual', 'ann', 'ann-old', "
                    "'trained', 'normal', 'normal', 0.9, 2.0, 'GET /prior HTTP/1.1')"
                )
                connection.commit()
                connection.execute("PRAGMA user_version = 1")
            finally:
                legacy.close()

            initialize_database(path)

            with connect_database(path) as connection:
                row = connection.execute(
                    "SELECT commit_cursor, request_id, class_label FROM requests WHERE request_id = 'req_prior_b1'"
                ).fetchone()
                version = connection.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(row, (1, "req_prior_b1", None))
        self.assertEqual(version, SCHEMA_VERSION)

    def test_fastapi_startup_reconciles_before_first_request_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "prism.sqlite3"
            settings = Settings(db_path=path)
            initialize_database(path)
            active_states = ("starting", "running", "pausing", "paused", "stopping")
            terminal_states = ("stopped", "completed", "interrupted", "failed")
            timestamp = "2026-01-01T00:00:00Z"

            with connect_database(path) as connection:
                for state in active_states + terminal_states:
                    run_id = f"run_{state}"
                    saved_count = int(state == "paused")
                    connection.execute(
                        "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, "
                        "provider, bundle_id, state, saved_count, created_at, updated_at) "
                        "VALUES (?, 'simulation', '{\"source\":\"held-out\"}', 'ann', 'ann-r1', "
                        "'trained', 'bundle-r1', ?, ?, ?, ?)",
                        (run_id, state, saved_count, timestamp, timestamp),
                    )

                connection.execute(
                    "INSERT INTO requests (request_id, analyzed_at, mode, model_id, model_revision, "
                    "provider, classification, class_id, confidence, inference_time_ms, request_text, run_id) "
                    "VALUES ('req_saved', ?, 'simulation', 'ann', 'ann-r1', 'trained', 'malicious', "
                    "'malicious', 0.9, 2.5, 'GET /saved HTTP/1.1', 'run_paused')",
                    (timestamp,),
                )
                connection.execute(
                    "INSERT INTO alerts (alert_id, request_id, analyzed_at, category, confidence, "
                    "model_id, model_revision, provider, mode, run_id) "
                    "VALUES ('alert_saved', 'req_saved', ?, 'malicious', 0.9, 'ann', 'ann-r1', "
                    "'trained', 'simulation', 'run_paused')",
                    (timestamp,),
                )
                connection.execute(
                    "INSERT INTO run_items (run_item_id, run_id, record_number, validation_state, "
                    "inference_state, save_state, reference_label, reference_class_id, "
                    "evaluation_eligible, request_id, alert_id) "
                    "VALUES ('item_saved', 'run_paused', 1, 'valid', 'succeeded', 'saved', "
                    "'malicious', 'malicious', 1, 'req_saved', 'alert_saved')"
                )
                connection.execute(
                    "INSERT INTO operation_keys (operation_key, input_identity, expected_model_id, "
                    "expected_model_revision, expected_provider, state, request_id, alert_id, run_id, "
                    "receipt_data, created_at, updated_at) VALUES "
                    "('op_active', 'sha256:active', 'ann', 'ann-r1', 'trained', 'active', NULL, NULL, NULL, NULL, ?, ?), "
                    "('op_committed', 'sha256:saved', 'ann', 'ann-r1', 'trained', 'committed', "
                    "'req_saved', 'alert_saved', 'run_paused', '{\"saveStatus\":\"saved\"}', ?, ?), "
                    "('op_interrupted', 'sha256:old', 'ann', 'ann-r1', 'trained', 'interrupted', NULL, NULL, NULL, NULL, ?, ?)",
                    (timestamp, timestamp, timestamp, timestamp, timestamp, timestamp),
                )

            def recovery_app():
                app = create_app(settings)

                @app.get("/api/v1/recovery-observation")
                async def recovery_observation():
                    with connect_database(path) as connection:
                        runs = connection.execute(
                            "SELECT run_id, state, updated_at, saved_count, input_source, model_id, "
                            "model_revision, provider, bundle_id "
                            "FROM runs ORDER BY run_id"
                        ).fetchall()
                        operations = connection.execute(
                            "SELECT operation_key, state, request_id, alert_id, run_id, receipt_data, "
                            "updated_at, expected_model_id, expected_model_revision, expected_provider "
                            "FROM operation_keys ORDER BY operation_key"
                        ).fetchall()
                        saved_records = connection.execute(
                            "SELECT request.request_id, request.mode, request.model_id, "
                            "request.model_revision, request.provider, request.classification, "
                            "request.class_id, request.run_id, request.request_text, alert.alert_id, "
                            "item.run_item_id, item.run_id, item.record_number, item.save_state "
                            "FROM requests AS request JOIN alerts AS alert USING (request_id) "
                            "JOIN run_items AS item ON item.request_id = request.request_id "
                            "WHERE request.request_id = 'req_saved'"
                        ).fetchall()
                        return {
                            "runs": [list(row) for row in runs],
                            "operations": [list(row) for row in operations],
                            "saved_records": [list(row) for row in saved_records],
                        }

                return app

            with TestClient(
                recovery_app(), base_url=f"http://{settings.host}:{settings.port}"
            ) as client:
                first_request = client.get("/api/v1/recovery-observation")
            self.assertEqual(first_request.status_code, 200)
            first_observation = first_request.json()

            expected_states = {
                **{f"run_{state}": "interrupted" for state in active_states},
                **{f"run_{state}": state for state in terminal_states},
            }
            self.assertEqual(
                {run[0]: run[1] for run in first_observation["runs"]}, expected_states
            )
            self.assertTrue(
                all(run[2] != timestamp for run in first_observation["runs"] if run[0] in {
                    f"run_{state}" for state in active_states
                })
            )
            self.assertTrue(
                all(
                    run[4:] == ['{"source":"held-out"}', "ann", "ann-r1", "trained", "bundle-r1"]
                    for run in first_observation["runs"]
                )
            )
            self.assertTrue(
                all(
                    run[2] == timestamp for run in first_observation["runs"]
                    if run[0] in {f"run_{state}" for state in terminal_states}
                )
            )
            self.assertEqual(
                {operation[0]: operation[1] for operation in first_observation["operations"]},
                {"op_active": "interrupted", "op_committed": "committed", "op_interrupted": "interrupted"},
            )
            self.assertEqual(
                first_observation["saved_records"], [[
                    "req_saved", "simulation", "ann", "ann-r1", "trained", "malicious",
                    "malicious", "run_paused", "GET /saved HTTP/1.1", "alert_saved",
                    "item_saved", "run_paused", 1, "saved",
                ]]
            )
            committed = next(
                operation for operation in first_observation["operations"]
                if operation[0] == "op_committed"
            )
            self.assertEqual(
                committed[2:6], ["req_saved", "alert_saved", "run_paused", '{"saveStatus":"saved"}']
            )
            self.assertEqual(committed[7:10], ["ann", "ann-r1", "trained"])
            self.assertEqual(committed[6], timestamp)
            active_operation = next(
                operation for operation in first_observation["operations"]
                if operation[0] == "op_active"
            )
            self.assertNotEqual(active_operation[6], timestamp)
            paused_run = next(run for run in first_observation["runs"] if run[0] == "run_paused")
            self.assertEqual(paused_run[3], 1)

            with TestClient(
                recovery_app(), base_url=f"http://{settings.host}:{settings.port}"
            ) as client:
                second_request = client.get("/api/v1/recovery-observation")
            self.assertEqual(second_request.status_code, 200)
            self.assertEqual(second_request.json(), first_observation)

    def test_fresh_schema_contains_all_phase_b1_storage_records(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prism.sqlite3"
            initialize_database(path)
            with connect_database(path) as connection:
                tables = {
                    row[0]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
            self.assertTrue(
                {"runs", "requests", "alerts", "operation_keys", "bulk_staging", "run_items"}
                <= tables
            )

    def test_managed_connections_enable_foreign_keys_and_wal(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prism.sqlite3"
            initialize_database(path)
            first = connect_database(path)
            second = connect_database(path)
            try:
                self.assertEqual(first.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                self.assertEqual(second.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                self.assertEqual(first.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
                self.assertEqual(second.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
            finally:
                first.close()
                second.close()

    def test_request_prediction_rows_have_monotonic_commit_cursor_and_exact_alerts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prism.sqlite3"
            initialize_database(path)
            with connect_database(path) as connection:
                request_columns = "request_id, analyzed_at, mode, model_id, model_revision, provider, " \
                    "classification, class_id, confidence, inference_time_ms, request_text"
                request_values = "?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?"
                values = ("req_1", "2026-11-29T12:00:00Z", "manual", "ann", "ann-r1", "trained", "malicious", "malicious", 0.9, 1.5, "GET /one HTTP/1.1")
                connection.execute(f"INSERT INTO requests ({request_columns}) VALUES ({request_values})", values)
                connection.execute(
                    "INSERT INTO alerts (alert_id, request_id, analyzed_at, category, confidence, model_id, model_revision, provider, mode) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ("alert_1", "req_1", values[1], "malicious", values[8], "ann", "ann-r1", "trained", "manual"),
                )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "UPDATE requests SET model_revision = 'changed' WHERE request_id = 'req_1'"
                    )
                second_values = ("req_2", "2026-11-28T12:00:00Z", "manual", "ann", "ann-r1", "trained", "normal", "normal", 0.8, 1.0, "GET /two HTTP/1.1")
                connection.execute(f"INSERT INTO requests ({request_columns}) VALUES ({request_values})", second_values)
                cursors = connection.execute(
                    "SELECT request_id, commit_cursor FROM requests ORDER BY commit_cursor"
                ).fetchall()
                self.assertEqual([row[0] for row in cursors], ["req_1", "req_2"])
                self.assertLess(cursors[0][1], cursors[1][1])
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "INSERT INTO alerts (alert_id, request_id, analyzed_at, category, confidence, model_id, model_revision, provider, mode) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        ("alert_2", "req_1", values[1], "malicious", values[8], "ann", "ann-r1", "trained", "manual"),
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "INSERT INTO alerts (alert_id, request_id, analyzed_at, category, confidence, model_id, model_revision, provider, mode) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        ("alert_orphan", "missing", values[1], "malicious", values[8], "ann", "ann-r1", "trained", "manual"),
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "INSERT INTO alerts (alert_id, request_id, analyzed_at, category, confidence, model_id, model_revision, provider, mode) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        ("alert_normal", "req_2", second_values[1], "normal", second_values[8], "ann", "ann-r1", "trained", "manual"),
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "INSERT INTO alerts (alert_id, request_id, analyzed_at, category, confidence, model_id, model_revision, provider, mode) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        ("alert_mismatched", "req_1", values[1], "malicious", values[8], "decision_tree", "other", "mock", "bulk"),
                    )
                connection.execute("DELETE FROM requests WHERE request_id = ?", ("req_1",))
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM alerts WHERE alert_id = 'alert_1'").fetchone()[0],
                    0,
                )

    def test_operation_and_run_item_identities_are_unique(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prism.sqlite3"
            initialize_database(path)
            with connect_database(path) as connection:
                connection.execute(
                    "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, provider, bundle_id, state, created_at, updated_at) "
                    "VALUES ('run_1', 'bulk', '{}', 'ann', 'ann-r1', 'trained', 'b1', 'running', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "UPDATE runs SET model_revision = 'ann-r2' WHERE run_id = 'run_1'"
                    )
                connection.execute(
                    "INSERT INTO operation_keys (operation_key, input_identity, expected_model_id, expected_model_revision, expected_provider, state, created_at, updated_at) "
                    "VALUES ('op_1', 'sha256:input', 'ann', 'ann-r1', 'trained', 'active', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "UPDATE operation_keys SET expected_model_revision = 'ann-r2' WHERE operation_key = 'op_1'"
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "INSERT INTO operation_keys (operation_key, input_identity, expected_model_id, expected_model_revision, expected_provider, state, created_at, updated_at) "
                        "VALUES ('op_1', 'sha256:other', 'ann', 'ann-r1', 'trained', 'active', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                    )
                item = "('item_1', 'run_1', 1, 'valid', NULL, 'succeeded', 'saved', NULL, NULL, NULL, NULL, NULL)"
                connection.execute(
                    "INSERT INTO run_items (run_item_id, run_id, record_number, validation_state, validation_reason, inference_state, save_state, reference_label, reference_class_id, evaluation_eligible, request_id, alert_id) VALUES "
                    + item
                )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "INSERT INTO run_items (run_item_id, run_id, record_number, validation_state, validation_reason, inference_state, save_state, reference_label, reference_class_id, evaluation_eligible, request_id, alert_id) VALUES "
                        "('item_2', 'run_1', 1, 'valid', NULL, 'succeeded', 'saved', NULL, NULL, NULL, NULL, NULL)"
                    )

    def test_run_item_links_must_reference_the_same_run_and_alerted_prediction(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prism.sqlite3"
            initialize_database(path)
            with connect_database(path) as connection:
                for run_id in ("run_1", "run_2"):
                    connection.execute(
                        "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, provider, bundle_id, state, created_at, updated_at) "
                        "VALUES (?, 'bulk', '{}', 'ann', 'ann-r1', 'trained', 'b1', 'running', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                        (run_id,),
                    )
                for request_id, run_id in (("req_1", "run_1"), ("req_2", "run_2")):
                    connection.execute(
                        "INSERT INTO requests (request_id, analyzed_at, mode, model_id, model_revision, provider, classification, class_id, confidence, inference_time_ms, request_text, run_id) "
                        "VALUES (?, '2026-01-01T00:00:00Z', 'bulk', 'ann', 'ann-r1', 'trained', 'malicious', 'malicious', 0.9, 1.0, 'GET / HTTP/1.1', ?)",
                        (request_id, run_id),
                    )
                    connection.execute(
                        "INSERT INTO alerts (alert_id, request_id, analyzed_at, category, confidence, model_id, model_revision, provider, mode, run_id) "
                        "VALUES (?, ?, '2026-01-01T00:00:00Z', 'malicious', 0.9, 'ann', 'ann-r1', 'trained', 'bulk', ?)",
                        (f"alert_{request_id}", request_id, run_id),
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "INSERT INTO run_items (run_item_id, run_id, record_number, validation_state, inference_state, save_state, request_id) "
                        "VALUES ('wrong_run', 'run_1', 1, 'valid', 'succeeded', 'saved', 'req_2')"
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "INSERT INTO run_items (run_item_id, run_id, record_number, validation_state, inference_state, save_state, request_id, alert_id) "
                        "VALUES ('wrong_alert', 'run_1', 1, 'valid', 'succeeded', 'saved', 'req_1', 'alert_req_2')"
                    )

    def test_operation_key_result_links_must_match_each_other(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prism.sqlite3"
            initialize_database(path)
            with connect_database(path) as connection:
                for request_id, classification in (("req_1", "malicious"), ("req_2", "malicious")):
                    connection.execute(
                        "INSERT INTO requests (request_id, analyzed_at, mode, model_id, model_revision, provider, classification, class_id, confidence, inference_time_ms, request_text) "
                        "VALUES (?, '2026-01-01T00:00:00Z', 'manual', 'ann', 'ann-r1', 'trained', ?, ?, 0.9, 1.0, 'GET / HTTP/1.1')",
                        (request_id, classification, classification),
                    )
                    connection.execute(
                        "INSERT INTO alerts (alert_id, request_id, analyzed_at, category, confidence, model_id, model_revision, provider, mode) "
                        "VALUES (?, ?, '2026-01-01T00:00:00Z', ?, 0.9, 'ann', 'ann-r1', 'trained', 'manual')",
                        (f"alert_{request_id}", request_id, classification),
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "INSERT INTO operation_keys (operation_key, input_identity, expected_model_id, expected_model_revision, expected_provider, state, request_id, created_at, updated_at) "
                        "VALUES ('op_stale_revision', 'sha256:input', 'ann', 'ann-r0', 'trained', 'committed', 'req_1', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "INSERT INTO operation_keys (operation_key, input_identity, expected_model_id, expected_model_revision, expected_provider, state, request_id, created_at, updated_at) "
                        "VALUES ('op_wrong_model', 'sha256:input', 'decision_tree', 'ann-r1', 'trained', 'committed', 'req_1', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "INSERT INTO operation_keys (operation_key, input_identity, expected_model_id, expected_model_revision, expected_provider, state, request_id, created_at, updated_at) "
                        "VALUES ('op_wrong_provider', 'sha256:input', 'ann', 'ann-r1', 'mock', 'committed', 'req_1', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                    )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "INSERT INTO operation_keys (operation_key, input_identity, expected_model_id, expected_model_revision, expected_provider, state, request_id, alert_id, created_at, updated_at) "
                        "VALUES ('op_mismatch', 'sha256:input', 'ann', 'ann-r1', 'trained', 'committed', 'req_1', 'alert_req_2', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                    )

    def test_storage_errors_use_sanitized_no_store_api_response(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(db_path=Path(directory) / "prism.sqlite3")
            app = create_app(settings)

            @app.get("/api/v1/test-storage-error")
            async def fail_storage():
                raise StorageError("C:\\private\\database.sqlite3: locked")

            base_host = f"[{settings.host}]" if ":" in settings.host else settings.host
            with TestClient(
                app,
                base_url=f"http://{base_host}:{settings.port}",
                raise_server_exceptions=False,
            ) as client:
                response = client.get("/api/v1/test-storage-error")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), {
            "error": {
                "code": "STORAGE_FAILED",
                "message": "The request could not be saved or loaded.",
            }
        })
        self.assertNotIn("database.sqlite3", response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")


if __name__ == "__main__":
    unittest.main()
