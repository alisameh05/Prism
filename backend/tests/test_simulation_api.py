from __future__ import annotations

import json
import hashlib
from pathlib import Path
import tempfile
from threading import Barrier, Event, Lock
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from fastapi.testclient import TestClient
import numpy as np

from backend.config import load_settings
from backend.main import create_app
from backend.storage import PredictionSaveError, connect_database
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
        settings = load_settings({
            "PRISM_DB_PATH": str(self.root / "prism.sqlite3"),
            "PRISM_BUNDLE_DIR": str(self.bundle_dir),
            "PRISM_SAMPLES_DIR": str(self.samples_dir),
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

    def start_body(self, **overrides):
        return {
            "operation_key": "simulation_123",
            "model_id": "logistic_regression",
            "expected_model_version": "lr-fixture-1",
            "expected_source": "trained",
            **overrides,
        }

    def wait_for_terminal(self, run_id):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            response = self.client.get(f"/api/v1/runs/simulation/{run_id}")
            self.assertEqual(response.status_code, 200, response.text)
            snapshot = response.json()
            if snapshot["state"] in {"completed", "failed", "interrupted"}:
                return snapshot
            time.sleep(0.02)
        self.fail("simulation did not settle before timeout")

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

    def test_current_simulation_is_null_before_start_and_returns_latest_terminal_run(self):
        empty = self.client.get("/api/v1/runs/simulation/current")
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertIsNone(empty.json())
        self.assertEqual(empty.headers["cache-control"], "no-store")

        started = self.client.post("/api/v1/runs/simulation", json=self.start_body())
        self.assertEqual(started.status_code, 201, started.text)
        terminal = self.wait_for_terminal(started.json()["run_id"])
        current = self.client.get("/api/v1/runs/simulation/current")
        self.assertEqual(current.status_code, 200, current.text)
        self.assertEqual(current.json(), terminal)
        self.assertEqual(current.headers["cache-control"], "no-store")

        rejected_host = self.client.get(
            "/api/v1/runs/simulation/current", headers={"host": "example.test:8000"}
        )
        self.assertEqual(rejected_host.status_code, 400)
        self.assertEqual(rejected_host.json()["error"]["code"], "INVALID_HOST")
        self.assertEqual(rejected_host.headers["cache-control"], "no-store")

    def test_current_simulation_uses_stable_id_tie_break_for_latest_terminal_runs(self):
        with connect_database(self.root / "prism.sqlite3") as connection:
            for run_id, created_at in (
                ("run_old", "2026-11-28T23:59:00Z"),
                ("run_z", "2026-11-29T00:00:00Z"),
                ("run_a", "2026-11-29T00:00:00Z"),
            ):
                connection.execute(
                    "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, provider, "
                    "bundle_id, state, created_at, updated_at) VALUES (?, 'simulation', 'pack', "
                    "'logistic_regression', 'lr-fixture-1', 'trained', 'bundle-fixture-1', 'completed', ?, ?)",
                    (run_id, created_at, created_at),
                )
        current = self.client.get("/api/v1/runs/simulation/current")
        self.assertEqual(current.status_code, 200, current.text)
        self.assertEqual(current.json()["run_id"], "run_a")

    def test_current_and_readiness_reconnect_to_active_run_without_dispatching_again(self):
        with connect_database(self.root / "prism.sqlite3") as connection:
            connection.execute(
                "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, provider, "
                "bundle_id, state, created_at, updated_at) VALUES ('prior_terminal', 'simulation', 'pack', "
                "'logistic_regression', 'lr-fixture-1', 'trained', 'bundle-fixture-1', 'completed', ?, ?)",
                ("2026-11-29T00:00:00Z", "2026-11-29T00:00:00Z"),
            )
        entered = Event()
        release = Event()
        calls = 0
        from backend.services import simulation
        from backend.services.inference import run_inference as actual_inference

        def held_inference(model, request_text):
            nonlocal calls
            calls += 1
            entered.set()
            release.wait(timeout=3)
            return actual_inference(model, request_text)

        with patch.object(simulation, "run_inference", side_effect=held_inference):
            started = self.client.post("/api/v1/runs/simulation", json=self.start_body())
            self.assertEqual(started.status_code, 201, started.text)
            self.assertTrue(entered.wait(timeout=2))
            expected_id = started.json()["run_id"]
            current = self.client.get("/api/v1/runs/simulation/current")
            readiness = self.client.get("/api/v1/readiness")
            reconnected = self.client.get("/api/v1/runs/simulation/current")
            self.assertEqual(current.json()["run_id"], expected_id)
            self.assertEqual(readiness.json()["active_simulation"]["run_id"], expected_id)
            self.assertEqual(reconnected.json()["run_id"], expected_id)
            self.assertEqual(calls, 1)
            release.set()
        self.assertEqual(self.wait_for_terminal(expected_id)["state"], "completed")

    def test_readiness_marks_storage_unavailable_when_active_run_lookup_fails(self):
        from backend.services import registry
        from backend.storage import StorageError

        with patch.object(registry, "get_current_simulation_snapshot", side_effect=StorageError("private")):
            response = self.client.get("/api/v1/readiness")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["storage"]["status"], "unavailable")
        self.assertEqual(response.json()["storage"]["reason"]["code"], "STORAGE_UNAVAILABLE")
        self.assertIsNone(response.json()["active_simulation"])
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_current_and_operation_reads_sanitize_storage_failures(self):
        from backend.api import routes_models, routes_simulation
        from backend.storage import StorageError

        with patch.object(routes_simulation, "get_current_simulation_snapshot", side_effect=StorageError("private")):
            current = self.client.get("/api/v1/runs/simulation/current")
        with patch.object(routes_models, "get_simulation_start_operation", side_effect=StorageError("private")):
            operation = self.client.get("/api/v1/operations/simulation_123")
        for response in (current, operation):
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.json()["error"]["code"], "STORAGE_FAILED")
            self.assertNotIn("private", response.text)
            self.assertEqual(response.headers["cache-control"], "no-store")

    def test_lost_admission_confirmation_recovers_original_run_and_dispatches_once(self):
        from backend.services import simulation
        from backend.storage import StorageError, admit_simulation as actual_admit

        dispatches = 0
        from backend.services.inference import run_inference as actual_inference

        def count_dispatch(model, request_text):
            nonlocal dispatches
            dispatches += 1
            return actual_inference(model, request_text)

        def lose_confirmation(*args, **kwargs):
            result = actual_admit(*args, **kwargs)
            raise StorageError("commit acknowledgement lost")

        with patch.object(simulation, "admit_simulation", side_effect=lose_confirmation), patch.object(
            simulation, "run_inference", side_effect=count_dispatch
        ):
            response = self.client.post("/api/v1/runs/simulation", json=self.start_body())
            self.assertEqual(response.status_code, 201, response.text)
            settled = self.wait_for_terminal(response.json()["run_id"])
        self.assertEqual(settled["saved_count"], 2)
        self.assertEqual(dispatches, 2)
        operation = self.client.get("/api/v1/operations/simulation_123")
        self.assertEqual(operation.status_code, 200, operation.text)
        self.assertEqual(operation.json()["kind"], "simulation_start")
        self.assertEqual(operation.json()["result"]["run_id"], settled["run_id"])
        self.assertFalse(operation.json()["retry_eligible"])

    def test_unreadable_lost_admission_confirmation_returns_storage_failed(self):
        from backend.services import simulation
        from backend.storage import StorageError

        with patch.object(simulation, "admit_simulation", side_effect=StorageError("private")), patch.object(
            simulation, "resolve_simulation_start", side_effect=StorageError("private")
        ):
            response = self.client.post("/api/v1/runs/simulation", json=self.start_body())
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "STORAGE_FAILED")
        self.assertNotIn("private", response.text)

    def test_simulation_start_key_conflicts_with_prediction_kind_and_changed_model(self):
        prediction = self.client.post("/api/v1/predictions", json={
            "model_id": "logistic_regression",
            "request_text": "GET /simulation-key HTTP/1.1",
            "operation_key": "simulation_123",
            "expected_model_version": "lr-fixture-1",
            "expected_source": "trained",
        })
        self.assertEqual(prediction.status_code, 200, prediction.text)
        self.assertEqual(prediction.json()["save_receipt"]["operation_key"], "simulation_123")
        cross_kind = self.client.post("/api/v1/runs/simulation", json=self.start_body())
        self.assertEqual(cross_kind.status_code, 409)
        self.assertEqual(cross_kind.json()["error"]["code"], "OPERATION_KEY_CONFLICT")

        fresh = self.client.post("/api/v1/runs/simulation", json=self.start_body(operation_key="model_conflict_1"))
        self.assertEqual(fresh.status_code, 201, fresh.text)
        changed = self.client.post("/api/v1/runs/simulation", json=self.start_body(
            operation_key="model_conflict_1", model_id="decision_tree", expected_model_version="dt-fixture-1",
        ))
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(changed.json()["error"]["code"], "OPERATION_KEY_CONFLICT")
        self.wait_for_terminal(fresh.json()["run_id"])

    def test_confirmed_uncommitted_start_is_retryable_with_identity_revalidation(self):
        from types import SimpleNamespace

        key = "retry_start_1"
        identity = hashlib.sha256(b'["simulation_start",2.0]').hexdigest()
        with connect_database(self.root / "prism.sqlite3") as connection:
            connection.execute(
                "INSERT INTO operation_keys (operation_key, kind, input_identity, expected_model_id, "
                "expected_model_revision, expected_provider, state, created_at, updated_at) "
                "VALUES (?, 'run', ?, 'logistic_regression', 'lr-fixture-1', 'trained', 'uncommitted', ?, ?)",
                (key, identity, "2026-11-29T00:00:00Z", "2026-11-29T00:00:00Z"),
            )
        state = self.client.get(f"/api/v1/operations/{key}")
        self.assertEqual(state.status_code, 200, state.text)
        self.assertEqual(state.json()["kind"], "simulation_start")
        self.assertEqual(state.json()["state"], "failed_uncommitted")
        self.assertTrue(state.json()["retry_eligible"])
        self.assertIsNone(state.json()["result"])

        with patch.object(
            self.app.state.registry,
            "get_model",
            return_value=SimpleNamespace(
                status="ready", model_version="replacement", source="trained", handle=object(), preprocessor=object()
            ),
        ):
            stale = self.client.post("/api/v1/runs/simulation", json=self.start_body(operation_key=key))
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(stale.json()["error"]["code"], "MODEL_REVISION_MISMATCH")

        retried = self.client.post("/api/v1/runs/simulation", json=self.start_body(operation_key=key))
        self.assertEqual(retried.status_code, 201, retried.text)
        self.assertEqual(self.wait_for_terminal(retried.json()["run_id"])["state"], "completed")
        recovered = self.client.get(f"/api/v1/operations/{key}")
        self.assertEqual(recovered.json()["result"]["run_id"], retried.json()["run_id"])
        self.assertFalse(recovered.json()["retry_eligible"])

    def test_active_or_uncertain_start_attempt_blocks_same_key(self):
        identity = hashlib.sha256(b'["simulation_start",2.0]').hexdigest()
        with connect_database(self.root / "prism.sqlite3") as connection:
            for state in ("active", "uncertain"):
                key = f"{state}_start_1"
                connection.execute(
                    "INSERT INTO operation_keys (operation_key, kind, input_identity, expected_model_id, "
                    "expected_model_revision, expected_provider, state, created_at, updated_at) "
                    "VALUES (?, 'run', ?, 'logistic_regression', 'lr-fixture-1', 'trained', ?, ?, ?)",
                    (key, identity, state, "2026-11-29T00:00:00Z", "2026-11-29T00:00:00Z"),
                )
        for state in ("active", "uncertain"):
            with self.subTest(state=state):
                key = f"{state}_start_1"
                lookup = self.client.get(f"/api/v1/operations/{key}")
                self.assertEqual(lookup.json()["kind"], "simulation_start")
                self.assertEqual(lookup.json()["state"], state)
                self.assertFalse(lookup.json()["retry_eligible"])
                self.assertIsNone(lookup.json()["result"])
                blocked = self.client.post("/api/v1/runs/simulation", json=self.start_body(operation_key=key))
                self.assertEqual(blocked.status_code, 409)
                self.assertEqual(blocked.json()["error"]["code"], "OPERATION_IN_PROGRESS")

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
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            response = client.get(f"/api/v1/runs/simulation/{run_id}")
            self.assertEqual(response.status_code, 200, response.text)
            snapshot = response.json()
            if snapshot["state"] in {"completed", "failed", "interrupted"}:
                return snapshot
            time.sleep(0.02)
        self.fail("simulation did not settle before timeout")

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
        for rate in (0.5, 0.75, 10.0):
            body = self.start_body(operation_key=f"rate_test_{str(rate).replace('.', '_')}", requests_per_second=rate)
            response = self.client.post("/api/v1/runs/simulation", json=body)
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(response.json()["effective_requests_per_second"], rate)
            self.assertEqual(self.wait_for_terminal(response.json()["run_id"])["state"], "completed")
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

    def test_inference_failure_is_counted_and_does_not_stop_the_next_sample(self):
        from backend.services import simulation
        from backend.services.inference import PredictionFailedError, run_inference as actual_inference

        calls = 0
        def fail_once(model, request_text):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise PredictionFailedError("private sample text must not escape")
            return actual_inference(model, request_text)

        with patch.object(simulation, "run_inference", side_effect=fail_once):
            response = self.client.post("/api/v1/runs/simulation", json=self.start_body())
            self.assertEqual(response.status_code, 201, response.text)
            settled = self.wait_for_terminal(response.json()["run_id"])
        self.assertEqual(settled["state"], "completed")
        self.assertEqual(settled["saved_count"], 1)
        self.assertEqual(settled["failed_count"], 1)
        self.assertEqual(settled["inference_failed_count"], 1)
        self.assertEqual(settled["storage_failed_count"], 0)

    def test_storage_failure_is_counted_without_fabricating_a_saved_link(self):
        from backend.services import simulation
        from backend.storage import save_simulation_prediction as actual_save

        calls = 0
        def fail_once(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise PredictionSaveError("failed")
            return actual_save(*args, **kwargs)

        with patch.object(simulation, "save_simulation_prediction", side_effect=fail_once):
            response = self.client.post("/api/v1/runs/simulation", json=self.start_body())
            self.assertEqual(response.status_code, 201, response.text)
            settled = self.wait_for_terminal(response.json()["run_id"])
        self.assertEqual(settled["state"], "completed")
        self.assertEqual(settled["saved_count"], 1)
        self.assertEqual(settled["failed_count"], 1)
        self.assertEqual(settled["inference_failed_count"], 0)
        self.assertEqual(settled["storage_failed_count"], 1)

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
        from types import SimpleNamespace

        body = self.start_body()
        started = self.client.post("/api/v1/runs/simulation", json=body)
        self.assertEqual(started.status_code, 201, started.text)
        (self.samples_dir / "sample-pack.json").unlink()
        replacement_model = SimpleNamespace(
            status="ready", model_version="replacement-version", source="trained",
            handle=object(), preprocessor=object(),
        )
        with patch.object(self.app.state.registry, "get_model", return_value=replacement_model), patch.object(
            self.app.state.registry, "validate_sample_pack", side_effect=RuntimeError("pack unavailable")
        ):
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
        with patch.object(simulation, "admit_simulation", side_effect=pause_after_commit):
            caller = self.client.portal.start_task_soon(start_simulation, body, request)
            self.assertTrue(committed.wait(timeout=2))
            caller.cancel()
            release.set()

        operation = self.client.get("/api/v1/operations/disconnect_key_1")
        self.assertEqual(operation.status_code, 200, operation.text)
        run_id = operation.json()["result"]["run_id"]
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
