from __future__ import annotations

import json
import logging
from pathlib import Path
import tempfile
import unittest

import numpy as np
from fastapi.testclient import TestClient

from backend.config import load_settings
from backend.main import create_app
from backend.storage import connect_database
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
        self.app = create_app(settings)
        self.client_context = TestClient(
            self.app,
            base_url=f"http://{settings.host}:{settings.port}",
            raise_server_exceptions=False,
        )
        self.client = self.client_context.__enter__()

    def tearDown(self):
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
        weights[FEATURE_NAMES.index("request_length"), :] = [1.7e308, -1.7e308]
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


if __name__ == "__main__":
    unittest.main()
