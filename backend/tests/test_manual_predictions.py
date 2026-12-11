from __future__ import annotations

import json
import hashlib
import logging
from pathlib import Path
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from backend.config import load_settings
from backend.main import create_app
from backend.storage import StorageError, connect_database, reserve_operation
from backend.tests.test_bundle_and_readiness import build_valid_bundle, default_ann_arrays
from core.features import FEATURE_NAMES


class TestManualPredictions(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.bundle_dir = self.root / "bundle"
        self.db_path = self.root / "prism.sqlite3"
        build_valid_bundle(
            self.bundle_dir,
            model_version="lr-manual-4",
            bias=np.array([0.0, 1.0]),
            decision_tree={
                "feature_index": np.array([-1], dtype=np.int64),
                "threshold": np.array([0.0]),
                "left_child": np.array([-1], dtype=np.int64),
                "right_child": np.array([-1], dtype=np.int64),
                "class_counts": np.array([[0, 8]], dtype=np.int64),
            },
            tree_version="dt-manual-5",
            ann={
                **default_ann_arrays(len(FEATURE_NAMES), hidden_width=2, class_count=2),
                "output_bias": np.array([0.0, 1.0]),
            },
            ann_version="ann-manual-6",
        )
        settings = load_settings({
            "PRISM_DB_PATH": str(self.db_path),
            "PRISM_BUNDLE_DIR": str(self.bundle_dir),
            "PRISM_SAMPLES_DIR": str(self.root / "samples"),
        })
        self.settings = settings
        self.app = create_app(settings)
        self.client_context = TestClient(
            self.app,
            base_url=f"http://{settings.host}:{settings.port}",
            raise_server_exceptions=False,
        )
        self.client = self.client_context.__enter__()

    def tearDown(self):
        if self.client_context is not None:
            self.client_context.__exit__(None, None, None)
        self.temporary_directory.cleanup()

    def test_manual_prediction_persists_model_identity_and_exact_malicious_alert(self):
        request_text = "POST /private?q=INERT_TEXT HTTP/1.1\r\nHost: example.test\r\n\r\nbody"
        expected_versions = {
            "logistic_regression": "lr-manual-4",
            "decision_tree": "dt-manual-5",
            "ann": "ann-manual-6",
        }
        for model_id, version in expected_versions.items():
            with self.subTest(model_id=model_id):
                response = self.client.post("/api/v1/predictions", json={
                    "model_id": model_id,
                    "request_text": request_text,
                })
                self.assertEqual(response.status_code, 200, response.text)
                payload = response.json()
                self.assertEqual((payload["model_id"], payload["model_version"], payload["source"]),
                                 (model_id, version, "trained"))
                self.assertEqual((payload["class_id"], payload["class_label"], payload["classification"]),
                                 ("sql_injection", "SQL Injection", "malicious"))
                receipt = payload["save_receipt"]
                self.assertEqual(receipt["save_status"], "saved")
                self.assertIsNone(receipt["operation_key"])
                self.assertIsNotNone(receipt["request_id"])
                self.assertIsNotNone(receipt["alert_id"])
                with connect_database(self.db_path) as connection:
                    request = connection.execute(
                        "SELECT analyzed_at, mode, model_id, model_revision, provider, classification, "
                        "class_id, class_label, request_text, parsed_metadata, reference_label, run_id "
                        "FROM requests WHERE request_id = ?", (receipt["request_id"],)
                    ).fetchone()
                    alert = connection.execute(
                        "SELECT request_id, analyzed_at, category, endpoint, model_id, model_revision, "
                        "provider, mode FROM alerts WHERE alert_id = ?", (receipt["alert_id"],)
                    ).fetchone()
                self.assertEqual(request[1:9], (
                    "manual", model_id, version, "trained", "malicious", "sql_injection", "SQL Injection", request_text
                ))
                self.assertTrue(request[0].endswith("Z"))
                self.assertEqual(json.loads(request[9])["method"], "POST")
                self.assertEqual(json.loads(request[9])["endpoint"], "/private?q=INERT_TEXT")
                self.assertIsNone(request[10])
                self.assertIsNone(request[11])
                self.assertEqual(alert, (
                    receipt["request_id"], request[0], "sql_injection", "/private?q=INERT_TEXT",
                    model_id, version, "trained", "manual"
                ))

    def test_nonblank_unparseable_text_is_saved_as_unknown_without_alert_when_normal(self):
        normal_bundle = self.root / "normal-bundle"
        build_valid_bundle(normal_bundle, bias=np.array([1.0, 0.0]))
        settings = load_settings({
            "PRISM_DB_PATH": str(self.root / "normal.sqlite3"),
            "PRISM_BUNDLE_DIR": str(normal_bundle),
            "PRISM_SAMPLES_DIR": str(self.root / "samples"),
        })
        request_text = "this is still an analyzable request"
        with TestClient(create_app(settings), base_url=f"http://{settings.host}:{settings.port}") as client:
            response = client.post("/api/v1/predictions", json={
                "model_id": "logistic_regression", "request_text": request_text,
            })
        self.assertEqual(response.status_code, 200)
        receipt = response.json()["save_receipt"]
        with connect_database(settings.db_path) as connection:
            row = connection.execute(
                "SELECT parsed_metadata, classification FROM requests WHERE request_id = ?",
                (receipt["request_id"],),
            ).fetchone()
            alert_count = connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
        self.assertEqual(json.loads(row[0])["method"], "UNKNOWN")
        self.assertIsNone(json.loads(row[0])["endpoint"])
        self.assertEqual(row[1], "normal")
        self.assertIsNone(receipt["alert_id"])
        self.assertEqual(alert_count, 0)

    def test_validation_privacy_byte_limit_and_host_origin_precedence(self):
        marker = "INERT_PRIVACY_CANARY"
        malformed = self.client.post("/api/v1/predictions", content=("{ " + marker).encode(),
                                     headers={"content-type": "application/json"})
        invalid = self.client.post("/api/v1/predictions", json={"model_id": "ann", "request_text": "ok", "extra": marker})
        unknown = self.client.post("/api/v1/predictions", json={"model_id": "mystery", "request_text": "ok"})
        oversized = self.client.post("/api/v1/predictions", json={"model_id": "ann", "request_text": "é" * 32769})
        boundary = self.client.post("/api/v1/predictions", json={"model_id": "ann", "request_text": "é" * 32768})
        guarded = self.client.post("/api/v1/predictions", content=b"{", headers={
            "content-type": "application/json", "origin": "https://evil.test",
        })
        bad_host = self.client.post("/api/v1/predictions", content=b"{", headers={
            "content-type": "application/json", "host": "example.test:8000",
        })
        self.assertEqual(malformed.json()["error"]["code"], "INVALID_JSON")
        self.assertEqual(invalid.json()["error"]["code"], "INVALID_INPUT")
        self.assertEqual(unknown.json()["error"]["code"], "UNKNOWN_MODEL")
        self.assertEqual(oversized.json()["error"]["code"], "REQUEST_TOO_LARGE")
        self.assertEqual(boundary.status_code, 200)
        self.assertEqual(guarded.json()["error"]["code"], "ORIGIN_FORBIDDEN")
        self.assertEqual(bad_host.json()["error"]["code"], "INVALID_HOST")
        self.assertNotIn(marker, invalid.text)
        for response in (malformed, invalid, unknown, oversized, boundary, guarded, bad_host):
            self.assertEqual(response.headers["cache-control"], "no-store")

    def test_unavailable_model_has_stable_error_and_request_content_stays_out_of_logs(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings({
                "PRISM_DB_PATH": str(Path(directory) / "missing.sqlite3"),
                "PRISM_BUNDLE_DIR": str(Path(directory) / "missing-bundle"),
                "PRISM_SAMPLES_DIR": str(Path(directory) / "samples"),
            })
            with TestClient(create_app(settings), base_url=f"http://{settings.host}:{settings.port}") as client:
                unavailable = client.post("/api/v1/predictions", json={
                    "model_id": "ann", "request_text": "ordinary input",
                })
        self.assertEqual(unavailable.status_code, 503)
        self.assertEqual(unavailable.json()["error"]["code"], "MODEL_UNAVAILABLE")
        self.assertEqual(unavailable.headers["cache-control"], "no-store")

        marker = "PRIVATE_REQUEST_AND_ENDPOINT_CANARY"
        captured: list[str] = []

        class Capture(logging.Handler):
            def emit(self, record):
                captured.append(self.format(record))

        logger = logging.getLogger("prism.api")
        handler = Capture()
        logger.addHandler(handler)
        try:
            self.client.post("/api/v1/predictions", json={
                "model_id": "ann",
                "request_text": f"POST /{marker} HTTP/1.1\r\nHost: example.test\r\n\r\n{marker}",
            })
        finally:
            logger.removeHandler(handler)
        logs = "\n".join(captured)
        self.assertNotIn(marker, logs)
        self.assertNotIn(str(self.root), logs)

    def test_numerical_inference_failure_has_stable_error(self):
        weights = np.zeros((len(FEATURE_NAMES), 2), dtype=np.float64)
        weights[FEATURE_NAMES.index("log_request_length"), :] = [1.7e308, -1.7e308]
        failing_bundle = self.root / "failing-bundle"
        build_valid_bundle(failing_bundle, weights=weights, bias=np.array([0.0, 0.0]))
        settings = load_settings({
            "PRISM_DB_PATH": str(self.root / "failing.sqlite3"),
            "PRISM_BUNDLE_DIR": str(failing_bundle),
            "PRISM_SAMPLES_DIR": str(self.root / "samples"),
        })
        with TestClient(create_app(settings), base_url=f"http://{settings.host}:{settings.port}") as client:
            response = client.post("/api/v1/predictions", json={
                "model_id": "logistic_regression",
                "request_text": "GET /a reasonably sized input HTTP/1.1",
            })
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "PREDICTION_FAILED")
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_alert_failure_rolls_back_request_and_returns_failed_receipt(self):
        with connect_database(self.db_path) as connection:
            connection.execute(
                "CREATE TRIGGER fail_alert_insert BEFORE INSERT ON alerts "
                "BEGIN SELECT RAISE(ABORT, 'private injected failure'); END"
            )
        response = self.client.post("/api/v1/predictions", json={
            "model_id": "logistic_regression",
            "request_text": "POST /malicious HTTP/1.1\r\nHost: example.test\r\n\r\n",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["save_receipt"], {
            "save_status": "failed", "request_id": None, "alert_id": None, "operation_key": None,
        })
        with connect_database(self.db_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 0)

    def test_explicit_development_mocks_save_their_actual_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings({
                "PRISM_DB_PATH": str(Path(directory) / "mock.sqlite3"),
                "PRISM_BUNDLE_DIR": str(Path(directory) / "missing"),
                "PRISM_SAMPLES_DIR": str(Path(directory) / "samples"),
                "PRISM_ALLOW_MOCKS": "true",
            })
            with TestClient(create_app(settings), base_url=f"http://{settings.host}:{settings.port}") as client:
                for model_id in ("logistic_regression", "decision_tree", "ann"):
                    response = client.post("/api/v1/predictions", json={
                        "model_id": model_id, "request_text": "mock request",
                    })
                    self.assertEqual(response.status_code, 200)
                    result = response.json()
                    self.assertEqual(result["model_version"], f"mock-{model_id}-v1")
                    self.assertEqual(result["source"], "mock")
                    with connect_database(settings.db_path) as connection:
                        row = connection.execute(
                            "SELECT model_id, model_revision, provider FROM requests WHERE request_id = ?",
                            (result["save_receipt"]["request_id"],),
                        ).fetchone()
                    self.assertEqual(row, (model_id, f"mock-{model_id}-v1", "mock"))

    def test_tracked_prediction_is_recovered_and_replayed_with_original_ids(self):
        body = {
            "model_id": "logistic_regression",
            "request_text": "POST /tracked HTTP/1.1\r\nHost: example.test\r\n\r\n",
            "operation_key": "operation_123",
            "expected_model_version": "lr-manual-4",
            "expected_source": "trained",
        }
        first = self.client.post("/api/v1/predictions", json=body)
        self.assertEqual(first.status_code, 200, first.text)
        original = first.json()
        receipt = original["save_receipt"]
        self.assertEqual(receipt["operation_key"], body["operation_key"])

        lookup = self.client.get(f"/api/v1/operations/{body['operation_key']}")
        self.assertEqual(lookup.status_code, 200, lookup.text)
        self.assertEqual(lookup.json(), {
            "operation_key": body["operation_key"],
            "kind": "prediction",
            "state": "committed",
            "retry_eligible": False,
            "result": original,
        })

        replay = self.client.post("/api/v1/predictions", json=body)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json(), original)
        fresh = self.client.post("/api/v1/predictions", json={**body, "operation_key": "operation_fresh"})
        self.assertEqual(fresh.status_code, 200, fresh.text)
        self.assertNotEqual(fresh.json()["save_receipt"]["request_id"], receipt["request_id"])
        with connect_database(self.db_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 2)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 2)

    def test_commit_with_lost_confirmation_returns_original_durable_receipt(self):
        from backend.api import routes_models

        body = {
            "model_id": "logistic_regression", "request_text": "POST /lost-confirmation HTTP/1.1\r\n\r\n",
            "operation_key": "operation_lost_commit", "expected_model_version": "lr-manual-4",
            "expected_source": "trained",
        }
        original_save = routes_models.save_tracked_prediction

        def commit_then_lose_confirmation(*args, **kwargs):
            original_save(*args, **kwargs)
            raise StorageError("confirmation was lost")

        from backend.services.inference import run_inference
        with patch("backend.api.routes_models.save_tracked_prediction", side_effect=commit_then_lose_confirmation):
            with patch("backend.api.routes_models.run_inference", wraps=run_inference) as inference:
                response = self.client.post("/api/v1/predictions", json=body)

        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        receipt = result["save_receipt"]
        self.assertEqual(receipt["save_status"], "saved")
        self.assertIsNotNone(receipt["request_id"])
        self.assertIsNotNone(receipt["alert_id"])
        self.assertEqual(receipt["operation_key"], body["operation_key"])
        inference.assert_called_once()
        with connect_database(self.db_path) as connection:
            request = connection.execute(
                "SELECT request_id, classification FROM requests WHERE request_id = ?",
                (receipt["request_id"],),
            ).fetchone()
            alert = connection.execute(
                "SELECT alert_id, request_id FROM alerts WHERE alert_id = ?",
                (receipt["alert_id"],),
            ).fetchone()
            operation = connection.execute(
                "SELECT state, request_id, alert_id, receipt_data FROM operation_keys WHERE operation_key = ?",
                (body["operation_key"],),
            ).fetchone()
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 1)
        self.assertEqual(request, (receipt["request_id"], "malicious"))
        self.assertEqual(alert, (receipt["alert_id"], receipt["request_id"]))
        self.assertEqual(operation[:3], ("committed", receipt["request_id"], receipt["alert_id"]))
        self.assertEqual(json.loads(operation[3]), result)

    def test_unreadable_initial_outcome_returns_unresolved_then_replays_commit_without_dispatch(self):
        from backend.api import routes_models

        body = {
            "model_id": "logistic_regression", "request_text": "POST /initial-read-failure HTTP/1.1\r\n\r\n",
            "operation_key": "operation_read_retry", "expected_model_version": "lr-manual-4",
            "expected_source": "trained",
        }
        original_save = routes_models.save_tracked_prediction
        original_get = routes_models.get_operation
        lookup_calls = 0

        def commit_then_lose_confirmation(*args, **kwargs):
            original_save(*args, **kwargs)
            raise StorageError("confirmation was lost")

        def fail_first_lookup(*args, **kwargs):
            nonlocal lookup_calls
            lookup_calls += 1
            if lookup_calls <= 2:
                raise StorageError("temporary read failure")
            return original_get(*args, **kwargs)

        from backend.services.inference import run_inference
        with patch("backend.api.routes_models.save_tracked_prediction", side_effect=commit_then_lose_confirmation):
            with patch("backend.api.routes_models.get_operation", side_effect=fail_first_lookup):
                with patch("backend.api.routes_models.run_inference", wraps=run_inference) as inference:
                    unresolved = self.client.post("/api/v1/predictions", json=body)
                    self.assertEqual(unresolved.status_code, 200, unresolved.text)
                    self.assertEqual(unresolved.json()["save_receipt"], {
                        "save_status": "unresolved", "request_id": None, "alert_id": None,
                        "operation_key": body["operation_key"],
                    })
                    replay = self.client.post("/api/v1/predictions", json=body)
                    self.assertEqual(replay.status_code, 200, replay.text)
                    inference.assert_called_once()
        self.assertEqual(replay.json()["save_receipt"]["save_status"], "saved")
        self.assertIsNotNone(replay.json()["save_receipt"]["request_id"])
        self.assertIsNotNone(replay.json()["save_receipt"]["alert_id"])
        with connect_database(self.db_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 1)

    def test_unreadable_rolled_back_outcome_becomes_uncertain_and_stays_blocked(self):
        from backend.api import routes_models

        body = {
            "model_id": "logistic_regression", "request_text": "POST /read-failure-rollback HTTP/1.1\r\n\r\n",
            "operation_key": "operation_read_blocked", "expected_model_version": "lr-manual-4",
            "expected_source": "trained",
        }
        with connect_database(self.db_path) as connection:
            connection.execute(
                "CREATE TRIGGER fail_read_blocked_save BEFORE INSERT ON alerts "
                "BEGIN SELECT RAISE(ABORT, 'injected rollback'); END"
            )
        original_get = routes_models.get_operation
        lookup_calls = 0

        def fail_first_lookup(*args, **kwargs):
            nonlocal lookup_calls
            lookup_calls += 1
            if lookup_calls == 1:
                raise StorageError("temporary read failure")
            return original_get(*args, **kwargs)

        from backend.services.inference import run_inference
        with patch("backend.api.routes_models.get_operation", side_effect=fail_first_lookup):
            with patch("backend.api.routes_models.run_inference", wraps=run_inference) as inference:
                unresolved = self.client.post("/api/v1/predictions", json=body)
                self.assertEqual(unresolved.status_code, 200, unresolved.text)
                self.assertEqual(unresolved.json()["save_receipt"], {
                    "save_status": "unresolved", "request_id": None, "alert_id": None,
                    "operation_key": body["operation_key"],
                })
                state = self.client.get("/api/v1/operations/operation_read_blocked")
                self.assertEqual(state.json(), {
                    "operation_key": body["operation_key"], "kind": "prediction", "state": "uncertain",
                    "retry_eligible": False, "result": None,
                })
                blocked = self.client.post("/api/v1/predictions", json=body)
                self.assertEqual(blocked.status_code, 409)
                self.assertEqual(blocked.json()["error"]["code"], "OPERATION_IN_PROGRESS")
                inference.assert_called_once()
        with connect_database(self.db_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 0)


    def test_tracked_prediction_rejects_partial_tracking_and_key_conflicts(self):
        base = {"model_id": "logistic_regression", "request_text": "GET /tracked HTTP/1.1"}
        partial = self.client.post("/api/v1/predictions", json={**base, "operation_key": "operation_123"})
        self.assertEqual(partial.status_code, 422)
        self.assertEqual(partial.json()["error"]["code"], "INVALID_INPUT")

        body = {
            **base,
            "operation_key": "operation_123",
            "expected_model_version": "lr-manual-4",
            "expected_source": "trained",
        }
        first = self.client.post("/api/v1/predictions", json=body)
        self.assertEqual(first.status_code, 200, first.text)
        changed = self.client.post("/api/v1/predictions", json={**body, "request_text": "GET /tracked HTTP/1.1 "})
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(changed.json()["error"]["code"], "OPERATION_KEY_CONFLICT")
        different_model = self.client.post("/api/v1/predictions", json={
            **body, "model_id": "decision_tree", "expected_model_version": "dt-manual-5",
        })
        different_source = self.client.post("/api/v1/predictions", json={**body, "expected_source": "mock"})
        for response in (different_model, different_source):
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()["error"]["code"], "OPERATION_KEY_CONFLICT")

    def test_operation_lookup_validates_key_and_reports_authoritative_absence(self):
        invalid = self.client.get("/api/v1/operations/short")
        missing = self.client.get("/api/v1/operations/operation_missing")
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(invalid.json()["error"]["code"], "INVALID_INPUT")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["error"]["code"], "RECORD_NOT_FOUND")

    def test_overlapping_identical_retries_dispatch_once(self):
        entered_inference = threading.Event()
        finish_inference = threading.Event()
        from backend.api import routes_models

        original_inference = routes_models.run_inference

        def slow_inference(entry, request_text):
            entered_inference.set()
            self.assertTrue(finish_inference.wait(timeout=5))
            return original_inference(entry, request_text)

        body = {
            "model_id": "logistic_regression", "request_text": "POST /overlap HTTP/1.1",
            "operation_key": "operation_overlap", "expected_model_version": "lr-manual-4",
            "expected_source": "trained",
        }
        from backend.services.inference import PredictionFailedError

        with patch("backend.api.routes_models.run_inference", side_effect=PredictionFailedError()):
            initial_failure = self.client.post("/api/v1/predictions", json=body)
        self.assertEqual(initial_failure.status_code, 500)
        self.assertTrue(self.client.get("/api/v1/operations/operation_overlap").json()["retry_eligible"])

        with patch("backend.api.routes_models.run_inference", side_effect=slow_inference) as dispatch:
            with ThreadPoolExecutor(max_workers=2) as executor:
                first_future = executor.submit(self.client.post, "/api/v1/predictions", json=body)
                self.assertTrue(entered_inference.wait(timeout=5))
                active = self.client.get("/api/v1/operations/operation_overlap")
                second = self.client.post("/api/v1/predictions", json=body)
                finish_inference.set()
                first = first_future.result(timeout=5)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(active.status_code, 200, active.text)
        self.assertEqual(active.json(), {
            "operation_key": "operation_overlap", "kind": "prediction", "state": "active",
            "retry_eligible": False, "result": None,
        })
        self.assertEqual(second.status_code, 409)
        self.assertEqual(second.json()["error"]["code"], "OPERATION_IN_PROGRESS")
        self.assertEqual(dispatch.call_count, 1)
        with connect_database(self.db_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 1)

    def test_committed_replay_survives_restart_with_changed_model_revision(self):
        body = {
            "model_id": "logistic_regression", "request_text": "GET /restart HTTP/1.1\r\n\r\n",
            "operation_key": "operation_restart", "expected_model_version": "lr-manual-4",
            "expected_source": "trained",
        }
        original = self.client.post("/api/v1/predictions", json=body)
        self.assertEqual(original.status_code, 200, original.text)
        original_payload = original.json()
        self.client_context.__exit__(None, None, None)
        self.client_context = None

        changed_bundle = self.root / "changed-bundle"
        build_valid_bundle(changed_bundle, model_version="lr-manual-7")
        settings = load_settings({
            "PRISM_DB_PATH": str(self.db_path), "PRISM_BUNDLE_DIR": str(changed_bundle),
            "PRISM_SAMPLES_DIR": str(self.root / "samples"),
        })
        with TestClient(create_app(settings), base_url=f"http://{settings.host}:{settings.port}") as client:
            lookup = client.get("/api/v1/operations/operation_restart")
            replay = client.post("/api/v1/predictions", json=body)
        self.assertEqual(lookup.status_code, 200, lookup.text)
        self.assertEqual(lookup.json()["result"], original_payload)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json(), original_payload)
        with connect_database(self.db_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 1)

    def test_interrupted_operation_can_retry_after_restart(self):
        request_text = "GET /interrupted HTTP/1.1"
        identity = hashlib.sha256(
            json.dumps(["logistic_regression", request_text], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        reserve_operation(
            self.db_path, operation_key="operation_retry", input_identity=identity,
            model_id="logistic_regression", model_revision="lr-manual-4", provider="trained",
            created_at="2026-01-01T00:00:00Z",
        )
        self.client_context.__exit__(None, None, None)
        self.client_context = None
        settings = self.settings
        from backend.services.inference import run_inference

        with patch("backend.api.routes_models.run_inference", wraps=run_inference) as inference:
            with TestClient(create_app(settings), base_url=f"http://{settings.host}:{settings.port}") as client:
                recovered = client.get("/api/v1/operations/operation_retry")
                inference.assert_not_called()
                retried = client.post("/api/v1/predictions", json={
                    "model_id": "logistic_regression", "request_text": request_text,
                    "operation_key": "operation_retry", "expected_model_version": "lr-manual-4",
                    "expected_source": "trained",
                })
                inference.assert_called_once()
        self.assertEqual(recovered.status_code, 200, recovered.text)
        self.assertEqual(recovered.json()["state"], "interrupted")
        self.assertTrue(recovered.json()["retry_eligible"])
        self.assertIsNone(recovered.json()["result"])
        self.assertEqual(retried.status_code, 200, retried.text)
        self.assertEqual(retried.json()["save_receipt"]["save_status"], "saved")
        with connect_database(self.db_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 1)

    def test_interrupted_retry_rejects_stale_revision_without_dispatch(self):
        request_text = "GET /stale-retry HTTP/1.1"
        identity = hashlib.sha256(
            json.dumps(["logistic_regression", request_text], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        reserve_operation(
            self.db_path, operation_key="operation_stale_retry", input_identity=identity,
            model_id="logistic_regression", model_revision="lr-manual-4", provider="trained",
            created_at="2026-01-01T00:00:00Z",
        )
        self.client_context.__exit__(None, None, None)
        self.client_context = None

        changed_bundle = self.root / "changed-retry-bundle"
        build_valid_bundle(changed_bundle, model_version="lr-manual-7")
        settings = load_settings({
            "PRISM_DB_PATH": str(self.db_path), "PRISM_BUNDLE_DIR": str(changed_bundle),
            "PRISM_SAMPLES_DIR": str(self.root / "samples"),
        })
        with patch("backend.api.routes_models.run_inference") as inference:
            with TestClient(create_app(settings), base_url=f"http://{settings.host}:{settings.port}") as client:
                recovered = client.get("/api/v1/operations/operation_stale_retry")
                retried = client.post("/api/v1/predictions", json={
                    "model_id": "logistic_regression", "request_text": request_text,
                    "operation_key": "operation_stale_retry", "expected_model_version": "lr-manual-4",
                    "expected_source": "trained",
                })
        self.assertEqual(recovered.json()["state"], "interrupted")
        self.assertTrue(recovered.json()["retry_eligible"])
        self.assertEqual(retried.status_code, 409)
        self.assertEqual(retried.json()["error"]["code"], "MODEL_REVISION_MISMATCH")
        inference.assert_not_called()
        with connect_database(self.db_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 0)

    def test_failed_inference_marks_operation_retryable(self):
        from backend.api import routes_models
        from backend.services.inference import PredictionFailedError

        body = {
            "model_id": "logistic_regression", "request_text": "GET /retry HTTP/1.1",
            "operation_key": "operation_uncommitted", "expected_model_version": "lr-manual-4",
            "expected_source": "trained",
        }
        with patch("backend.api.routes_models.run_inference", side_effect=PredictionFailedError()):
            failed = self.client.post("/api/v1/predictions", json=body)
        self.assertEqual(failed.status_code, 500)
        self.assertEqual(failed.json()["error"]["code"], "PREDICTION_FAILED")
        state = self.client.get("/api/v1/operations/operation_uncommitted")
        self.assertEqual(state.json()["state"], "failed_uncommitted")
        self.assertTrue(state.json()["retry_eligible"])
        retried = self.client.post("/api/v1/predictions", json=body)
        self.assertEqual(retried.status_code, 200, retried.text)

    def test_confirmed_tracked_save_rollback_returns_prediction_and_allows_one_retry(self):
        body = {
            "model_id": "logistic_regression", "request_text": "POST /rollback HTTP/1.1\r\n\r\n",
            "operation_key": "operation_rollback", "expected_model_version": "lr-manual-4",
            "expected_source": "trained",
        }
        with connect_database(self.db_path) as connection:
            connection.execute(
                "CREATE TRIGGER fail_tracked_prediction_save BEFORE INSERT ON alerts "
                "BEGIN SELECT RAISE(ABORT, 'injected rollback'); END"
            )

        failed = self.client.post("/api/v1/predictions", json=body)
        self.assertEqual(failed.status_code, 200, failed.text)
        self.assertIn("class_id", failed.json())
        self.assertEqual(failed.json()["save_receipt"], {
            "save_status": "failed", "request_id": None, "alert_id": None,
            "operation_key": body["operation_key"],
        })
        state = self.client.get("/api/v1/operations/operation_rollback")
        self.assertEqual(state.json()["state"], "failed_uncommitted")
        self.assertTrue(state.json()["retry_eligible"])
        self.assertIsNone(state.json()["result"])

        with connect_database(self.db_path) as connection:
            connection.execute("DROP TRIGGER fail_tracked_prediction_save")
        retried = self.client.post("/api/v1/predictions", json=body)
        self.assertEqual(retried.status_code, 200, retried.text)
        self.assertEqual(retried.json()["save_receipt"]["save_status"], "saved")
        replay = self.client.post("/api/v1/predictions", json=body)
        self.assertEqual(replay.json(), retried.json())
        with connect_database(self.db_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 1)

    def test_inference_failure_stays_blocked_when_retry_state_cannot_be_verified(self):
        from backend.api import routes_models
        from backend.services.inference import PredictionFailedError

        body = {
            "model_id": "logistic_regression", "request_text": "GET /blocked HTTP/1.1",
            "operation_key": "operation_blocked", "expected_model_version": "lr-manual-4",
            "expected_source": "trained",
        }
        with connect_database(self.db_path) as connection:
            connection.execute(
                "CREATE TRIGGER block_retry_state BEFORE UPDATE OF state ON operation_keys "
                "WHEN NEW.state = 'uncommitted' "
                "BEGIN SELECT RAISE(ABORT, 'injected state failure'); END"
            )

        with patch("backend.api.routes_models.run_inference", side_effect=PredictionFailedError()):
            failed = self.client.post("/api/v1/predictions", json=body)
        self.assertEqual(failed.status_code, 500)
        self.assertEqual(failed.json()["error"]["code"], "PREDICTION_FAILED")
        self.assertNotIn("class_id", failed.json())
        state = self.client.get("/api/v1/operations/operation_blocked")
        self.assertEqual(state.json()["state"], "active")
        self.assertFalse(state.json()["retry_eligible"])
        blocked = self.client.post("/api/v1/predictions", json=body)
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["error"]["code"], "OPERATION_IN_PROGRESS")

    def test_rollback_stays_unresolved_and_blocked_when_retry_state_cannot_be_verified(self):
        body = {
            "model_id": "logistic_regression", "request_text": "POST /unresolved HTTP/1.1\r\n\r\n",
            "operation_key": "operation_unresolved", "expected_model_version": "lr-manual-4",
            "expected_source": "trained",
        }
        with connect_database(self.db_path) as connection:
            connection.execute(
                "CREATE TRIGGER fail_unresolved_save BEFORE INSERT ON alerts "
                "BEGIN SELECT RAISE(ABORT, 'injected rollback'); END"
            )
            connection.execute(
                "CREATE TRIGGER block_unresolved_state BEFORE UPDATE OF state ON operation_keys "
                "WHEN NEW.state = 'uncommitted' "
                "BEGIN SELECT RAISE(ABORT, 'injected state failure'); END"
            )

        from backend.services.inference import run_inference
        with patch("backend.api.routes_models.run_inference", wraps=run_inference) as inference:
            failed = self.client.post("/api/v1/predictions", json=body)
            self.assertEqual(failed.status_code, 200, failed.text)
            self.assertEqual(failed.json()["save_receipt"]["save_status"], "unresolved")
            self.assertIsNone(failed.json()["save_receipt"]["request_id"])
            self.assertIsNone(failed.json()["save_receipt"]["alert_id"])
            state = self.client.get("/api/v1/operations/operation_unresolved")
            self.assertEqual(state.json()["state"], "uncertain")
            self.assertFalse(state.json()["retry_eligible"])
            blocked = self.client.post("/api/v1/predictions", json=body)
            self.assertEqual(blocked.status_code, 409)
            self.assertEqual(blocked.json()["error"]["code"], "OPERATION_IN_PROGRESS")
            inference.assert_called_once()
        with connect_database(self.db_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 0)

        self.client_context.__exit__(None, None, None)
        self.client_context = None
        with connect_database(self.db_path) as connection:
            connection.execute("DROP TRIGGER fail_unresolved_save")
            connection.execute("DROP TRIGGER block_unresolved_state")
        with patch("backend.api.routes_models.run_inference", wraps=run_inference) as inference:
            self.client_context = TestClient(
                create_app(self.settings),
                base_url=f"http://{self.settings.host}:{self.settings.port}",
                raise_server_exceptions=False,
            )
            self.client = self.client_context.__enter__()
            recovered = self.client.get("/api/v1/operations/operation_unresolved")
            self.assertEqual(recovered.status_code, 200, recovered.text)
            self.assertEqual(recovered.json(), {
                "operation_key": "operation_unresolved", "kind": "prediction", "state": "interrupted",
                "retry_eligible": True, "result": None,
            })
            inference.assert_not_called()
            retried = self.client.post("/api/v1/predictions", json=body)
            inference.assert_called_once()
        self.assertEqual(retried.status_code, 200, retried.text)
        self.assertEqual(retried.json()["save_receipt"]["save_status"], "saved")
        with connect_database(self.db_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 1)

    def test_tracked_reservation_storage_failure_is_sanitized(self):
        with connect_database(self.db_path) as connection:
            connection.execute(
                "CREATE TRIGGER fail_operation_reservation BEFORE INSERT ON operation_keys "
                "BEGIN SELECT RAISE(ABORT, 'private reservation failure'); END"
            )
        response = self.client.post("/api/v1/predictions", json={
            "model_id": "logistic_regression", "request_text": "GET /reserve HTTP/1.1",
            "operation_key": "operation_failure", "expected_model_version": "lr-manual-4",
            "expected_source": "trained",
        })
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "STORAGE_FAILED")
        self.assertNotIn("private reservation failure", response.text)
        with connect_database(self.db_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 0)

    def test_tracked_admission_checks_expected_revision_and_atomic_commit(self):
        stale = self.client.post("/api/v1/predictions", json={
            "model_id": "logistic_regression", "request_text": "GET /stale HTTP/1.1",
            "operation_key": "operation_stale", "expected_model_version": "old-revision",
            "expected_source": "trained",
        })
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["error"]["code"], "MODEL_REVISION_MISMATCH")

        with connect_database(self.db_path) as connection:
            connection.execute(
                "CREATE TRIGGER fail_tracked_alert BEFORE INSERT ON alerts "
                "BEGIN SELECT RAISE(ABORT, 'private injected failure'); END"
            )
        failed = self.client.post("/api/v1/predictions", json={
            "model_id": "logistic_regression",
            "request_text": "POST /atomic HTTP/1.1\r\nHost: example.test\r\n\r\n",
            "operation_key": "operation_atomic", "expected_model_version": "lr-manual-4",
            "expected_source": "trained",
        })
        self.assertEqual(failed.status_code, 200, failed.text)
        self.assertEqual(failed.json()["save_receipt"]["save_status"], "failed")
        self.assertIsNone(failed.json()["save_receipt"]["request_id"])
        self.assertIsNone(failed.json()["save_receipt"]["alert_id"])
        with connect_database(self.db_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 0)
            state = connection.execute(
                "SELECT state FROM operation_keys WHERE operation_key = 'operation_atomic'"
            ).fetchone()[0]
        self.assertEqual(state, "uncommitted")
        self.assertTrue(self.client.get("/api/v1/operations/operation_atomic").json()["retry_eligible"])


if __name__ == "__main__":
    unittest.main()
