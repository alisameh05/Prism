from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.storage import StorageError, connect_database, initialize_database


class TestDurableStorage(unittest.TestCase):
    def test_fastapi_lifespan_initializes_and_reopens_durable_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "prism.sqlite3"
            settings = Settings(db_path=path)

            with TestClient(create_app(settings)):
                with connect_database(path) as connection:
                    connection.execute(
                        "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, "
                        "provider, bundle_id, state, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        ("run_1", "simulation", "{}", "ann", "ann-r1", "trained", "b1", "running", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
                    )
                    connection.execute(
                        "INSERT INTO operation_keys (operation_key, input_identity, expected_model_id, expected_model_revision, expected_provider, state, created_at, updated_at) "
                        "VALUES ('op_1', 'sha256:input', 'ann', 'ann-r1', 'trained', 'active', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                    )

            with TestClient(create_app(settings)):
                with connect_database(path) as connection:
                    row = connection.execute(
                        "SELECT run_id, state FROM runs WHERE run_id = ?", ("run_1",)
                    ).fetchone()
                    operation_state = connection.execute(
                        "SELECT state FROM operation_keys WHERE operation_key = 'op_1'"
                    ).fetchone()[0]
            self.assertEqual(row, ("run_1", "interrupted"))
            self.assertEqual(operation_state, "interrupted")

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
