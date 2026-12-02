from __future__ import annotations

import json
from pathlib import Path
from queue import Queue
import sqlite3
import tempfile
from threading import Barrier, Event, Lock
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from unittest.mock import patch

from fastapi.testclient import TestClient
import numpy as np

from backend.config import load_settings
from backend.main import create_app
from backend.storage import ManagedConnection, connect_database, get_simulation_item_outcome
from backend.tests.test_bundle_and_readiness import (
    build_valid_bundle,
    default_ann_arrays,
    write_valid_sample_pack,
)


class TestSimulationApi(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.bundle_dir = self.root / "bundle"
        self.samples_dir = self.root / "samples"
        manifest = build_valid_bundle(
            self.bundle_dir,
            bias=np.array([0.0, 1.0]),
            decision_tree={
                "feature_index": np.array([-1], dtype=np.int64),
                "threshold": np.array([0.0]),
                "left_child": np.array([-1], dtype=np.int64),
                "right_child": np.array([-1], dtype=np.int64),
                "class_counts": np.array([[0, 8]], dtype=np.int64),
            },
            tree_version="dt-fixture-1",
            ann={
                **default_ann_arrays(),
                "output_bias": np.array([0.0, 1.0]),
            },
            ann_version="ann-fixture-1",
        )
        write_valid_sample_pack(self.samples_dir, manifest)
        self.settings = load_settings({
            "PRISM_DB_PATH": str(self.root / "prism.sqlite3"),
            "PRISM_BUNDLE_DIR": str(self.bundle_dir),
            "PRISM_SAMPLES_DIR": str(self.samples_dir),
        })
        self.open_client()

    def open_client(self):
        self.app = create_app(self.settings)
        self.client_context = TestClient(
            self.app,
            base_url=f"http://{self.settings.host}:{self.settings.port}",
            raise_server_exceptions=False,
        )
        self.client = self.client_context.__enter__()

    def close_client(self):
        self.client_context.__exit__(None, None, None)
        self.client_context = None

    def tearDown(self):
        if self.client_context is not None:
            self.close_client()
        self.temporary_directory.cleanup()

    def start_body(self, **overrides):
        return {
            "operation_key": "simulation_123",
            "model_id": "logistic_regression",
            "expected_model_version": "lr-fixture-1",
            "expected_source": "trained",
            **overrides,
        }

    def wait_for_terminal(self, run_id):
        return self.wait_for_terminal_with(self.client, run_id)

    @contextmanager
    def lose_confirmation_after_first_count(self, count_column):
        confirmation_lost = Event()
        original_exit = ManagedConnection.__exit__

        def lose_confirmation(connection, exc_type, exc_value, traceback):
            inject = (
                exc_type is None and connection.in_transaction and not confirmation_lost.is_set()
                and connection.execute(f"SELECT 1 FROM runs WHERE {count_column} = 1").fetchone() is not None
            )
            result = original_exit(connection, exc_type, exc_value, traceback)
            if inject:
                confirmation_lost.set()
                raise sqlite3.OperationalError("private commit confirmation detail")
            return result

        with patch.object(ManagedConnection, "__exit__", new=lose_confirmation):
            yield confirmation_lost

    def test_start_saves_verified_pack_and_status_is_replayable(self):
        response = self.client.post("/api/v1/runs/simulation", json=self.start_body())
        self.assertEqual(response.status_code, 201, response.text)
        admitted = response.json()
        self.assertEqual(admitted["state"], "starting")
        self.assertEqual(admitted["effective_requests_per_second"], 2.0)
        self.assertEqual(admitted["sample_count"], 2)
        self.assertEqual(admitted["input_source"]["split"], "test")
        self.assertEqual(admitted["input_source"]["dataset_revision"], "fixture-ds-1")
        self.assertEqual(admitted["inference_failed_count"], 0)
        self.assertEqual(admitted["storage_failed_count"], 0)
        self.assertFalse(admitted["progress_incomplete"])

        settled = self.wait_for_terminal(admitted["run_id"])
        self.assertEqual(settled["state"], "completed")
        self.assertEqual(settled["saved_count"], 2)
        self.assertEqual(settled["failed_count"], 0)
        self.assertEqual(settled["run_id"], admitted["run_id"])

        operation = self.client.get("/api/v1/operations/simulation_123")
        self.assertEqual(operation.status_code, 200, operation.text)
        self.assertEqual(operation.json()["kind"], "simulation_start")
        self.assertEqual(operation.json()["result"]["state"], "completed")

        replay = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=2.0))
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["run_id"], admitted["run_id"])
        self.assertEqual(replay.json()["state"], "completed")
        self.assertEqual(replay.json()["saved_count"], 2)

    def test_current_run_and_readiness_reconnect_to_the_same_active_run(self):
        from backend.services.inference import run_inference as actual_inference

        current_url = "/api/v1/runs/simulation/current"
        empty = self.client.get(current_url)
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertEqual(empty.headers["Cache-Control"], "no-store")
        self.assertIsNone(empty.json())
        self.assertIsNone(self.client.get("/api/v1/readiness").json()["active_simulation"])

        entered = Event()
        release = Event()

        def hold_inference(model, request_text):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("Inference was not released by the test")
            return actual_inference(model, request_text)

        previous = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=10))
        self.assertEqual(previous.status_code, 201, previous.text)
        previous_snapshot = self.wait_for_terminal(previous.json()["run_id"])
        self.assertEqual(self.client.get(current_url).json(), previous_snapshot)

        with patch("backend.services.simulation.run_inference", side_effect=hold_inference):
            try:
                start = self.client.post(
                    "/api/v1/runs/simulation", json=self.start_body(operation_key="second_simulation")
                )
                self.assertEqual(start.status_code, 201, start.text)
                run_id = start.json()["run_id"]
                self.assertTrue(entered.wait(5))
                with connect_database(self.settings.db_path) as connection:
                    connection.execute(
                        "UPDATE runs SET created_at = '9999-12-31T23:59:59.999Z' WHERE run_id = ?",
                        (previous_snapshot["run_id"],),
                    )
                snapshot = self.client.get(f"/api/v1/runs/simulation/{run_id}").json()
                self.assertEqual(snapshot["state"], "running")
                reconnect = TestClient(self.app, base_url=str(self.client.base_url))
                self.addCleanup(reconnect.close)
                self.assertEqual(reconnect.get(current_url).json(), snapshot)
                self.assertEqual(reconnect.get("/api/v1/readiness").json()["active_simulation"], snapshot)
                stop = self.control(run_id, "stop")
                self.assertEqual(stop.status_code, 200, stop.text)
                self.assertEqual(stop.json()["state"], "stopping")
            finally:
                release.set()

        stopped = self.wait_for_terminal(run_id)
        self.assertEqual(stopped["state"], "stopped")
        self.assertEqual(self.client.get(current_url).json(), previous_snapshot)
        self.assertIsNone(self.client.get("/api/v1/readiness").json()["active_simulation"])

        with connect_database(self.settings.db_path) as connection:
            connection.execute("UPDATE runs SET created_at = '2026-12-01T00:00:00.000Z'")
        expected_id = max(run_id, previous_snapshot["run_id"])
        self.assertEqual(self.client.get(current_url).json()["run_id"], expected_id)

    def test_reading_current_run_does_not_recreate_missing_storage(self):
        db_path = self.settings.db_path
        db_path.unlink()

        response = self.client.get("/api/v1/runs/simulation/current")

        self.assertEqual(response.status_code, 500, response.text)
        self.assertEqual(response.json()["error"]["code"], "STORAGE_FAILED")
        self.assertFalse(db_path.exists())

    def test_start_validates_rate_and_unknown_fields(self):
        for value in (True, "2", 0.49, 10.01, float("inf"), float("nan")):
            with self.subTest(value=value):
                response = self.client.post(
                    "/api/v1/runs/simulation", content=json.dumps(self.start_body(requests_per_second=value)),
                    headers={"content-type": "application/json"},
                )
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["error"]["code"], "INVALID_INPUT")
        extra = self.client.post("/api/v1/runs/simulation", json=self.start_body(extra="rejected"))
        self.assertEqual(extra.status_code, 422)
        self.assertEqual(extra.json()["error"]["code"], "INVALID_INPUT")

    def test_all_trained_models_save_reference_separately_and_link_exact_alerts(self):
        model_versions = {
            "logistic_regression": "lr-fixture-1",
            "decision_tree": "dt-fixture-1",
            "ann": "ann-fixture-1",
        }
        for model_id, version in model_versions.items():
            key = f"simulation_{model_id}"
            response = self.client.post("/api/v1/runs/simulation", json=self.start_body(
                operation_key=key,
                model_id=model_id,
                expected_model_version=version,
            ))
            self.assertEqual(response.status_code, 201, response.text)
            snapshot = self.wait_for_terminal(response.json()["run_id"])
            self.assertEqual(snapshot["source"], "trained")
            self.assertEqual(snapshot["model_id"], model_id)
            self.assertEqual(snapshot["saved_count"], 2)
            with connect_database(self.root / "prism.sqlite3") as connection:
                predictions = connection.execute(
                    "SELECT request_id, reference_label, classification, class_id, run_id "
                    "FROM requests WHERE run_id = ? ORDER BY commit_cursor",
                    (snapshot["run_id"],),
                ).fetchall()
                alerts = connection.execute(
                    "SELECT alert.alert_id, alert.request_id, alert.run_id, request.classification, "
                    "request.class_id, alert.category FROM alerts AS alert "
                    "JOIN requests AS request USING (request_id) WHERE alert.run_id = ?",
                    (snapshot["run_id"],),
                ).fetchall()
                items = connection.execute(
                    "SELECT record_number, inference_state, save_state, request_id, alert_id "
                    "FROM run_items WHERE run_id = ? ORDER BY record_number",
                    (snapshot["run_id"],),
                ).fetchall()
            self.assertEqual(len(predictions), 2)
            self.assertTrue(all(row[1] in {"normal", "sql_injection"} for row in predictions))
            self.assertTrue(all(row[2] == "malicious" for row in predictions))
            self.assertTrue(all(row[4] == snapshot["run_id"] for row in predictions))
            self.assertEqual(len(alerts), 2)
            self.assertTrue(all(row[3] == "malicious" and row[4] == row[5] for row in alerts))
            self.assertTrue(all(row[2] == snapshot["run_id"] for row in alerts))
            self.assertEqual(len(items), 2)
            self.assertEqual([row[0] for row in items], [1, 2])
            self.assertTrue(all(row[1:3] == ("succeeded", "saved") for row in items))
            self.assertEqual({row[3] for row in items}, {row[0] for row in predictions})
            self.assertEqual({row[4] for row in items}, {row[0] for row in alerts})

    def test_mock_provenance_requires_verified_pack_and_is_reported(self):
        mock_bundle = self.root / "mock_bundle"
        manifest = build_valid_bundle(mock_bundle)
        mock_samples = self.root / "mock_samples"
        write_valid_sample_pack(mock_samples, manifest)
        settings = load_settings({
            "PRISM_DB_PATH": str(self.root / "mock.sqlite3"),
            "PRISM_BUNDLE_DIR": str(mock_bundle),
            "PRISM_SAMPLES_DIR": str(mock_samples),
            "PRISM_ALLOW_MOCKS": "true",
        })
        app = create_app(settings)
        with TestClient(app, base_url=f"http://{settings.host}:{settings.port}", raise_server_exceptions=False) as client:
            body = self.start_body(
                operation_key="mock_simulation_1",
                model_id="decision_tree",
                expected_model_version="mock-decision_tree-v1",
                expected_source="mock",
            )
            response = client.post("/api/v1/runs/simulation", json=body)
            self.assertEqual(response.status_code, 201, response.text)
            settled = self.wait_for_terminal_with(client, response.json()["run_id"])
            self.assertEqual(settled["source"], "mock")
            self.assertEqual(settled["bundle_id"], manifest["bundle_id"])
            self.assertEqual(settled["saved_count"], 2)

    def test_normal_simulation_predictions_do_not_create_alerts(self):
        bundle = self.root / "normal_bundle"
        manifest = build_valid_bundle(bundle, bias=np.array([1.0, 0.0]))
        samples = self.root / "normal_samples"
        write_valid_sample_pack(samples, manifest)
        settings = load_settings({
            "PRISM_DB_PATH": str(self.root / "normal.sqlite3"),
            "PRISM_BUNDLE_DIR": str(bundle),
            "PRISM_SAMPLES_DIR": str(samples),
        })
        app = create_app(settings)
        with TestClient(app, base_url=f"http://{settings.host}:{settings.port}", raise_server_exceptions=False) as client:
            response = client.post("/api/v1/runs/simulation", json=self.start_body())
            self.assertEqual(response.status_code, 201, response.text)
            settled = self.wait_for_terminal_with(client, response.json()["run_id"])
            self.assertEqual(settled["saved_count"], 2)
            with connect_database(self.root / "normal.sqlite3") as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 0)

    def wait_for_terminal_with(self, client, run_id):
        deadline = time.monotonic() + 15
        snapshot = None
        while time.monotonic() < deadline:
            response = client.get(f"/api/v1/runs/simulation/{run_id}")
            self.assertEqual(response.status_code, 200, response.text)
            snapshot = response.json()
            if snapshot["state"] in {"completed", "failed", "interrupted", "stopped"}:
                return snapshot
            time.sleep(0.02)
        self.fail(f"simulation did not settle before timeout, last snapshot was {snapshot}")

    def test_key_conflicts_precede_readiness_and_different_key_conflicts_while_active(self):
        entered = Event()
        release = Event()
        from backend.services import simulation

        def held_inference(model, request_text):
            entered.set()
            release.wait(timeout=3)
            from backend.services.inference import run_inference
            return run_inference(model, request_text)

        with patch.object(simulation, "run_inference", side_effect=held_inference):
            gate = Barrier(3)
            def submit_same_key():
                gate.wait(timeout=2)
                return self.client.post("/api/v1/runs/simulation", json=self.start_body())
            with ThreadPoolExecutor(max_workers=2) as pool:
                requests = [pool.submit(submit_same_key) for _ in range(2)]
                gate.wait(timeout=2)
                overlapping = [future.result(timeout=4) for future in requests]
            self.assertEqual(sorted(response.status_code for response in overlapping), [200, 201])
            self.assertEqual(overlapping[0].json()["run_id"], overlapping[1].json()["run_id"])
            started = next(response for response in overlapping if response.status_code == 201)
            self.assertTrue(entered.wait(timeout=2))
            same_key = self.client.post("/api/v1/runs/simulation", json=self.start_body())
            self.assertEqual(same_key.status_code, 200)
            self.assertEqual(same_key.json()["run_id"], started.json()["run_id"])
            active = self.client.post("/api/v1/runs/simulation", json=self.start_body(operation_key="other_sim_123"))
            self.assertEqual(active.status_code, 409)
            self.assertEqual(active.json()["error"]["code"], "RUN_ALREADY_ACTIVE")
            changed = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=3.0))
            self.assertEqual(changed.status_code, 409)
            self.assertEqual(changed.json()["error"]["code"], "OPERATION_KEY_CONFLICT")
            unknown = self.client.post("/api/v1/runs/simulation", json=self.start_body(
                operation_key="another_unknown",
                model_id="unlisted",
                expected_model_version="r1",
            ))
            self.assertEqual(unknown.json()["error"]["code"], "RUN_ALREADY_ACTIVE")
            release.set()
        self.assertEqual(self.wait_for_terminal(started.json()["run_id"])["state"], "completed")

        entered.clear()
        release.clear()
        gate = Barrier(3)
        def submit_different_key(key):
            gate.wait(timeout=2)
            return self.client.post(
                "/api/v1/runs/simulation",
                json=self.start_body(operation_key=key),
            )
        with patch.object(simulation, "run_inference", side_effect=held_inference):
            with ThreadPoolExecutor(max_workers=2) as pool:
                requests = [
                    pool.submit(submit_different_key, "parallel_simulation_a"),
                    pool.submit(submit_different_key, "parallel_simulation_b"),
                ]
                gate.wait(timeout=2)
                responses = [future.result(timeout=4) for future in requests]
            self.assertEqual(sorted(response.status_code for response in responses), [201, 409])
            self.assertEqual(
                next(response for response in responses if response.status_code == 409).json()["error"]["code"],
                "RUN_ALREADY_ACTIVE",
            )
            admitted = next(response for response in responses if response.status_code == 201)
            self.assertTrue(entered.wait(timeout=2))
            release.set()
        self.assertEqual(self.wait_for_terminal(admitted.json()["run_id"])["state"], "completed")

    def test_rates_stale_identity_pack_change_and_unknown_run(self):
        coordinator = self.app.state.simulation_coordinator
        for rate in (0.5, 0.75, 10.0):
            body = self.start_body(operation_key=f"rate_test_{str(rate).replace('.', '_')}", requests_per_second=rate)
            with self.controlled_pacing() as (now, deadlines):
                response = self.client.post("/api/v1/runs/simulation", json=body)
                self.assertEqual(response.status_code, 201, response.text)
                self.assertEqual(response.json()["effective_requests_per_second"], rate)
                run_id = response.json()["run_id"]
                now[0] = deadlines.get(timeout=5)
                self.client.portal.call(coordinator.notify_control, run_id)
                self.assertEqual(self.wait_for_terminal(run_id)["state"], "completed")
        stale = self.client.post("/api/v1/runs/simulation", json=self.start_body(
            operation_key="stale_identity", expected_model_version="old-revision",
        ))
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["error"]["code"], "MODEL_REVISION_MISMATCH")
        wrong_provider = self.client.post("/api/v1/runs/simulation", json=self.start_body(
            operation_key="stale_provider", expected_source="mock",
        ))
        self.assertEqual(wrong_provider.status_code, 409)
        self.assertEqual(wrong_provider.json()["error"]["code"], "MODEL_REVISION_MISMATCH")
        unknown = self.client.get("/api/v1/runs/simulation/no-such-run")
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(unknown.json()["error"]["code"], "RECORD_NOT_FOUND")

    def test_slow_inference_stays_sequential_without_catch_up_bursts(self):
        from backend.services import simulation
        from backend.services.inference import run_inference as actual_inference

        starts = []
        in_flight = 0
        max_in_flight = 0
        lock = Lock()
        def slow_inference(model, request_text):
            nonlocal in_flight, max_in_flight
            with lock:
                in_flight += 1
                max_in_flight = max(max_in_flight, in_flight)
            starts.append(time.monotonic())
            try:
                time.sleep(0.16)
                return actual_inference(model, request_text)
            finally:
                with lock:
                    in_flight -= 1

        with patch.object(simulation, "run_inference", side_effect=slow_inference):
            response = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=10.0))
            self.assertEqual(response.status_code, 201, response.text)
            settled = self.wait_for_terminal(response.json()["run_id"])
        self.assertEqual(settled["saved_count"], 2)
        self.assertEqual(len(starts), 2)
        self.assertGreaterEqual(starts[1] - starts[0], 0.14)
        self.assertEqual(max_in_flight, 1)

    def test_confirmed_inference_and_save_failures_preserve_committed_progress(self):
        from backend.services import simulation
        from backend.services.inference import PredictionFailedError, run_inference as actual_inference

        self.write_numbered_sample_pack(("normal", "sql_injection", "sql_injection", "normal"))
        db_path = self.root / "prism.sqlite3"
        with connect_database(db_path) as connection:
            connection.execute("""
                CREATE TRIGGER abort_third_save BEFORE UPDATE OF saved_count ON runs
                WHEN EXISTS (
                    SELECT 1 FROM run_items AS item
                    JOIN requests AS request ON request.request_id = item.request_id
                    JOIN alerts AS alert ON alert.alert_id = item.alert_id AND alert.request_id = request.request_id
                    WHERE item.run_id = NEW.run_id AND item.record_number = 3 AND item.save_state = 'saved'
                )
                BEGIN
                    SELECT RAISE(ABORT, 'private SQLite fault detail');
                END
            """)

        later_sample_started = Event()
        release_later_sample = Event()

        def infer(model, request_text):
            if "/sample-1" in request_text:
                raise PredictionFailedError(f"private inference detail: {request_text} ({self.root})")
            if "/sample-3" in request_text:
                later_sample_started.set()
                if not release_later_sample.wait(5):
                    raise AssertionError("later sample was not released")
            return actual_inference(model, request_text)

        with (
            patch.object(simulation, "run_inference", side_effect=infer),
            self.lose_confirmation_after_first_count("inference_failed_count") as confirmation_lost,
            self.assertLogs("prism.simulation", level="ERROR") as logs,
        ):
            response = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=10))
            self.assertEqual(response.status_code, 201, response.text)
            run_id = response.json()["run_id"]
            try:
                self.assertTrue(later_sample_started.wait(5))
                self.assertTrue(confirmation_lost.is_set())
                progress = self.client.get(f"/api/v1/runs/simulation/{run_id}")
                self.assertEqual(progress.status_code, 200, progress.text)
                self.assertEqual(progress.json()["state"], "running")
                self.assertEqual(progress.json()["saved_count"], 1)
                self.assertEqual(progress.json()["failed_count"], 2)
                self.assertEqual(progress.json()["inference_failed_count"], 1)
                self.assertEqual(progress.json()["storage_failed_count"], 1)
            finally:
                release_later_sample.set()
            settled = self.wait_for_terminal(run_id)

        self.assertEqual(settled["state"], "completed")
        self.assertEqual(settled["sample_count"], 4)
        self.assertEqual(settled["saved_count"], 2)
        self.assertEqual(settled["failed_count"], 2)
        self.assertEqual(settled["inference_failed_count"], 1)
        self.assertEqual(settled["storage_failed_count"], 1)
        self.assertFalse(settled["progress_incomplete"])
        self.assertIsNone(settled["failure_reason"])

        first = get_simulation_item_outcome(db_path, run_id, "sample-0")
        last = get_simulation_item_outcome(db_path, run_id, "sample-3")
        self.assertIsNotNone(first)
        self.assertIsNotNone(last)
        assert first is not None and last is not None
        self.assertEqual(first[:2], ("succeeded", "saved"))
        self.assertEqual(get_simulation_item_outcome(db_path, run_id, "sample-1"),
                         ("failed", "not_applicable", None, None))
        self.assertEqual(get_simulation_item_outcome(db_path, run_id, "sample-2"),
                         ("succeeded", "failed", None, None))
        self.assertEqual(last[:2], ("succeeded", "saved"))
        with connect_database(db_path) as connection:
            requests = connection.execute(
                "SELECT request_id, run_id, request_text FROM requests ORDER BY commit_cursor",
            ).fetchall()
            alerts = connection.execute("SELECT alert_id, request_id, run_id FROM alerts").fetchall()
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual([(row[0], row[1]) for row in requests],
                         [(first.request_id, run_id), (last.request_id, run_id)])
        self.assertIn("GET /sample-0 ", requests[0][2])
        self.assertIn("GET /sample-3 ", requests[1][2])
        self.assertCountEqual(alerts, [
            (first.alert_id, first.request_id, run_id), (last.alert_id, last.request_id, run_id),
        ])
        for private_value in (
            "/sample-", "example.test", self.root.name, "private inference detail", "private SQLite fault detail",
            "private commit confirmation detail",
        ):
            for payload in (response.text, progress.text, json.dumps(settled), *logs.output):
                self.assertNotIn(private_value, payload)

    def test_worker_does_not_advance_when_an_inference_failure_is_not_recorded(self):
        from backend.services import simulation
        from backend.services.inference import PredictionFailedError

        with connect_database(self.root / "prism.sqlite3") as connection:
            connection.execute("""
                CREATE TRIGGER ignore_inference_failure BEFORE UPDATE ON run_items
                WHEN NEW.inference_state = 'failed'
                BEGIN
                    SELECT RAISE(IGNORE);
                END
            """)

        with patch.object(simulation, "run_inference", side_effect=PredictionFailedError), self.assertLogs(
            "prism.simulation", level="ERROR"
        ):
            response = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=10))
            self.assertEqual(response.status_code, 201, response.text)
            run_id = response.json()["run_id"]
            settled = self.wait_for_terminal(run_id)
            self.assertEqual(settled["state"], "failed")

        self.assertTrue(settled["progress_incomplete"])
        self.assertEqual(settled["saved_count"], 0)
        self.assertEqual(settled["failed_count"], 0)
        with connect_database(self.root / "prism.sqlite3") as connection:
            items = connection.execute(
                "SELECT record_number, inference_state, save_state FROM run_items WHERE run_id = ?",
                (run_id,),
            ).fetchall()
        self.assertEqual(items, [(1, "pending", "pending")])

    def test_failed_coordinator_distinguishes_unscheduled_samples_and_preserves_start(self):
        from backend.services import simulation

        with connect_database(self.settings.db_path) as connection:
            connection.execute("""
                CREATE TRIGGER ignore_claim BEFORE INSERT ON run_items
                BEGIN
                    SELECT RAISE(IGNORE);
                END
            """)
        with (
            patch.object(simulation, "run_inference") as infer,
            self.assertLogs("prism.simulation", level="ERROR") as logs,
        ):
            start = self.client.post("/api/v1/runs/simulation", json=self.start_body())
            self.assertEqual(start.status_code, 201, start.text)
            run_id = start.json()["run_id"]
            snapshot = self.wait_for_terminal(run_id)
            replay = self.client.post("/api/v1/runs/simulation", json=self.start_body())
            operation = self.client.get("/api/v1/operations/simulation_123")
            infer.assert_not_called()

        self.assertEqual(snapshot["state"], "failed")
        self.assertEqual(snapshot["failure_reason"], {
            "code": "SIMULATION_FAILED", "message": "Simulation could not be completed.",
        })
        self.assertFalse(snapshot["progress_incomplete"])
        self.assertEqual((snapshot["saved_count"], snapshot["failed_count"]), (0, 0))
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json(), snapshot)
        self.assertEqual(operation.status_code, 200, operation.text)
        self.assertEqual(operation.json()["state"], "committed")
        self.assertFalse(operation.json()["retry_eligible"])
        self.assertEqual(operation.json()["result"], snapshot)
        for payload in (replay.text, operation.text, *logs.output):
            self.assertNotIn(str(self.root), payload)

    def test_fatal_worker_handoff_keeps_committed_start_recoverable(self):
        from backend.services import simulation

        coordinator = self.app.state.simulation_coordinator
        with (
            patch.object(coordinator, "clock", side_effect=RuntimeError(str(self.root))),
            patch.object(simulation, "run_inference") as infer,
            self.assertLogs("prism.simulation", level="ERROR") as logs,
        ):
            body = self.start_body()
            start = self.client.post("/api/v1/runs/simulation", json=body)
            self.assertEqual(start.status_code, 201, start.text)
            failed = start.json()
            self.assertEqual(failed["state"], "failed")
            self.assertEqual(failed["failure_reason"]["code"], "SIMULATION_FAILED")
            self.assertFalse(failed["progress_incomplete"])
            operation = self.client.get(f"/api/v1/operations/{body['operation_key']}")
            self.assertEqual(operation.status_code, 200, operation.text)
            self.assertEqual(operation.json()["state"], "committed")
            self.assertEqual(operation.json()["result"], failed)
            replay = self.client.post("/api/v1/runs/simulation", json=body)
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.json(), failed)
            infer.assert_not_called()
        self.assertNotIn(str(self.root), "\n".join((start.text, operation.text, replay.text, *logs.output)))

    def test_lost_completion_acknowledgement_preserves_committed_terminal_state(self):
        from backend.services import simulation

        complete = simulation.complete_simulation_if_running
        finish = simulation.finish_simulation
        finalized = Event()

        def lose_acknowledgement(*args, **kwargs):
            complete(*args, **kwargs)
            raise sqlite3.OperationalError("private completion detail")

        def observe_recovery(*args, **kwargs):
            try:
                return finish(*args, **kwargs)
            finally:
                finalized.set()

        with (
            patch.object(simulation, "complete_simulation_if_running", side_effect=lose_acknowledgement),
            patch.object(simulation, "finish_simulation", side_effect=observe_recovery),
            self.assertLogs("prism.simulation", level="ERROR") as logs,
        ):
            body = self.start_body(requests_per_second=10)
            start = self.client.post("/api/v1/runs/simulation", json=body)
            self.assertEqual(start.status_code, 201, start.text)
            self.assertTrue(finalized.wait(5))
            replay = self.client.post("/api/v1/runs/simulation", json=body)

        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["state"], "completed")
        self.assertEqual(replay.json()["saved_count"], 2)
        self.assertFalse(replay.json()["progress_incomplete"])
        self.assertIsNone(replay.json()["failure_reason"])
        self.assertNotIn("private completion detail", "\n".join(logs.output))

    def test_unreadable_settlement_keeps_admission_blocked_until_restart(self):
        from backend.services import simulation
        from backend.services.inference import run_inference as actual_inference

        self.write_numbered_sample_pack()
        body = self.start_body(requests_per_second=10)
        db_path = self.settings.db_path
        rejected_terminal = Event()
        deny_reads = Event()
        dispatches = []
        execute_sql = ManagedConnection.execute
        private_detail = f"private settlement fault /sample-1 {self.root}"

        def inject_faults(connection, sql, *args):
            if sql.startswith("UPDATE runs SET state = ?, updated_at = ?, finished_at = ?, failure_reason"):
                rejected_terminal.set()
                raise sqlite3.OperationalError(private_detail)
            if sql.startswith("UPDATE runs SET saved_count") and len(dispatches) == 2:
                raise sqlite3.OperationalError(private_detail)
            if sql.startswith("SELECT inference_state, save_state, request_id, alert_id") and len(dispatches) == 2:
                raise sqlite3.OperationalError(private_detail)
            if deny_reads.is_set() and sql.startswith("SELECT run_id, mode, model_id, model_revision"):
                raise sqlite3.OperationalError(private_detail)
            return execute_sql(connection, sql, *args)

        def infer(model, request_text):
            dispatches.append(request_text)
            return actual_inference(model, request_text)

        with patch.object(simulation, "run_inference", side_effect=infer), self.assertLogs(
            "prism.simulation", level="ERROR"
        ) as logs:
            with patch.object(ManagedConnection, "execute", new=inject_faults):
                start = self.client.post("/api/v1/runs/simulation", json=body)
                self.assertEqual(start.status_code, 201, start.text)
                run_id = start.json()["run_id"]
                status_url = f"/api/v1/runs/simulation/{run_id}"
                operation_url = f"/api/v1/operations/{body['operation_key']}"
                self.assertTrue(rejected_terminal.wait(5))
                snapshot = self.client.get(status_url)
                self.assertEqual(snapshot.status_code, 200, snapshot.text)
                self.assertEqual(snapshot.json()["state"], "running")
                self.assertTrue(snapshot.json()["progress_incomplete"])
                self.assertEqual((snapshot.json()["saved_count"], snapshot.json()["failed_count"]), (1, 0))
                current_url = "/api/v1/runs/simulation/current"
                self.assertEqual(self.client.get(current_url).json(), snapshot.json())
                self.assertEqual(self.client.get("/api/v1/readiness").json()["active_simulation"], snapshot.json())
                blocked = self.client.post("/api/v1/runs/simulation", json={**body, "operation_key": "fresh_run"})
                self.assertEqual(blocked.status_code, 409, blocked.text)
                self.assertEqual(blocked.json()["error"]["code"], "RUN_ALREADY_ACTIVE")
                control = self.control(run_id, "set_speed", requests_per_second=2)
                self.assertEqual(control.status_code, 500, control.text)
                self.assertEqual(control.json()["error"]["code"], "STORAGE_FAILED")
                # Replay reads stay available while SQLite's writer slot is occupied.
                with connect_database(db_path) as writer:
                    writer.execute("BEGIN IMMEDIATE")
                    replay = self.client.post("/api/v1/runs/simulation", json=body)
                    self.assertEqual(replay.status_code, 200, replay.text)
                    self.assertEqual(replay.json(), snapshot.json())
                    self.assertEqual(self.client.get(operation_url).json()["result"], snapshot.json())

                deny_reads.set()
                for response in (self.client.get(status_url), self.client.get(operation_url), self.client.get(current_url),
                                 self.client.post("/api/v1/runs/simulation", json=body)):
                    self.assertEqual(response.status_code, 500, response.text)
                    self.assertEqual(response.json()["error"]["code"], "STORAGE_FAILED")
                    self.assertNotIn(private_detail, response.text)
                readiness = self.client.get("/api/v1/readiness")
                self.assertEqual(readiness.status_code, 200, readiness.text)
                self.assertIsNone(readiness.json()["active_simulation"])
                self.assertEqual(readiness.json()["storage"]["reason"]["code"], "STORAGE_UNAVAILABLE")
                self.assertEqual(readiness.json()["sample_pack"]["status"], "ready")
                self.assertNotIn(private_detail, readiness.text)
                self.close_client()

            saved = get_simulation_item_outcome(db_path, run_id, "sample-0")
            self.assertIsNotNone(saved)
            assert saved is not None
            self.assertTrue(saved.request_id)
            self.assertTrue(saved.alert_id)
            self.assertEqual(get_simulation_item_outcome(db_path, run_id, "sample-1"),
                             ("pending", "pending", None, None))
            self.assertIsNone(get_simulation_item_outcome(db_path, run_id, "sample-2"))

            self.open_client()
            interrupted = self.client.get(status_url)
            expected = {**snapshot.json(), "state": "interrupted"}
            self.assertEqual(interrupted.status_code, 200, interrupted.text)
            self.assertEqual(interrupted.json(), expected)
            self.assertEqual(self.client.get(current_url).json(), expected)
            self.assertIsNone(self.client.get("/api/v1/readiness").json()["active_simulation"])
            operation = self.client.get(operation_url)
            self.assertEqual(operation.status_code, 200, operation.text)
            self.assertEqual(operation.json()["state"], "committed")
            self.assertFalse(operation.json()["retry_eligible"])
            self.assertEqual(operation.json()["result"], expected)
            replay = self.client.post("/api/v1/runs/simulation", json=body)
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.json(), expected)
            self.assertEqual(len(dispatches), 2)
            self.assertEqual(get_simulation_item_outcome(db_path, run_id, "sample-0"), saved)

            new_start = self.client.post("/api/v1/runs/simulation", json={**body, "operation_key": "fresh_run"})
            self.assertEqual(new_start.status_code, 201, new_start.text)
            self.assertNotEqual(new_start.json()["run_id"], run_id)
            self.assertEqual(self.wait_for_terminal(new_start.json()["run_id"])["saved_count"], 3)
            self.assertEqual(len(dispatches), 5)

        for private_value in (str(self.root), "/sample-", "example.test", "private settlement fault"):
            for payload in (snapshot.text, interrupted.text, operation.text, replay.text, *logs.output):
                self.assertNotIn(private_value, payload)

    def test_startup_preserves_confirmed_progress_from_each_nonterminal_state(self):
        from backend.services import simulation

        body = self.start_body()
        with self.controlled_pacing() as (_now, deadlines):
            start = self.client.post("/api/v1/runs/simulation", json=body)
            self.assertEqual(start.status_code, 201, start.text)
            run_id = start.json()["run_id"]
            self.assertEqual(deadlines.get(timeout=5), 0.5)
            paused = self.control(run_id, "pause")
            self.assertEqual(paused.status_code, 200, paused.text)
            self.assertEqual(paused.json()["state"], "paused")
            self.assertEqual(paused.json()["saved_count"], 1)
        self.close_client()

        db_path = self.settings.db_path
        original_outcomes = self.saved_run_links(run_id)
        self.assertEqual(len(original_outcomes), 1)
        for state in ("starting", "running", "pausing", "paused", "stopping"):
            with self.subTest(state=state), patch.object(simulation, "run_inference") as infer:
                if state == "starting":
                    self.open_client()
                    fixture_body = self.start_body(operation_key="starting_fixture")
                    # Simulate an exit after admission committed and before the worker began.
                    with patch.object(self.app.state.simulation_coordinator, "start"):
                        admitted = self.client.post("/api/v1/runs/simulation", json=fixture_body)
                    self.assertEqual(admitted.status_code, 201, admitted.text)
                    self.close_client()
                    fixture_id = admitted.json()["run_id"]
                    expected = {**admitted.json(), "state": "interrupted"}
                else:
                    fixture_id = run_id
                    fixture_body = body
                    expected = {**paused.json(), "state": "interrupted"}
                    # Restore the persisted state a process exit would leave after a confirmed save.
                    with connect_database(db_path) as connection:
                        connection.execute("UPDATE runs SET state = ?, finished_at = NULL WHERE run_id = ?",
                                           (state, run_id))
                self.open_client()
                try:
                    restored = self.client.get(f"/api/v1/runs/simulation/{fixture_id}")
                    self.assertEqual(restored.status_code, 200, restored.text)
                    self.assertEqual(restored.json(), expected)
                    replay = self.client.post("/api/v1/runs/simulation", json=fixture_body)
                    self.assertEqual(replay.status_code, 200, replay.text)
                    self.assertEqual(replay.json(), expected)
                    operation = self.client.get(f"/api/v1/operations/{fixture_body['operation_key']}")
                    self.assertEqual(operation.status_code, 200, operation.text)
                    self.assertEqual(operation.json()["state"], "committed")
                    self.assertEqual(operation.json()["result"], expected)
                    self.assertEqual(self.saved_run_links(run_id), original_outcomes)
                    infer.assert_not_called()
                finally:
                    self.close_client()

    def saved_run_links(self, run_id):
        with connect_database(self.settings.db_path) as connection:
            return connection.execute(
                "SELECT commit_cursor, request.request_id, alert.alert_id FROM requests AS request "
                "LEFT JOIN alerts AS alert ON alert.request_id = request.request_id "
                "WHERE request.run_id = ? ORDER BY commit_cursor", (run_id,),
            ).fetchall()

    def test_shutdown_settles_in_flight_item_before_reopening_the_database(self):
        from backend.services import simulation
        from backend.services.inference import run_inference as actual_inference

        entered = Event()
        release = Event()
        shutting_down = Event()
        dispatches = []
        coordinator = self.app.state.simulation_coordinator
        shutdown = coordinator.shutdown

        def infer(model, request_text):
            dispatches.append(request_text)
            entered.set()
            if not release.wait(5):
                raise AssertionError("in-flight inference was not released")
            return actual_inference(model, request_text)

        async def observe_shutdown():
            shutting_down.set()
            await shutdown()

        with patch.object(simulation, "run_inference", side_effect=infer):
            start = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=10))
            self.assertEqual(start.status_code, 201, start.text)
            run_id = start.json()["run_id"]
            with patch.object(coordinator, "shutdown", new=observe_shutdown), ThreadPoolExecutor(1) as executor:
                try:
                    self.assertTrue(entered.wait(5))
                    closing = executor.submit(self.close_client)
                    self.assertTrue(shutting_down.wait(5))
                    self.assertFalse(closing.done())
                finally:
                    release.set()
                closing.result(timeout=5)

            self.open_client()
            restarted = self.client.get(f"/api/v1/runs/simulation/{run_id}")
            self.assertEqual(restarted.status_code, 200, restarted.text)
            self.assertEqual(restarted.json()["state"], "interrupted")
            self.assertEqual(restarted.json()["saved_count"], 1)
            self.assertFalse(restarted.json()["progress_incomplete"])
            self.assertEqual(len(self.saved_run_links(run_id)), 1)
            self.assertEqual(len(dispatches), 1)

    def test_wrong_mode_run_id_is_not_exposed_by_simulation_read(self):
        with connect_database(self.root / "prism.sqlite3") as connection:
            now = "2026-11-29T00:00:00Z"
            connection.execute(
                "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, provider, bundle_id, "
                "state, created_at, updated_at) VALUES ('bulk-fixture', 'bulk', 'staging', 'logistic_regression', "
                "'lr-fixture-1', 'trained', 'bundle-fixture-1', 'completed', ?, ?)",
                (now, now),
            )
        response = self.client.get("/api/v1/runs/simulation/bulk-fixture")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "RECORD_NOT_FOUND")

    def control(self, run_id, action, **extra):
        return self.client.patch(
            f"/api/v1/runs/simulation/{run_id}",
            json={"action": action, **extra},
        )

    @contextmanager
    def controlled_pacing(self):
        coordinator = self.app.state.simulation_coordinator
        now = [0.0]
        coordinator.clock = lambda: now[0]
        deadlines: Queue[float] = Queue()
        wait_until = coordinator._wait_until

        async def observe_wait(control, deadline):
            if deadline > now[0]:
                deadlines.put(deadline)
                # Only an explicit clock step or a real control wakes the test.
                await wait_until(control, now[0] + 30)

        with patch.object(coordinator, "_wait_until", side_effect=observe_wait):
            yield now, deadlines

    def write_numbered_sample_pack(self, classes=("normal", "sql_injection", "normal")):
        manifest = json.loads((self.bundle_dir / "manifest.json").read_text(encoding="utf-8"))
        write_valid_sample_pack(self.samples_dir, manifest, samples=[
            {
                "sample_id": f"sample-{index}",
                "class_id": class_id,
                "request_text": f"GET /sample-{index} HTTP/1.1\r\nHost: example.test\r\n\r\n",
            }
            for index, class_id in enumerate(classes)
        ])

    def test_speed_control_persists_fractional_rate_during_slow_inference(self):
        from backend.services import simulation
        from backend.services.inference import run_inference as actual_inference

        self.write_numbered_sample_pack()
        entered = Event()
        release = Event()
        second_started = Event()
        starts = []

        def held_inference(model, request_text):
            starts.append(now[0])
            if len(starts) == 1:
                entered.set()
                release.wait(timeout=3)
            elif len(starts) == 2:
                second_started.set()
            return actual_inference(model, request_text)

        with (
            self.controlled_pacing() as (now, deadlines),
            patch.object(simulation, "run_inference", side_effect=held_inference),
        ):
            try:
                started = self.client.post("/api/v1/runs/simulation", json=self.start_body())
                self.assertEqual(started.status_code, 201, started.text)
                run_id = started.json()["run_id"]
                self.assertTrue(entered.wait(timeout=2))

                now[0] = 1.0
                changed = self.control(run_id, "set_speed", requests_per_second=1.25)
                self.assertEqual(changed.status_code, 200, changed.text)
                snapshot = changed.json()
                self.assertEqual(snapshot["effective_requests_per_second"], 1.25)
                self.assertEqual(snapshot["state"], "running")
                self.assertEqual(snapshot["saved_count"], 0)
                self.assertEqual(changed.headers["cache-control"], "no-store")
                self.assertEqual(self.client.get(f"/api/v1/runs/simulation/{run_id}").json(), snapshot)
                replay = self.client.post("/api/v1/runs/simulation", json=self.start_body())
                self.assertEqual(replay.status_code, 200, replay.text)
                self.assertEqual(replay.json(), snapshot)
                self.assertEqual(starts, [0.0])
                now[0] = 10.0
            finally:
                release.set()

            self.assertTrue(second_started.wait(timeout=2))
            self.assertAlmostEqual(deadlines.get(timeout=2), 10.8)
            self.assertEqual(starts, [0.0, 10.0])
            now[0] = 10.8
            self.client.portal.call(self.app.state.simulation_coordinator.notify_control, run_id)
            settled = self.wait_for_terminal(run_id)
        self.assertEqual(settled["state"], "completed")
        self.assertEqual(settled["saved_count"], 3)
        self.assertEqual(settled["effective_requests_per_second"], 1.25)
        self.assertEqual(starts, [0.0, 10.0, 10.8])

    def test_speed_control_rebases_a_pending_dispatch(self):
        from backend.services import simulation
        from backend.services.inference import run_inference as actual_inference

        self.write_numbered_sample_pack()
        coordinator = self.app.state.simulation_coordinator
        starts = []

        def track_inference(model, request_text):
            starts.append(now[0])
            return actual_inference(model, request_text)

        with (
            self.controlled_pacing() as (now, deadlines),
            patch.object(simulation, "run_inference", side_effect=track_inference),
        ):
            started = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=0.5))
            self.assertEqual(started.status_code, 201, started.text)
            run_id = started.json()["run_id"]
            self.assertEqual(deadlines.get(timeout=2), 2.0)

            now[0] = 0.25
            changed = self.control(run_id, "set_speed", requests_per_second=10)
            self.assertEqual(changed.status_code, 200, changed.text)
            self.assertEqual(changed.json()["effective_requests_per_second"], 10.0)
            self.assertAlmostEqual(deadlines.get(timeout=2), 0.35)
            self.assertEqual(starts, [0.0])

            now[0] = 0.30
            self.client.portal.call(coordinator.notify_control, run_id)
            self.assertAlmostEqual(deadlines.get(timeout=2), 0.35)
            self.assertEqual(starts, [0.0])
            now[0] = 0.35
            self.client.portal.call(coordinator.notify_control, run_id)
            self.assertAlmostEqual(deadlines.get(timeout=2), 0.45)
            self.assertEqual(starts, [0.0, 0.35])

            now[0] = 0.40
            changed = self.control(run_id, "set_speed", requests_per_second=0.5)
            self.assertEqual(changed.status_code, 200, changed.text)
            self.assertEqual(changed.json()["effective_requests_per_second"], 0.5)
            self.assertAlmostEqual(deadlines.get(timeout=2), 2.40)
            now[0] = 0.45
            self.client.portal.call(coordinator.notify_control, run_id)
            self.assertAlmostEqual(deadlines.get(timeout=2), 2.40)
            self.assertEqual(starts, [0.0, 0.35])

            now[0] = 2.40
            self.client.portal.call(coordinator.notify_control, run_id)
            settled = self.wait_for_terminal(run_id)

        self.assertEqual(settled["saved_count"], 3)
        self.assertEqual(starts, [0.0, 0.35, 2.40])

    def test_speed_control_while_paused_takes_effect_on_explicit_resume(self):
        with self.controlled_pacing() as (now, deadlines):
            started = self.client.post("/api/v1/runs/simulation", json=self.start_body())
            self.assertEqual(started.status_code, 201, started.text)
            run_id = started.json()["run_id"]
            self.assertEqual(deadlines.get(timeout=2), 0.5)
            paused = self.control(run_id, "pause")
            self.assertEqual(paused.json()["state"], "paused")

            now[0] = 5.0
            changed = self.control(run_id, "set_speed", requests_per_second=0.5)
            self.assertEqual(changed.status_code, 200, changed.text)
            self.assertEqual(changed.json()["state"], "paused")
            self.assertEqual(changed.json()["effective_requests_per_second"], 0.5)
            self.assertEqual(changed.json()["saved_count"], 1)

            now[0] = 10.0
            resumed = self.control(run_id, "resume")
            self.assertEqual(resumed.status_code, 200, resumed.text)
            self.assertEqual(resumed.json()["effective_requests_per_second"], 0.5)
            self.assertEqual(deadlines.get(timeout=2), 12.0)
            self.assertEqual(self.client.get(f"/api/v1/runs/simulation/{run_id}").json()["saved_count"], 1)

            now[0] = 12.0
            self.client.portal.call(self.app.state.simulation_coordinator.notify_control, run_id)
            settled = self.wait_for_terminal(run_id)

        self.assertEqual(settled["saved_count"], 2)
        self.assertEqual(settled["effective_requests_per_second"], 0.5)

    def test_speed_control_requires_a_strict_numeric_rate(self):
        invalid_bodies = [
            {"action": "set_speed"},
            {"action": "set_speed", "requests_per_second": 2, "extra": True},
            *(
                {"action": "set_speed", "requests_per_second": rate}
                for rate in (None, True, "2", 0.49, 10.01, float("inf"), float("nan"), 10**400)
            ),
            *({"action": action, "requests_per_second": 2} for action in ("pause", "resume", "stop")),
        ]
        for body in invalid_bodies:
            with self.subTest(body=body):
                response = self.client.patch(
                    "/api/v1/runs/simulation/no-such-run",
                    content=json.dumps(body),
                    headers={"content-type": "application/json"},
                )
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["error"]["code"], "INVALID_INPUT")

    def test_simulation_rate_rejects_json_integer_beyond_decoder_digit_limit(self):
        for method, path, body in (
            ("POST", "/api/v1/runs/simulation", self.start_body(requests_per_second="oversized")),
            ("PATCH", "/api/v1/runs/simulation/no-such-run", {
                "action": "set_speed", "requests_per_second": "oversized",
            }),
        ):
            with self.subTest(method=method):
                response = self.client.request(
                    method,
                    path,
                    content=json.dumps(body).replace('"oversized"', "9" * 5000),
                    headers={"content-type": "application/json"},
                )
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["error"]["code"], "INVALID_INPUT")

    def test_speed_control_rejects_all_other_simulation_states(self):
        cases = ("starting", "pausing", "stopping", "stopped", "completed", "interrupted", "failed")
        with connect_database(self.root / "prism.sqlite3") as connection:
            timestamp = "2026-11-29T00:00:00Z"
            connection.execute(
                "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, provider, bundle_id, "
                "state, effective_rate, created_at, updated_at) VALUES ('fixture-run', 'simulation', 'fixture', "
                "'logistic_regression', 'lr-fixture-1', 'trained', 'bundle-fixture-1', 'starting', 2.0, ?, ?)",
                (timestamp, timestamp),
            )
        for state in cases:
            with self.subTest(state=state):
                with connect_database(self.root / "prism.sqlite3") as connection:
                    connection.execute("UPDATE runs SET state = ? WHERE run_id = 'fixture-run'", (state,))
                response = self.control("fixture-run", "set_speed", requests_per_second=1.25)
                self.assertEqual(response.status_code, 409, response.text)
                self.assertEqual(response.json()["error"]["code"], "INVALID_RUN_TRANSITION")
                snapshot = self.client.get("/api/v1/runs/simulation/fixture-run").json()
                self.assertEqual(snapshot["effective_requests_per_second"], 2.0)

    def test_pause_settles_committed_save_even_if_connection_close_raises(self):
        from backend.services import simulation
        from backend.services.inference import run_inference as actual_inference

        entered = Event()
        release = Event()
        starts = []

        def held_inference(model, request_text):
            starts.append(request_text)
            if len(starts) == 1:
                entered.set()
                release.wait(timeout=3)
            return actual_inference(model, request_text)

        with (
            patch.object(simulation, "run_inference", side_effect=held_inference),
            self.lose_confirmation_after_first_count("saved_count") as confirmation_lost,
        ):
            started = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=10.0))
            self.assertEqual(started.status_code, 201, started.text)
            run_id = started.json()["run_id"]
            try:
                self.assertTrue(entered.wait(timeout=2))
                paused = self.control(run_id, "pause")
                self.assertEqual(paused.status_code, 200, paused.text)
                self.assertEqual(paused.json()["state"], "pausing")
                self.assertEqual(self.client.get(f"/api/v1/runs/simulation/{run_id}").json()["state"], "pausing")
                self.assertEqual(self.control(run_id, "resume").status_code, 409)
            finally:
                release.set()

            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                paused = self.client.get(f"/api/v1/runs/simulation/{run_id}")
                if paused.json()["state"] in {"paused", "failed"}:
                    break
                time.sleep(0.01)
            self.assertTrue(confirmation_lost.is_set())
            self.assertEqual(paused.json()["state"], "paused")
            self.assertEqual(paused.json()["saved_count"], 1)
            self.assertEqual(paused.json()["failed_count"], 0)
            self.assertEqual(len(starts), 1)

            resumed = self.control(run_id, "resume")
            self.assertEqual(resumed.status_code, 200, resumed.text)
            self.assertEqual(resumed.json()["state"], "running")
            settled = self.wait_for_terminal(run_id)

        self.assertEqual(settled["state"], "completed")
        self.assertEqual(settled["saved_count"], 2)
        self.assertEqual(settled["failed_count"], 0)
        self.assertEqual(len(starts), 2)

    def test_stop_settles_in_flight_item_and_terminal_controls_conflict(self):
        from backend.services import simulation
        from backend.services.inference import run_inference as actual_inference

        entered = Event()
        release = Event()

        def held_inference(model, request_text):
            entered.set()
            release.wait(timeout=3)
            return actual_inference(model, request_text)

        with patch.object(simulation, "run_inference", side_effect=held_inference):
            started = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=10.0))
            run_id = started.json()["run_id"]
            self.assertTrue(entered.wait(timeout=2))
            stopping = self.control(run_id, "stop")
            self.assertEqual(stopping.status_code, 200, stopping.text)
            self.assertEqual(stopping.json()["state"], "stopping")
            release.set()
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                stopped = self.client.get(f"/api/v1/runs/simulation/{run_id}")
                if stopped.json()["state"] == "stopped":
                    break
                time.sleep(0.01)

        self.assertEqual(stopped.json()["state"], "stopped")
        self.assertEqual(stopped.json()["saved_count"], 1)
        self.assertEqual(self.control(run_id, "resume").status_code, 409)
        self.assertEqual(self.control(run_id, "stop").json()["error"]["code"], "INVALID_RUN_TRANSITION")

    def test_stop_from_paused_run_is_terminal_without_another_dispatch(self):
        from backend.services import simulation
        from backend.services.inference import run_inference as actual_inference

        now = [0.0]
        coordinator = self.app.state.simulation_coordinator
        coordinator.clock = lambda: now[0]
        starts = []
        first_started = Event()

        def track_inference(model, request_text):
            starts.append(request_text)
            first_started.set()
            return actual_inference(model, request_text)

        with patch.object(simulation, "run_inference", side_effect=track_inference):
            started = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=0.5))
            run_id = started.json()["run_id"]
            self.assertTrue(first_started.wait(timeout=2))
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                snapshot = self.client.get(f"/api/v1/runs/simulation/{run_id}").json()
                if snapshot["saved_count"] == 1 and snapshot["state"] == "running":
                    break
                time.sleep(0.005)
            self.assertEqual(self.control(run_id, "pause").json()["state"], "paused")
            stopped = self.control(run_id, "stop")
            self.assertEqual(stopped.status_code, 200, stopped.text)
            self.assertEqual(stopped.json()["state"], "stopped")

        self.assertEqual(len(starts), 1)

    def test_control_validation_unknown_run_and_final_item_pause(self):
        self.assertEqual(self.client.patch(
            "/api/v1/runs/simulation/no-such-run", json={"action": "pause"}
        ).json()["error"]["code"], "RECORD_NOT_FOUND")
        for body in (
            {"action": "pause", "requests_per_second": 2},
            {"action": "teleport"},
            {"action": "pause", "extra": True},
            {},
        ):
            response = self.client.patch("/api/v1/runs/simulation/no-such-run", json=body)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(response.json()["error"]["code"], "INVALID_INPUT")

        from backend.services import simulation
        from backend.services.inference import run_inference as actual_inference

        entered_last = Event()
        release_last = Event()
        starts = []

        def hold_last(model, request_text):
            starts.append(request_text)
            if len(starts) == 2:
                entered_last.set()
                release_last.wait(timeout=3)
            return actual_inference(model, request_text)

        with patch.object(simulation, "run_inference", side_effect=hold_last):
            started = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=10.0))
            run_id = started.json()["run_id"]
            self.assertTrue(entered_last.wait(timeout=2))
            paused = self.control(run_id, "pause")
            self.assertEqual(paused.status_code, 200, paused.text)
            release_last.set()
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                snapshot = self.client.get(f"/api/v1/runs/simulation/{run_id}").json()
                if snapshot["state"] == "paused":
                    break
                time.sleep(0.01)
            self.assertEqual(snapshot["state"], "paused")
            self.assertEqual(snapshot["saved_count"], 2)
            self.assertEqual(self.control(run_id, "resume").status_code, 200)
            settled = self.wait_for_terminal(run_id)

        self.assertEqual(settled["state"], "completed")
        self.assertEqual(settled["saved_count"], 2)
        self.assertEqual(len(starts), 2)

    def test_stop_wins_over_exhaustion_when_final_item_is_in_flight(self):
        from backend.services import simulation
        from backend.services.inference import run_inference as actual_inference

        entered_last = Event()
        release_last = Event()
        starts = []

        def hold_last(model, request_text):
            starts.append(request_text)
            if len(starts) == 2:
                entered_last.set()
                release_last.wait(timeout=3)
            return actual_inference(model, request_text)

        with patch.object(simulation, "run_inference", side_effect=hold_last):
            started = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=10.0))
            run_id = started.json()["run_id"]
            self.assertTrue(entered_last.wait(timeout=2))
            stopping = self.control(run_id, "stop")
            self.assertEqual(stopping.status_code, 200, stopping.text)
            self.assertEqual(stopping.json()["state"], "stopping")
            release_last.set()
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                snapshot = self.client.get(f"/api/v1/runs/simulation/{run_id}").json()
                if snapshot["state"] == "stopped":
                    break
                time.sleep(0.01)

        self.assertEqual(snapshot["state"], "stopped")
        self.assertEqual(snapshot["saved_count"], 2)
        self.assertEqual(len(starts), 2)

    def test_shutdown_wakes_paced_scheduler_and_marks_run_interrupted(self):
        from backend.services import simulation
        from backend.services.inference import run_inference as actual_inference

        now = [0.0]
        coordinator = self.app.state.simulation_coordinator
        coordinator.clock = lambda: now[0]
        started_inference = Event()

        def track_inference(model, request_text):
            started_inference.set()
            return actual_inference(model, request_text)

        with patch.object(simulation, "run_inference", side_effect=track_inference):
            started = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=0.5))
            run_id = started.json()["run_id"]
            self.assertTrue(started_inference.wait(timeout=2))
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                snapshot = self.client.get(f"/api/v1/runs/simulation/{run_id}").json()
                if snapshot["saved_count"] == 1 and snapshot["state"] == "running":
                    break
                time.sleep(0.005)
            self.client.portal.call(coordinator.shutdown)
            snapshot = self.client.get(f"/api/v1/runs/simulation/{run_id}").json()

        self.assertEqual(snapshot["state"], "interrupted")
        self.assertEqual(snapshot["saved_count"], 1)

    def test_pause_without_in_flight_work_wakes_scheduler_wait_and_uses_same_run_on_resume(self):
        from backend.services import simulation
        from backend.services.inference import run_inference as actual_inference

        now = [0.0]
        coordinator = self.app.state.simulation_coordinator
        coordinator.clock = lambda: now[0]
        starts = []
        first_started = Event()
        second_started = Event()

        def track_inference(model, request_text):
            starts.append(request_text)
            if len(starts) == 1:
                first_started.set()
            if len(starts) == 2:
                second_started.set()
            return actual_inference(model, request_text)

        with patch.object(simulation, "run_inference", side_effect=track_inference):
            started = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=0.5))
            run_id = started.json()["run_id"]
            self.assertTrue(first_started.wait(timeout=2))
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                status = self.client.get(f"/api/v1/runs/simulation/{run_id}").json()
                if status["saved_count"] == 1 and status["state"] == "running":
                    break
                time.sleep(0.005)

            paused = self.control(run_id, "pause")
            self.assertEqual(paused.status_code, 200, paused.text)
            self.assertEqual(paused.json()["state"], "paused")
            self.assertEqual(len(starts), 1)
            self.assertEqual(paused.headers["cache-control"], "no-store")

            resumed = self.control(run_id, "resume")
            self.assertEqual(resumed.status_code, 200, resumed.text)
            now[0] += 2.0
            self.client.portal.call(coordinator.notify_control, run_id)
            self.assertTrue(second_started.wait(timeout=2))
            settled = self.wait_for_terminal(run_id)

        self.assertEqual(settled["saved_count"], 2)
        self.assertEqual(len(starts), 2)

    def test_overlapping_controls_are_serialized_by_committed_state(self):
        from backend.services import simulation
        from backend.services.inference import run_inference as actual_inference

        entered = Event()
        release = Event()
        gate = Barrier(4)

        def held_inference(model, request_text):
            entered.set()
            release.wait(timeout=3)
            return actual_inference(model, request_text)

        with patch.object(simulation, "run_inference", side_effect=held_inference):
            started = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=10.0))
            run_id = started.json()["run_id"]
            self.assertTrue(entered.wait(timeout=2))

            def send(action, **extra):
                gate.wait(timeout=2)
                return self.control(run_id, action, **extra)

            try:
                with ThreadPoolExecutor(max_workers=3) as pool:
                    pause = pool.submit(send, "pause")
                    stop = pool.submit(send, "stop")
                    speed = pool.submit(send, "set_speed", requests_per_second=1.25)
                    gate.wait(timeout=2)
                    responses = (pause.result(timeout=3), stop.result(timeout=3))
                    speed_response = speed.result(timeout=3)
            finally:
                release.set()

        accepted = [response for response in responses if response.status_code == 200]
        rejected = [response for response in responses if response.status_code == 409]
        self.assertEqual((len(accepted), len(rejected)), (1, 1))
        self.assertEqual(rejected[0].json()["error"]["code"], "INVALID_RUN_TRANSITION")
        if speed_response.status_code == 200:
            self.assertEqual(speed_response.json()["state"], "running")
            self.assertEqual(speed_response.json()["effective_requests_per_second"], 1.25)
            expected_rate = 1.25
        else:
            self.assertEqual(speed_response.status_code, 409, speed_response.text)
            self.assertEqual(speed_response.json()["error"]["code"], "INVALID_RUN_TRANSITION")
            expected_rate = 10.0
        self.assertEqual(accepted[0].json()["effective_requests_per_second"], expected_rate)
        expected_state = "stopped" if accepted[0].json()["state"] == "stopping" else "paused"
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            terminal = self.client.get(f"/api/v1/runs/simulation/{run_id}").json()
            if terminal["state"] == expected_state:
                break
            time.sleep(0.01)
        self.assertEqual(terminal["state"], expected_state)
        self.assertEqual(terminal["effective_requests_per_second"], expected_rate)
        self.assertEqual(terminal["saved_count"], 1)

    def test_control_preserves_origin_json_and_wrong_mode_guards(self):
        start = self.client.post("/api/v1/runs/simulation", json=self.start_body(requests_per_second=10.0))
        run_id = start.json()["run_id"]
        invalid_host = self.client.patch(
            f"/api/v1/runs/simulation/{run_id}",
            content="{",
            headers={
                "host": "evil.example",
                "origin": "https://evil.example",
                "content-type": "application/json",
            },
        )
        self.assertEqual(invalid_host.status_code, 400)
        self.assertEqual(invalid_host.json()["error"]["code"], "INVALID_HOST")
        self.assertEqual(invalid_host.headers["cache-control"], "no-store")

        rejected = self.client.patch(
            f"/api/v1/runs/simulation/{run_id}",
            content="{",
            headers={"origin": "https://evil.example", "content-type": "application/json"},
        )
        self.assertEqual(rejected.status_code, 403)
        self.assertEqual(rejected.json()["error"]["code"], "ORIGIN_FORBIDDEN")
        self.assertEqual(rejected.headers["cache-control"], "no-store")

        malformed = self.client.patch(
            f"/api/v1/runs/simulation/{run_id}",
            content="{",
            headers={"content-type": "application/json"},
        )
        self.assertEqual(malformed.status_code, 400)
        self.assertEqual(malformed.json()["error"]["code"], "INVALID_JSON")
        self.assertEqual(malformed.headers["cache-control"], "no-store")

        invalid_schema = self.client.patch(
            f"/api/v1/runs/simulation/{run_id}", json={"action": "pause", "requests_per_second": 2}
        )
        self.assertEqual(invalid_schema.status_code, 422)
        self.assertEqual(invalid_schema.json()["error"]["code"], "INVALID_INPUT")

        with connect_database(self.root / "prism.sqlite3") as connection:
            now = "2026-11-29T00:00:00Z"
            connection.execute(
                "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, provider, bundle_id, "
                "state, created_at, updated_at) VALUES ('bulk-control-fixture', 'bulk', 'staging', "
                "'logistic_regression', 'lr-fixture-1', 'trained', 'bundle-fixture-1', 'completed', ?, ?)",
                (now, now),
            )
        wrong_mode = self.client.patch(
            "/api/v1/runs/simulation/bulk-control-fixture", json={"action": "stop"}
        )
        self.assertEqual(wrong_mode.status_code, 404)
        self.assertEqual(wrong_mode.json()["error"]["code"], "RECORD_NOT_FOUND")

    def test_mutation_origin_guard_and_status_response_do_not_expose_sample_text(self):
        rejected = self.client.post(
            "/api/v1/runs/simulation",
            json=self.start_body(),
            headers={"origin": "https://evil.example"},
        )
        self.assertEqual(rejected.status_code, 403)
        self.assertEqual(rejected.json()["error"]["code"], "ORIGIN_FORBIDDEN")
        self.assertEqual(rejected.headers["cache-control"], "no-store")

        response = self.client.post("/api/v1/runs/simulation", json=self.start_body())
        self.assertEqual(response.status_code, 201, response.text)
        self.assertNotIn("/health", response.text)
        status = self.client.get(f"/api/v1/runs/simulation/{response.json()['run_id']}")
        self.assertEqual(status.headers["cache-control"], "no-store")
        self.assertNotIn("/health", status.text)

    def test_committed_replay_survives_pack_removal_and_key_reuse_is_rejected(self):
        body = self.start_body()
        started = self.client.post("/api/v1/runs/simulation", json=body)
        self.assertEqual(started.status_code, 201, started.text)
        (self.samples_dir / "sample-pack.json").unlink()
        replay = self.client.post("/api/v1/runs/simulation", json=body)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["run_id"], started.json()["run_id"])
        self.assertEqual(self.wait_for_terminal(started.json()["run_id"])["saved_count"], 2)
        terminal_replay = self.client.post("/api/v1/runs/simulation", json=body)
        self.assertEqual(terminal_replay.status_code, 200)
        self.assertEqual(terminal_replay.json()["state"], "completed")
        changed = self.client.post("/api/v1/runs/simulation", json=self.start_body(operation_key="new_simulation_1"))
        self.assertEqual(changed.status_code, 503)
        self.assertEqual(changed.json()["error"]["code"], "SAMPLE_PACK_UNAVAILABLE")

    def test_committed_admission_is_handed_off_after_start_request_cancellation(self):
        from starlette.requests import Request
        from backend.api.routes_simulation import SimulationStartRequest, start_simulation
        from backend.services import simulation
        from backend.storage import admit_simulation as actual_admit

        committed = Event()
        release = Event()
        def pause_after_commit(*args, **kwargs):
            result = actual_admit(*args, **kwargs)
            committed.set()
            release.wait(timeout=4)
            return result

        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1", "method": "POST", "scheme": "http",
            "path": "/api/v1/runs/simulation", "raw_path": b"/api/v1/runs/simulation",
            "query_string": b"", "headers": [(b"host", b"127.0.0.1:8000")],
            "client": ("127.0.0.1", 12345), "server": ("127.0.0.1", 8000), "app": self.app,
        }
        request = Request(scope)
        body = SimulationStartRequest(**self.start_body(operation_key="disconnect_key_1"))
        with (
            self.controlled_pacing() as (now, deadlines),
            patch.object(simulation, "admit_simulation", side_effect=pause_after_commit),
        ):
            caller = self.client.portal.start_task_soon(start_simulation, body, request)
            try:
                self.assertTrue(committed.wait(timeout=5))
                caller.cancel()
            finally:
                release.set()

            operation = self.client.get("/api/v1/operations/disconnect_key_1")
            self.assertEqual(operation.status_code, 200, operation.text)
            run_id = operation.json()["result"]["run_id"]
            now[0] = deadlines.get(timeout=5)
            self.client.portal.call(self.app.state.simulation_coordinator.notify_control, run_id)
            settled = self.wait_for_terminal(run_id)
        self.assertEqual(settled["state"], "completed")
        self.assertEqual(settled["saved_count"], 2)

    def test_unavailable_model_is_distinct_from_a_stale_runnable_identity(self):
        bundle = self.root / "partial_bundle"
        manifest = build_valid_bundle(bundle)
        samples = self.root / "partial_samples"
        write_valid_sample_pack(samples, manifest)
        settings = load_settings({
            "PRISM_DB_PATH": str(self.root / "partial.sqlite3"),
            "PRISM_BUNDLE_DIR": str(bundle),
            "PRISM_SAMPLES_DIR": str(samples),
        })
        app = create_app(settings)
        with TestClient(app, base_url=f"http://{settings.host}:{settings.port}", raise_server_exceptions=False) as client:
            response = client.post("/api/v1/runs/simulation", json=self.start_body(
                model_id="decision_tree",
                expected_model_version="not-installed",
            ))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "MODEL_UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
