"""Public FastAPI verification for staged CSV execution."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import numpy as np
from starlette.types import Message, Receive, Scope, Send

from backend.bulk_storage import admit_bulk, save_bulk_item
from backend.config import Settings
from backend.main import create_app
from backend.services.development_mock import MOCK_LABEL_MAP, predict_mock
from backend.services.inference import PredictionFailedError
from backend.storage import ManagedConnection, StorageError
from backend.tests.bulk_contract import assert_b5_example, assert_b5_schema
from backend.tests.test_bundle_and_readiness import build_valid_bundle, default_ann_arrays, write_valid_sample_pack
from core.contracts import ClassDefinition


START = "/api/v1/runs/bulk"
OPERATIONS = "/api/v1/operations"


class BulkRunApiTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.settings = Settings(
            db_path=folder / "prism.sqlite3",
            bundle_dir=folder / "bundle",
            samples_dir=folder / "samples",
            allow_mocks=True,
        )

    def client(self, settings=None):
        return TestClient(create_app(settings or self.settings), base_url="http://127.0.0.1:8000")

    def stage(self, client, content=b"request\nfirst\n"):
        response = client.post("/api/v1/bulk/validate", content=content, headers={"Content-Type": "text/csv"})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def body(self, staging_id, **overrides):
        return {
            "operation_key": "bulk-key-001",
            "staging_id": staging_id,
            "model_id": "ann",
            "expected_model_version": "mock-ann-v1",
            "expected_source": "mock",
            **overrides,
        }

    def read(self, client, run_id, **params):
        response = client.get(f"{START}/{run_id}", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        snapshot = response.json()
        assert_b5_schema(self, "BulkRunSnapshot", snapshot)
        return snapshot

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        assert_b5_schema(self, "BulkApiError", response.json())
        self.assertEqual(response.json()["error"]["code"], code)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn("PRIVATE_VALUE", response.text)

    def settled(self, client, run_id):
        deadline = monotonic() + 5
        while True:
            result = self.read(client, run_id)
            if result["state"] not in {"starting", "running"}:
                return result
            self.assertLess(monotonic(), deadline, "bulk run did not settle")
            sleep(0.01)

    def completed(self, client, run_id):
        result = self.settled(client, run_id)
        self.assertEqual(result["state"], "completed", result)
        return result

    def race_starts(self, client, *bodies):
        # Both requests pass the initial key/stage lookup before either can claim ownership.
        barrier = Barrier(len(bodies))

        def admit_together(*args):
            barrier.wait(timeout=5)
            return admit_bulk(*args)

        with (
            patch("backend.services.bulk.admit_bulk", side_effect=admit_together),
            ThreadPoolExecutor(max_workers=len(bodies)) as pool,
        ):
            calls = [pool.submit(client.post, START, json=body) for body in bodies]
            return sorted((call.result() for call in calls), key=lambda response: response.status_code)

    def assert_recovered(self, client, body, snapshot):
        response = client.get(f"{OPERATIONS}/{body['operation_key']}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        operation = response.json()
        assert_b5_schema(self, "OperationRecovery", operation)
        self.assertEqual(operation, {
            "operation_key": body["operation_key"],
            "kind": "bulk_start",
            "state": "committed",
            "retry_eligible": False,
            "result": snapshot,
        })
        return operation

    def test_lost_start_reply_recovers_and_polls_the_same_first_page(self):
        app = create_app(self.settings)
        started = Event()
        release = Event()

        async def drop_created_start_reply(scope: Scope, receive: Receive, send: Send) -> None:
            dropped = False

            async def send_unless_dropped(message: Message) -> None:
                nonlocal dropped
                if scope.get("path") == START and message["type"] == "http.response.start":
                    dropped = message["status"] == 201
                if not dropped:
                    await send(message)

            await app(scope, receive, send_unless_dropped)
            if dropped:
                raise ConnectionError("Start reply lost")

        def pause_inference(request_text: str):
            started.set()
            if not release.wait(5):
                raise TimeoutError("Inference was not released")
            return predict_mock(request_text)

        with (
            TestClient(drop_created_start_reply, base_url="http://127.0.0.1:8000") as client,
            patch("backend.services.inference.predict_mock", side_effect=pause_inference) as infer,
        ):
            body = self.body(self.stage(client, b"request\nfirst\n" + b" \n" * 50)["staging_id"])
            unclaimed_stage = self.stage(client)["staging_id"]
            operation_url = f"{OPERATIONS}/{body['operation_key']}"
            self.assert_error(client.get(operation_url), 404, "RECORD_NOT_FOUND")
            try:
                with self.assertRaisesRegex(ConnectionError, "Start reply lost"):
                    client.post(START, json=body)
                self.assertTrue(started.wait(5))
                recovery = client.get(operation_url)
                self.assertEqual(recovery.status_code, 200, recovery.text)
                run_id = recovery.json()["result"]["run_id"]
                active = self.read(client, run_id)
                self.assertEqual(active["state"], "running")
                self.assertEqual(active["items"]["page"], 1)
                self.assertEqual(active["items"]["page_size"], 50)
                self.assertEqual(active["items"]["total_pages"], 2)
                self.assertEqual([row["record_number"] for row in active["items"]["rows"]], list(range(2, 52)))
                self.assert_recovered(client, body, active)
                replay = client.post(START, json=body)
                self.assertEqual(replay.status_code, 200, replay.text)
                self.assertEqual(replay.json(), active)

                with patch("backend.storage.datetime", wraps=datetime) as staging_clock:
                    staging_clock.now.return_value = datetime.now(timezone.utc) + timedelta(minutes=31)
                    self.stage(client)
                self.assert_error(client.post(START, json=self.body(unclaimed_stage, operation_key="expired-key")),
                                  404, "RECORD_NOT_FOUND")
                with closing(sqlite3.connect(self.settings.db_path)) as db:
                    self.assertEqual(db.execute("SELECT staging_id FROM bulk_staging WHERE staging_id IN (?, ?)",
                                                (body["staging_id"], unclaimed_stage)).fetchall(), [(body["staging_id"],)])
            finally:
                release.set()
            completed = self.completed(client, run_id)
            self.assert_recovered(client, body, completed)
            infer.assert_called_once_with("first")

    def test_bulk_item_page_accepts_offsets_and_rejects_invalid_parameters(self):
        with self.client() as client:
            staged = self.stage(client, b"request\nfirst\n \nsecond\n")
            start = client.post(START, json=self.body(staged["staging_id"]))
            self.assertEqual(start.status_code, 201, start.text)
            run_id = start.json()["run_id"]
            result = self.completed(client, run_id)
            page = self.read(client, run_id, page=2, page_size=1)
            self.assertEqual(page["items"], {
                "rows": result["items"]["rows"][1:2], "matching_count": 3,
                "page": 2, "page_size": 1, "total_pages": 3,
            })
            self.assertEqual(page["items"]["rows"][0]["validation_state"], "rejected")
            self.assertEqual(self.read(client, run_id, page_size=100)["items"]["page_size"], 100)
            for page_number in (4, 100000000000000000000):
                extra = self.read(client, run_id, page=page_number, page_size=1)
                self.assertEqual(extra["items"], {
                    "rows": [], "matching_count": 3, "page": page_number, "page_size": 1, "total_pages": 3,
                })
            for params in ({"page": 0}, {"page": -1}, {"page": "1.0"}, {"page": "PRIVATE_VALUE"},
                           {"page_size": ""}, {"page_size": 0}, {"page_size": 101}):
                with self.subTest(params=params):
                    self.assert_error(client.get(f"{START}/{run_id}", params=params), 422, "INVALID_INPUT")
            for repeated in ([("page", 0), ("page", 2)], [("page_size", 1), ("page_size", 100)]):
                self.assert_error(client.get(f"{START}/{run_id}", params=repeated), 422, "INVALID_INPUT")

    def test_mixed_outcomes_stay_in_order_and_counts_include_confirmed_unsaved_predictions(self):
        last_started = Event()
        release = Event()
        labels = replace(MOCK_LABEL_MAP, classes=(
            *MOCK_LABEL_MAP.classes, ClassDefinition(2, "other", "Other", ("Other",)),
        ))

        def fixture_prediction(request_text):
            if request_text == "failed-input":
                raise RuntimeError("PRIVATE_VALUE")
            if request_text == "last-input":
                last_started.set()
                if not release.wait(5):
                    raise TimeoutError("test did not release inference")
                return 2, 0.9
            return 0, 0.8

        csv = (b"request,label\nnormal-input,normal\n ,rejected-label\nfailed-input,normal\n"
               b"rolled-back-input,malicious\nlast-input,unknown\n")
        with (
            patch("backend.services.registry.MOCK_LABEL_MAP", labels),
            self.client() as client,
            patch("backend.services.inference.predict_mock", side_effect=fixture_prediction),
        ):
            with closing(sqlite3.connect(self.settings.db_path)) as db, db:
                db.execute("CREATE TRIGGER refuse_item_save BEFORE UPDATE OF request_id ON run_items "
                           "WHEN NEW.record_number = 5 BEGIN SELECT RAISE(ABORT, 'PRIVATE_VALUE'); END")
            staged = self.stage(client, csv)
            body = self.body(staged["staging_id"])
            start = client.post(START, json=body)
            self.assertEqual(start.status_code, 201, start.text)
            initial = start.json()
            run_id = initial["run_id"]
            try:
                self.assertTrue(last_started.wait(3), "processing stopped before the last usable row")
                active = self.read(client, run_id, page=2, page_size=3)
                assert_b5_example(self, "running-page", "BulkRunSnapshot", active)
                self.assertEqual(active["state"], "running")
                self.assertEqual(active["counts"], {
                    "data_records": 5, "rejected_at_validation": 1, "submitted_for_inference": 4,
                    "predicted": 2, "failed_at_inference": 1, "saved": 1, "failed_at_save": 1,
                })
                self.assertEqual(active["observed"], {
                    "verdict_counts": {"normal": 2, "malicious": 0},
                    "category_counts": {"normal": 2},
                    "verdict_denominator": 2, "complete": False,
                })
                self.assertEqual(active["evaluation"]["coverage_denominator"], 2)
                self.assertFalse(active["evaluation"]["complete"])
                self.assertEqual([row["record_number"] for row in active["items"]["rows"]], [5, 6])
                pending = active["items"]["rows"][1]
                self.assertEqual((pending["inference_state"], pending["save_state"]), ("pending", "pending"))
                self.assertEqual(tuple(pending[field] for field in ("prediction", "request_id", "alert_id")),
                                 (None, None, None))
            finally:
                release.set()

            result = self.completed(client, run_id)
            assert_b5_example(self, "mixed-completed", "BulkRunSnapshot", result)
            page_one = self.read(client, run_id, page=1, page_size=3)
            page_two = self.read(client, run_id, page=2, page_size=3)
            for snapshot in (page_one, page_two, self.read(client, run_id, page=3, page_size=3)):
                self.assertEqual(snapshot["counts"], result["counts"])
                self.assertEqual(snapshot["observed"], result["observed"])
                self.assertEqual(snapshot["evaluation"], result["evaluation"])
                self.assertEqual(snapshot["items"]["matching_count"], 5)
            self.assertEqual(result["counts"], {
                "data_records": 5, "rejected_at_validation": 1, "submitted_for_inference": 4,
                "predicted": 3, "failed_at_inference": 1, "saved": 2, "failed_at_save": 1,
            })
            self.assertEqual(result["observed"], {
                "verdict_counts": {"normal": 2, "malicious": 1},
                "category_counts": {"normal": 2, "other": 1},
                "verdict_denominator": 3, "complete": True,
            })
            evaluation = result["evaluation"]
            self.assertAlmostEqual(evaluation["macro_f1"], 1 / 3)
            self.assertEqual({key: value for key, value in evaluation.items() if key != "macro_f1"}, {
                "eligible_for_evaluation": 2, "coverage_denominator": 3, "accuracy": 0.5,
                "included_class_ids": ["normal", "malicious"],
                "reference_support": [{"class_id": "normal", "support": 1}, {"class_id": "malicious", "support": 1}],
                "complete": True, "unavailable_reason": None,
            })
            self.assertEqual(active["evaluation"], {**evaluation, "coverage_denominator": 2, "complete": False})
            self.assertFalse(result["progress_incomplete"])
            self.assert_recovered(client, body, result)

        rows = page_one["items"]["rows"] + page_two["items"]["rows"]
        self.assertEqual([(row["record_number"], row["run_item_id"]) for row in rows],
                         [(row["record_number"], row["run_item_id"]) for row in initial["items"]["rows"]])
        self.assertEqual([row["run_item_id"] for row in page_two["items"]["rows"]],
                         [row["run_item_id"] for row in active["items"]["rows"]])
        normal, rejected, failed, unsaved, malicious = rows
        self.assertEqual((rejected["validation_reason"], rejected["inference_state"], rejected["save_state"]),
                         ("blank_request", "skipped", "not_applicable"))
        self.assertEqual((rejected["reference_label"], rejected["reference_class_id"], rejected["evaluation_eligible"]),
                         ("rejected-label", None, False))
        self.assertEqual((failed["inference_state"], failed["inference_reason"], failed["save_state"]),
                         ("failed", "prediction_failed", "not_applicable"))
        for row in (rejected, failed):
            self.assertEqual(tuple(row[field] for field in ("prediction", "request_id", "alert_id", "save_reason")),
                             (None, None, None, None))
        self.assertEqual((unsaved["inference_state"], unsaved["inference_reason"], unsaved["save_state"],
                          unsaved["save_reason"], unsaved["request_id"], unsaved["alert_id"]),
                         ("succeeded", None, "failed", "storage_failed", None, None))
        self.assertEqual(unsaved["prediction"], active["items"]["rows"][0]["prediction"])
        self.assertEqual({k: v for k, v in unsaved["prediction"].items() if k not in {"analyzed_at", "inference_time_ms"}}, {
            "model_id": "ann", "model_version": "mock-ann-v1", "source": "mock", "classification": "normal",
            "class_id": "normal", "class_label": "Normal", "confidence": 0.8,
        })
        self.assertRegex(unsaved["prediction"]["analyzed_at"], r"Z$")
        self.assertGreaterEqual(unsaved["prediction"]["inference_time_ms"], 0)
        self.assertEqual((failed["reference_label"], failed["reference_class_id"], failed["evaluation_eligible"]),
                         ("normal", "normal", True))
        self.assertEqual((unsaved["reference_label"], unsaved["reference_class_id"], unsaved["evaluation_eligible"]),
                         ("malicious", "malicious", True))
        self.assertEqual((malicious["reference_label"], malicious["reference_class_id"],
                          malicious["evaluation_eligible"], malicious["evaluation_exclusion_reason"]),
                         ("unknown", None, False, "unrecognized_reference_label"))
        for private in ("normal-input", "failed-input", "rolled-back-input", "last-input", "PRIVATE_VALUE"):
            self.assertNotIn(private, json.dumps(result))
        self.assertTrue(normal["request_id"] and malicious["request_id"] and malicious["alert_id"])
        self.assertIsNone(normal["alert_id"])
        with closing(sqlite3.connect(self.settings.db_path)) as db:
            self.assertEqual(db.execute("SELECT request_id, request_text FROM requests ORDER BY commit_cursor").fetchall(),
                             [(normal["request_id"], "normal-input"), (malicious["request_id"], "last-input")])
            self.assertEqual(db.execute("SELECT alert_id, request_id, run_id FROM alerts").fetchall(),
                             [(malicious["alert_id"], malicious["request_id"], run_id)])

    def test_fully_labeled_runs_score_exact_classes_in_the_admitted_order(self):
        classes = [
            {"index": index, "class_id": class_id, "display_label": class_id, "source_labels": [class_id]}
            for index, class_id in enumerate(("normal", "zeta", "alpha", "unused"))
        ]
        build_valid_bundle(self.settings.bundle_dir, classes=classes, bias=np.array([0.0, 0.0, 1.0, 0.0]))
        with self.client() as client:
            results = []
            for reference in ("zeta", "alpha"):
                stage = self.stage(client, f"request,label\nfirst,{reference}\nsecond,normal\n".encode())
                body = self.body(
                    stage["staging_id"], operation_key=f"bulk-key-{reference}", model_id="logistic_regression",
                    expected_model_version="lr-fixture-1", expected_source="trained",
                )
                response = client.post(START, json=body)
                self.assertEqual(response.status_code, 201, response.text)
                results.append(self.completed(client, response.json()["run_id"]))

        for result in results:
            self.assertEqual(result["evaluation"]["eligible_for_evaluation"], 2)
            self.assertEqual(result["evaluation"]["coverage_denominator"], 2)
        before, after = results
        prediction_before, prediction_after = (result["items"]["rows"][0]["prediction"] for result in results)
        self.assertEqual(prediction_before["class_id"], "alpha")
        for field in ("class_id", "classification", "confidence"):
            self.assertEqual(prediction_before[field], prediction_after[field])
        self.assertEqual(before["evaluation"]["accuracy"], 0.0)
        self.assertEqual(before["evaluation"]["macro_f1"], 0.0)
        self.assertEqual(before["evaluation"]["included_class_ids"], ["normal", "zeta", "alpha"])
        self.assertEqual(before["evaluation"]["reference_support"], [
            {"class_id": "normal", "support": 1}, {"class_id": "zeta", "support": 1},
            {"class_id": "alpha", "support": 0},
        ])
        self.assertEqual(after["evaluation"]["accuracy"], 0.5)
        self.assertAlmostEqual(after["evaluation"]["macro_f1"], 1 / 3)
        self.assertEqual(after["evaluation"]["included_class_ids"], ["normal", "alpha"])

        settings_without_bundle = replace(self.settings, bundle_dir=self.settings.bundle_dir / "missing", allow_mocks=False)
        with self.client(settings_without_bundle) as client:
            for result in results:
                self.assertEqual(self.read(client, result["run_id"])["evaluation"], result["evaluation"])

        with closing(sqlite3.connect(self.settings.db_path)) as db, db:
            db.execute("DROP TABLE bulk_run_class_orders")
            db.execute("PRAGMA user_version = 6")
        with self.client(settings_without_bundle) as client:
            legacy_multiclass = self.read(client, before["run_id"])["evaluation"]
            self.assertEqual(legacy_multiclass, {
                **before["evaluation"], "included_class_ids": [], "reference_support": [],
                "unavailable_reason": "class_order_unavailable",
            })
            self.assertEqual(self.read(client, after["run_id"])["evaluation"], after["evaluation"])

    def test_unlabeled_run_keeps_observed_predictions_and_reports_zero_coverage(self):
        with self.client() as client:
            body = self.body(self.stage(client, b"request\nfirst\nsecond\n")["staging_id"])
            assert_b5_example(self, "start-request", "BulkStartRequest", body)
            response = client.post(START, json=body)
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(response.headers["cache-control"], "no-store")
            initial = response.json()
            assert_b5_example(self, "start-created", "BulkRunSnapshot", initial)
            unavailable = {
                "eligible_for_evaluation": 0, "coverage_denominator": 0, "accuracy": None, "macro_f1": None,
                "included_class_ids": [], "reference_support": [], "complete": False,
                "unavailable_reason": "no_eligible_predictions",
            }
            self.assertEqual(initial["evaluation"], unavailable)
            result = self.completed(client, initial["run_id"])
            self.assertEqual(result["observed"]["verdict_denominator"], 2)
            self.assertEqual(result["evaluation"], {**unavailable, "coverage_denominator": 2, "complete": True})
            replay = client.post(START, json=body)
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.headers["cache-control"], "no-store")
            self.assertEqual(replay.json(), result)
            assert_b5_example(self, "committed-replay", "BulkRunSnapshot", replay.json())

    def test_bulk_inference_leaves_status_and_simulation_control_responsive(self):
        manifest = build_valid_bundle(self.settings.bundle_dir)
        write_valid_sample_pack(self.settings.samples_dir, manifest)
        entered, release = Event(), Event()

        def hold_first_bulk_row(request_text):
            if request_text == "first":
                entered.set()
                if not release.wait(5):
                    raise TimeoutError("Bulk inference was not released")
            return predict_mock(request_text)

        with (
            self.client() as client,
            patch("backend.services.inference.predict_mock", side_effect=hold_first_bulk_row) as infer,
            ThreadPoolExecutor(max_workers=4) as requests,
        ):
            simulation = client.post("/api/v1/runs/simulation", json={
                "operation_key": "simulation-control-key", "model_id": "logistic_regression",
                "expected_model_version": "lr-fixture-1", "expected_source": "trained",
                "requests_per_second": 0.5,
            })
            self.assertEqual(simulation.status_code, 201, simulation.text)
            simulation_id = simulation.json()["run_id"]
            first = self.body(self.stage(client)["staging_id"])
            queued = self.body(self.stage(client, b"request\nsecond\n")["staging_id"], operation_key="queued-key")
            try:
                first_start = client.post(START, json=first)
                self.assertEqual(first_start.status_code, 201, first_start.text)
                first_id = first_start.json()["run_id"]
                self.assertTrue(entered.wait(5), "Bulk inference did not start")
                calls = (
                    requests.submit(self.read, client, first_id),
                    requests.submit(client.get, "/api/v1/readiness"),
                    requests.submit(client.patch, f"/api/v1/runs/simulation/{simulation_id}", json={"action": "pause"}),
                    requests.submit(client.post, START, json=queued),
                )
                status, readiness, pause, queued_start = (call.result(timeout=3) for call in calls)
                self.assertEqual(status["state"], "running")
                self.assertEqual(status["counts"]["predicted"], 0)
                self.assertEqual(queued_start.status_code, 201, queued_start.text)
                queued_id = queued_start.json()["run_id"]
                self.assertEqual(self.read(client, queued_id)["state"], "starting")
                for response in (readiness, pause):
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.headers["cache-control"], "no-store")
                self.assertIn(pause.json()["state"], {"pausing", "paused"})
                infer.assert_called_once_with("first")
            finally:
                release.set()
            self.assertEqual(self.completed(client, first_id)["counts"]["saved"], 1)
            self.assertEqual(self.completed(client, queued_id)["counts"]["saved"], 1)

    def test_staged_rows_settle_in_order_with_exact_saved_evidence(self):
        started = Event()
        release = Event()

        def held_prediction(request_text):
            started.set()
            if not release.wait(5):
                raise TimeoutError("test did not release inference")
            return predict_mock(request_text)

        with self.client() as client, patch("backend.services.inference.predict_mock", side_effect=held_prediction):
            staged = self.stage(client, b"request,label\nsecond,normal\n ,normal\nfirst,normal\nsecond,malicious\n")
            body = self.body(staged["staging_id"])
            response = client.post(START, json=body)
            self.assertEqual(response.status_code, 201, response.text)
            initial = response.json()
            self.assertEqual(initial["state"], "starting")
            self.assertEqual(initial["counts"]["saved"], 0)
            run_id = initial["run_id"]
            try:
                self.assertTrue(started.wait(2))
                active = self.read(client, run_id)
                self.assertEqual(active["state"], "running")
                self.assertEqual(active["counts"]["submitted_for_inference"], 1)
                self.assertEqual(active["counts"]["saved"], 0)
                replay = client.post(START, json=body)
                self.assertEqual(replay.status_code, 200, replay.text)
                self.assertEqual(replay.json()["run_id"], run_id)
                conflict = client.post(START, json={**body, "operation_key": "bulk-key-002"})
                self.assertEqual(conflict.status_code, 409, conflict.text)
                self.assertEqual(conflict.json()["error"]["code"], "STAGING_ALREADY_USED")
            finally:
                release.set()
            result = self.completed(client, run_id)

        self.assertEqual(result["counts"], {
            "data_records": 4, "rejected_at_validation": 1, "submitted_for_inference": 3,
            "predicted": 3, "failed_at_inference": 0, "saved": 3, "failed_at_save": 0,
        })
        for field in ("run_id", "mode", "model_id", "model_version", "source", "bundle_id", "input_source", "validation"):
            self.assertEqual(result[field], initial[field])
        self.assertEqual(result["input_source"], {"staging_id": staged["staging_id"], "file_name": "upload.csv"})
        self.assertEqual(result["validation"], {key: value for key, value in staged.items() if key != "staging_id"})
        self.assertRegex(result["finished_at"], r"Z$")
        items = result["items"]["rows"]
        self.assertEqual([row["record_number"] for row in items], [2, 3, 4, 5])
        self.assertEqual([row["run_item_id"] for row in items], [row["run_item_id"] for row in initial["items"]["rows"]])
        normal, rejected, malicious, same_normal = items
        self.assertEqual(rejected["validation_reason"], "blank_request")
        self.assertIsNone(rejected["prediction"])
        self.assertEqual([normal["prediction"]["classification"], malicious["prediction"]["classification"]], ["normal", "malicious"])
        self.assertEqual(normal["prediction"]["confidence"], same_normal["prediction"]["confidence"])
        self.assertEqual(normal["prediction"]["class_id"], same_normal["prediction"]["class_id"])
        self.assertEqual([normal["reference_class_id"], same_normal["reference_class_id"]], ["normal", "malicious"])
        self.assertIsNone(normal["alert_id"])
        self.assertIsNone(same_normal["alert_id"])
        self.assertIsNotNone(malicious["alert_id"])
        self.assertTrue(all("request_text" not in item for item in items))
        with closing(sqlite3.connect(self.settings.db_path)) as db:
            self.assertEqual(db.execute("SELECT request_id, request_text, reference_label, mode, run_id "
                                        "FROM requests ORDER BY commit_cursor").fetchall(), [
                (normal["request_id"], "second", "normal", "bulk", run_id),
                (malicious["request_id"], "first", "normal", "bulk", run_id),
                (same_normal["request_id"], "second", "malicious", "bulk", run_id),
            ])
            self.assertEqual(db.execute("SELECT alert_id, request_id, mode, run_id, category FROM alerts").fetchall(), [
                (malicious["alert_id"], malicious["request_id"], "bulk", run_id, malicious["prediction"]["class_id"]),
            ])

    def test_concurrent_identical_starts_dispatch_one_batch_and_replay_after_cleanup(self):
        with self.client() as client, patch("backend.services.inference.predict_mock", wraps=predict_mock) as infer:
            body = self.body(self.stage(client)["staging_id"])
            first, second = self.race_starts(client, body, body)
            self.assertEqual((first.status_code, second.status_code), (200, 201), [first.text, second.text])
            run_id = second.json()["run_id"]
            self.assertEqual(first.json()["run_id"], run_id)
            completed = self.completed(client, run_id)
            infer.assert_called_once_with("first")

        with closing(sqlite3.connect(self.settings.db_path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM bulk_staging").fetchone(), (0,))
            self.assertEqual(db.execute("SELECT count(*) FROM runs").fetchone(), (1,))
            self.assertEqual(db.execute("SELECT count(*) FROM requests").fetchone(), (1,))
            self.assertEqual(db.execute("SELECT count(*) FROM alerts").fetchone(), (1,))
        build_valid_bundle(self.settings.bundle_dir, ann=default_ann_arrays())
        unavailable_settings = replace(self.settings, bundle_dir=self.settings.bundle_dir / "missing", allow_mocks=False)
        with patch("backend.services.bulk.run_inference") as infer:
            for settings, expected_identity in (
                (self.settings, ("trained", "ann-fixture-1")), (unavailable_settings, (None, None)),
            ):
                with self.subTest(expected_identity=expected_identity), self.client(settings) as client:
                    models = client.get("/api/v1/models").json()["models"]
                    ann = next(model for model in models if model["model_id"] == "ann")
                    self.assertEqual((ann["source"], ann["model_version"]), expected_identity)
                    self.assert_recovered(client, body, completed)
                    replay = client.post(START, json=body)
                    self.assertEqual(replay.status_code, 200, replay.text)
                    self.assertEqual(replay.json(), completed)
                    for mismatch in ({"model_id": "PRIVATE_VALUE"}, {"staging_id": "missing"},
                                     {"expected_model_version": "PRIVATE_VALUE"}, {"expected_source": "trained"}):
                        self.assert_error(client.post(START, json={**body, **mismatch}), 409, "OPERATION_KEY_CONFLICT")
                    self.assert_error(client.post(START, json={**body, "operation_key": "fresh-key"}),
                                      409, "STAGING_ALREADY_USED")
                    self.assert_recovered(client, body, completed)
            infer.assert_not_called()

    def test_concurrent_distinct_starts_only_claim_the_stage_once(self):
        with self.client() as client, patch("backend.services.inference.predict_mock", wraps=predict_mock) as infer:
            stage = self.stage(client)["staging_id"]
            admitted, conflict = self.race_starts(
                client, self.body(stage), self.body(stage, operation_key="bulk-key-002"),
            )
            self.assertEqual(admitted.status_code, 201, admitted.text)
            self.assert_error(conflict, 409, "STAGING_ALREADY_USED")
            completed = self.completed(client, admitted.json()["run_id"])
            self.assertEqual(completed["counts"]["saved"], 1)
            infer.assert_called_once_with("first")

    def test_failed_run_keeps_its_start_committed_after_cleanup(self):
        with self.client() as client, patch(
            "backend.services.bulk.run_inference", side_effect=PredictionFailedError("PRIVATE_VALUE"),
        ) as infer:
            body = self.body(self.stage(client, b"request,label\nfirst,normal\nsecond,malicious\n")["staging_id"])
            response = client.post(START, json=body)
            self.assertEqual(response.status_code, 201, response.text)
            failed = self.settled(client, response.json()["run_id"])
            self.assertEqual(failed["state"], "failed")
            self.assertEqual(failed["failure_reason"], {"code": "PREDICTION_FAILED"})
            self.assertFalse(failed["progress_incomplete"])
            self.assertEqual(failed["counts"], {
                "data_records": 2, "rejected_at_validation": 0, "submitted_for_inference": 2,
                "predicted": 0, "failed_at_inference": 2, "saved": 0, "failed_at_save": 0,
            })
            self.assertEqual(failed["observed"], {
                "verdict_counts": {"normal": 0, "malicious": 0}, "category_counts": {},
                "verdict_denominator": 0, "complete": True,
            })
            self.assertEqual(failed["evaluation"], {
                "eligible_for_evaluation": 0, "coverage_denominator": 0, "accuracy": None, "macro_f1": None,
                "included_class_ids": [], "reference_support": [], "complete": True,
                "unavailable_reason": "no_eligible_predictions",
            })
            self.assertEqual([(row["record_number"], row["inference_reason"]) for row in failed["items"]["rows"]],
                             [(2, "prediction_failed"), (3, "prediction_failed")])
            self.assert_recovered(client, body, failed)
            replay = client.post(START, json=body)
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.json(), failed)
            self.assertEqual(infer.call_count, 2)
        with closing(sqlite3.connect(self.settings.db_path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM bulk_staging").fetchone(), (0,))

    def test_bulk_run_completes_when_every_prediction_save_rolls_back(self):
        with self.client() as client:
            with closing(sqlite3.connect(self.settings.db_path)) as db, db:
                db.execute("CREATE TRIGGER refuse_bulk_save BEFORE INSERT ON requests WHEN NEW.mode = 'bulk' "
                           "BEGIN SELECT RAISE(ABORT, 'PRIVATE_VALUE'); END")
            body = self.body(self.stage(client, b"request\nfirst\nsecond\n")["staging_id"])
            response = client.post(START, json=body)
            self.assertEqual(response.status_code, 201, response.text)
            run_id = response.json()["run_id"]
            result = self.completed(client, run_id)
            self.assertEqual(result["counts"], {
                "data_records": 2, "rejected_at_validation": 0, "submitted_for_inference": 2,
                "predicted": 2, "failed_at_inference": 0, "saved": 0, "failed_at_save": 2,
            })
            self.assertEqual(result["observed"], {
                "verdict_counts": {"normal": 1, "malicious": 1},
                "category_counts": {"normal": 1, "malicious": 1},
                "verdict_denominator": 2, "complete": True,
            })
            self.assertIsNone(result["failure_reason"])
            for item in result["items"]["rows"]:
                self.assertEqual((item["save_state"], item["request_id"], item["alert_id"]), ("failed", None, None))
        with self.client(replace(self.settings, allow_mocks=False)) as client:
            self.assertEqual(self.read(client, run_id), result)
            self.assert_recovered(client, body, result)

    @contextmanager
    def lose_first_bulk_save_confirmation(self):
        confirmation_lost = Event()
        original_exit = ManagedConnection.__exit__

        def lose_confirmation(connection, exc_type, exc_value, traceback):
            lose = (
                exc_type is None and connection.in_transaction and not confirmation_lost.is_set()
                and connection.total_changes > 0
                and connection.execute("SELECT 1 FROM runs WHERE mode = 'bulk' AND saved_count = 1").fetchone() is not None
            )
            result = original_exit(connection, exc_type, exc_value, traceback)
            if lose:
                confirmation_lost.set()
                raise sqlite3.OperationalError("PRIVATE_VALUE")
            return result

        with patch.object(ManagedConnection, "__exit__", new=lose_confirmation):
            yield confirmation_lost

    @contextmanager
    def deny_bulk_item_outcome_read(self, record_number):
        verification_denied = Event()
        original_execute = ManagedConnection.execute

        def deny_item_lookup(connection, sql, parameters=()):
            if sql.startswith("SELECT inference_state, save_state") and parameters[1] == record_number:
                verification_denied.set()
                raise sqlite3.OperationalError("PRIVATE_VALUE")
            return original_execute(connection, sql, parameters)

        with patch.object(ManagedConnection, "execute", new=deny_item_lookup):
            yield verification_denied

    def test_reuses_committed_request_and_exact_alert_after_lost_save_confirmation(self):
        with (
            self.client() as client,
            self.lose_first_bulk_save_confirmation() as confirmation_lost,
            patch("backend.services.inference.predict_mock", wraps=predict_mock) as infer,
        ):
            body = self.body(self.stage(client, b"request\nfirst\nsecond\n")["staging_id"])
            response = client.post(START, json=body)
            self.assertEqual(response.status_code, 201, response.text)
            result = self.completed(client, response.json()["run_id"])
            self.assertTrue(confirmation_lost.is_set())
            self.assertEqual([call.args for call in infer.call_args_list], [("first",), ("second",)])
            self.assertEqual(result["counts"]["saved"], 2)
            self.assertEqual(result["counts"]["failed_at_save"], 0)
            self.assertEqual(result["observed"]["verdict_counts"], {"normal": 1, "malicious": 1})
            first, second = result["items"]["rows"]
            self.assertIsNotNone(first["alert_id"])
            self.assertIsNone(second["alert_id"])
            self.assert_recovered(client, body, result)
        with closing(sqlite3.connect(self.settings.db_path)) as db:
            self.assertCountEqual(db.execute("SELECT request_id FROM requests").fetchall(),
                                  [(first["request_id"],), (second["request_id"],)])
            self.assertEqual(db.execute("SELECT alert_id, request_id FROM alerts").fetchall(),
                             [(first["alert_id"], first["request_id"])])

    def test_unverified_last_save_records_incomplete_progress(self):
        with (
            self.client() as client,
            self.lose_first_bulk_save_confirmation() as confirmation_lost,
            self.deny_bulk_item_outcome_read(2) as verification_denied,
            patch("backend.services.inference.predict_mock", wraps=predict_mock) as infer,
        ):
            body = self.body(self.stage(client)["staging_id"])
            response = client.post(START, json=body)
            self.assertEqual(response.status_code, 201, response.text)
            result = self.settled(client, response.json()["run_id"])
            self.assertTrue(confirmation_lost.is_set())
            self.assertTrue(verification_denied.is_set())
            self.assertEqual(result["state"], "failed")
            self.assertEqual(result["failure_reason"], {"code": "STORAGE_FAILED"})
            self.assertTrue(result["progress_incomplete"])
            # The later snapshot independently sees committed evidence.
            self.assertEqual(result["counts"]["saved"], 1)
            self.assertIsNotNone(result["items"]["rows"][0]["request_id"])
            self.assert_recovered(client, body, result)
            infer.assert_called_once_with("first")

    def test_failed_completion_keeps_confirmed_item_progress_complete(self):
        with self.client() as client:
            with closing(sqlite3.connect(self.settings.db_path)) as db, db:
                db.execute("CREATE TRIGGER refuse_completed_run BEFORE UPDATE OF state ON runs "
                           "WHEN NEW.state = 'completed' BEGIN SELECT RAISE(ABORT, 'PRIVATE_VALUE'); END")
            body = self.body(self.stage(client)["staging_id"])
            response = client.post(START, json=body)
            self.assertEqual(response.status_code, 201, response.text)
            result = self.settled(client, response.json()["run_id"])
            self.assertEqual(result["state"], "failed")
            self.assertEqual(result["failure_reason"], {"code": "STORAGE_FAILED"})
            self.assertFalse(result["progress_incomplete"])
            self.assertTrue(result["observed"]["complete"])
            self.assertEqual(result["counts"]["saved"], 1)
            self.assert_recovered(client, body, result)

    def test_unverified_rollback_stops_dispatch_without_publishing_attempted_ids(self):
        second_started = Event()
        release = Event()

        def hold_second(request_text):
            if request_text == "first again":
                second_started.set()
                if not release.wait(5):
                    raise TimeoutError("Second inference was not released")
            return 1, 0.91

        with (
            self.client() as client,
            self.deny_bulk_item_outcome_read(3) as verification_denied,
            patch("backend.services.inference.predict_mock", side_effect=hold_second) as infer,
        ):
            with closing(sqlite3.connect(self.settings.db_path)) as db, db:
                # Fail after the request and its alert have been inserted in the same transaction.
                db.execute("CREATE TRIGGER refuse_second_save BEFORE UPDATE OF save_state ON run_items "
                           "WHEN NEW.record_number = 3 BEGIN SELECT RAISE(ABORT, 'PRIVATE_VALUE'); END")
            stage = self.stage(client, b"request,label\nfirst,malicious\nfirst again,malicious\nlast,normal\n")
            body = self.body(stage["staging_id"])
            response = client.post(START, json=body)
            self.assertEqual(response.status_code, 201, response.text)
            run_id = response.json()["run_id"]
            try:
                self.assertTrue(second_started.wait(5))
                active = self.read(client, run_id)
                self.assertEqual(active["counts"]["submitted_for_inference"], 2)
                self.assertEqual(active["counts"]["saved"], 1)
            finally:
                release.set()
            result = self.settled(client, run_id)
            self.assertTrue(verification_denied.is_set())
            self.assertEqual(result["state"], "failed")
            self.assertEqual(result["failure_reason"], {"code": "STORAGE_FAILED"})
            self.assertTrue(result["progress_incomplete"])
            self.assertEqual(result["counts"], active["counts"])
            self.assertEqual(result["observed"], {
                "verdict_counts": {"normal": 0, "malicious": 1}, "category_counts": {"malicious": 1},
                "verdict_denominator": 1, "complete": False,
            })
            self.assertEqual(result["items"], active["items"])
            first, *pending = result["items"]["rows"]
            for item in pending:
                self.assertEqual((item["inference_state"], item["save_state"]), ("pending", "pending"))
                self.assertIsNone(item["prediction"])
                self.assertIsNone(item["request_id"])
                self.assertIsNone(item["alert_id"])
            self.assert_recovered(client, body, result)
            replay = client.post(START, json=body)
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.json(), result)
            self.assertNotIn("PRIVATE_VALUE", replay.text)
            self.assertEqual([call.args for call in infer.call_args_list], [("first",), ("first again",)])
        with closing(sqlite3.connect(self.settings.db_path)) as db:
            self.assertEqual(db.execute("SELECT request_id FROM requests").fetchall(), [(first["request_id"],)])
            self.assertEqual(db.execute("SELECT alert_id, request_id FROM alerts").fetchall(),
                             [(first["alert_id"], first["request_id"])])
            self.assertEqual(db.execute("SELECT count(*) FROM bulk_unsaved_predictions").fetchone(), (0,))

    def test_preexisting_bulk_run_keeps_saved_prediction_after_schema_upgrade(self):
        with self.client() as client:
            body = self.body(self.stage(client)["staging_id"])
            response = client.post(START, json=body)
            self.assertEqual(response.status_code, 201, response.text)
            run_id = response.json()["run_id"]
            previous = self.completed(client, run_id)
        with closing(sqlite3.connect(self.settings.db_path)) as db, db:
            db.execute("DROP TABLE bulk_unsaved_predictions")
            db.execute("DROP TABLE bulk_run_class_orders")
            db.execute("PRAGMA user_version = 5")
        with self.client() as client:
            self.assertEqual(self.read(client, run_id), previous)
            self.assert_recovered(client, body, previous)

    def test_interrupted_run_keeps_its_start_committed_with_saved_progress(self):
        app = create_app(self.settings)
        second_started = Event()
        shutdown_started = Event()
        release = Event()

        def pause_inference(request_text: str):
            if request_text == "second":
                second_started.set()
                if not release.wait(5):
                    raise TimeoutError("Inference was not released")
            return predict_mock(request_text)

        def lose_storage_during_second_save(path, run_id, row, prediction, metadata):
            if row["record_number"] == 3:
                raise StorageError("PRIVATE_VALUE")
            save_bulk_item(path, run_id, row, prediction, metadata)

        def release_on_shutdown():
            shutdown_started.wait(5)
            release.set()

        with (
            patch("backend.services.inference.predict_mock", side_effect=pause_inference) as infer,
            patch("backend.services.bulk.save_bulk_item", side_effect=lose_storage_during_second_save),
            ThreadPoolExecutor(max_workers=1) as worker,
            TestClient(app, base_url="http://127.0.0.1:8000") as client,
        ):
            with closing(sqlite3.connect(self.settings.db_path)) as db, db:
                db.execute("CREATE TRIGGER refuse_failed_run BEFORE UPDATE OF state ON runs "
                           "WHEN NEW.state = 'failed' BEGIN SELECT RAISE(ABORT, 'PRIVATE_VALUE'); END")
            shutdown = app.state.bulk_coordinator.shutdown

            async def observe_shutdown():
                shutdown_started.set()
                await shutdown()

            app.state.bulk_coordinator.shutdown = observe_shutdown
            worker.submit(release_on_shutdown)
            stage = self.stage(client, b"request,label\nfirst,malicious\nsecond,normal\n,normal\nthird,normal\n")
            body = self.body(stage["staging_id"])
            response = client.post(START, json=body)
            self.assertEqual(response.status_code, 201, response.text)
            run_id = response.json()["run_id"]
            self.assertTrue(second_started.wait(5))
            active = self.read(client, run_id)
            self.assertEqual(active["state"], "running")
            self.assertEqual(active["counts"]["saved"], 1)
            self.assertEqual(active["counts"]["submitted_for_inference"], 2)

        self.assertEqual([call.args for call in infer.call_args_list], [("first",), ("second",)])
        with closing(sqlite3.connect(self.settings.db_path)) as db:
            self.assertEqual(db.execute("SELECT state FROM runs WHERE run_id = ?", (run_id,)).fetchone(), ("running",))
            self.assertEqual(db.execute("SELECT staging_id FROM bulk_staging").fetchall(), [(body["staging_id"],)])
        with self.client() as client, patch("backend.services.inference.predict_mock", wraps=predict_mock) as infer:
            interrupted = self.read(client, run_id)
            self.assertEqual(interrupted["state"], "interrupted")
            self.assertIsNotNone(interrupted["finished_at"])
            self.assertTrue(interrupted["progress_incomplete"])
            for field in ("run_id", "mode", "input_source", "model_id", "model_version", "source", "bundle_id",
                          "created_at", "validation", "counts", "observed", "evaluation", "items"):
                self.assertEqual(interrupted[field], active[field], field)
            self.assertFalse(interrupted["evaluation"]["complete"])
            self.assertEqual(interrupted["evaluation"]["eligible_for_evaluation"], 1)
            first, second, rejected, third = interrupted["items"]["rows"]
            self.assertIsNotNone(first["alert_id"])
            self.assertEqual(rejected["validation_state"], "rejected")
            for item in (second, third):
                self.assertEqual((item["inference_state"], item["save_state"]), ("pending", "pending"))
                self.assertIsNone(item["request_id"])
                self.assertIsNone(item["alert_id"])
            with closing(sqlite3.connect(self.settings.db_path)) as db:
                self.assertEqual(db.execute("SELECT staging_id FROM bulk_staging").fetchall(), [])
                self.assertEqual(db.execute("SELECT alert_id, request_id FROM alerts").fetchall(),
                                 [(first["alert_id"], first["request_id"])])
            operation = self.assert_recovered(client, body, interrupted)
            assert_b5_example(self, "interrupted-recovery", "BulkOperationRecovery", operation)
            replay = client.post(START, json=body)
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.json(), interrupted)
            self.assert_error(client.post(START, json={**body, "operation_key": "fresh-bulk-key"}),
                              409, "STAGING_ALREADY_USED")
            infer.assert_not_called()

            fresh = self.body(self.stage(client, b"request\nsecond\n")["staging_id"], operation_key="fresh-bulk-key")
            start = client.post(START, json=fresh)
            self.assertEqual(start.status_code, 201, start.text)
            self.assertNotEqual(start.json()["run_id"], run_id)
            self.assertEqual(self.completed(client, start.json()["run_id"])["counts"]["saved"], 1)
            self.assert_recovered(client, body, interrupted)
            infer.assert_called_once_with("second")

    def test_known_unresolved_bulk_key_blocks_dispatch_and_preserves_binding(self):
        with self.client() as client, patch("backend.services.inference.predict_mock", wraps=predict_mock) as infer:
            body = self.body(self.stage(client)["staging_id"])
            response = client.post(START, json=body)
            self.assertEqual(response.status_code, 201, response.text)
            completed = self.completed(client, response.json()["run_id"])

            # Force an unresolved ledger entry with its original durable binding.
            with closing(sqlite3.connect(self.settings.db_path)) as db, db:
                db.execute("UPDATE operation_keys SET state = 'uncertain' WHERE operation_key = ?", (body["operation_key"],))
            operation = client.get(f"{OPERATIONS}/{body['operation_key']}")
            self.assertEqual(operation.status_code, 200, operation.text)
            self.assertEqual(operation.headers["cache-control"], "no-store")
            assert_b5_example(self, "unresolved-recovery", "BulkOperationRecovery", operation.json())
            self.assertEqual(operation.json(), {
                "operation_key": body["operation_key"], "kind": "bulk_start", "state": "uncertain",
                "retry_eligible": False, "result": None,
            })
            self.assert_error(client.post(START, json=body), 409, "OPERATION_IN_PROGRESS")
            self.assert_error(client.post(START, json={**body, "staging_id": "missing"}), 409, "OPERATION_KEY_CONFLICT")
            with closing(sqlite3.connect(self.settings.db_path)) as db, db:
                db.execute("UPDATE operation_keys SET state = 'committed' WHERE operation_key = ?", (body["operation_key"],))
            self.assert_recovered(client, body, completed)
            infer.assert_called_once_with("first")

    def test_unreadable_operation_or_linked_snapshot_returns_storage_failed(self):
        with self.client() as client:
            body = self.body(self.stage(client)["staging_id"])
            response = client.post(START, json=body)
            self.assertEqual(response.status_code, 201, response.text)
            completed = self.completed(client, response.json()["run_id"])
            self.assert_recovered(client, body, completed)
            operation_url = f"{OPERATIONS}/{body['operation_key']}"

            with closing(sqlite3.connect(self.settings.db_path)) as db, db:
                db.execute("DROP TABLE run_items")
            with self.assertLogs("prism", level="ERROR") as logs:
                read_error = client.get(f"{START}/{completed['run_id']}")
            self.assert_error(read_error, 500, "STORAGE_FAILED")
            assert_b5_example(self, "storage-error", "BulkApiError", read_error.json())
            self.assertEqual(logs.output, ["ERROR:prism.api:Application storage operation failed"])
            self.assert_error(client.get(operation_url), 500, "STORAGE_FAILED")
            self.assert_error(client.post(START, json=body), 500, "STORAGE_FAILED")

            with closing(sqlite3.connect(self.settings.db_path)) as db, db:
                db.execute("DROP TABLE operation_keys")
            self.assert_error(client.get(operation_url), 500, "STORAGE_FAILED")
            self.assert_error(client.get(f"{OPERATIONS}/unknown-key"), 500, "STORAGE_FAILED")

    def test_missing_run_or_provenance_returns_storage_failed_for_a_known_key(self):
        for missing in ("runs", "bulk_runs", "run_link"):
            settings = replace(self.settings, db_path=self.settings.db_path.with_name(f"{missing}.sqlite3"))
            with self.subTest(missing=missing), self.client(settings) as client:
                body = self.body(self.stage(client)["staging_id"])
                response = client.post(START, json=body)
                self.assertEqual(response.status_code, 201, response.text)
                completed = self.completed(client, response.json()["run_id"])
                with closing(sqlite3.connect(settings.db_path)) as db, db:
                    if missing == "run_link":
                        # Simulate a link lost before storage enforced link immutability.
                        db.execute("DROP TRIGGER operation_keys_keep_bulk_run_link_immutable")
                        db.execute("UPDATE operation_keys SET run_id = NULL WHERE operation_key = ?", (body["operation_key"],))
                    else:
                        db.execute(f"DELETE FROM {missing} WHERE run_id = ?", (completed["run_id"],))
                if missing != "run_link":
                    self.assert_error(client.get(f"{START}/{completed['run_id']}"), 500, "STORAGE_FAILED")
                self.assert_error(client.get(f"{OPERATIONS}/{body['operation_key']}"), 500, "STORAGE_FAILED")
                self.assert_error(client.post(START, json=body), 500, "STORAGE_FAILED")

    def test_missing_item_or_saved_evidence_returns_storage_failed(self):
        for table in ("run_items", "requests", "alerts"):
            settings = replace(self.settings, db_path=self.settings.db_path.with_name(f"missing-{table}.sqlite3"))
            with self.subTest(table=table), self.client(settings) as client:
                body = self.body(self.stage(client, b"request\nfirst\nsecond\n")["staging_id"])
                response = client.post(START, json=body)
                self.assertEqual(response.status_code, 201, response.text)
                run_id = response.json()["run_id"]
                first = self.completed(client, run_id)["items"]["rows"][0]
                self.assertIsNotNone(first["alert_id"])
                id_column = {"run_items": "run_item_id", "requests": "request_id", "alerts": "alert_id"}[table]
                with closing(sqlite3.connect(settings.db_path)) as db, db:
                    db.execute(f"DELETE FROM {table} WHERE {id_column} = ?", (first[id_column],))
                self.assert_error(client.get(f"{START}/{run_id}", params={"page": 2, "page_size": 1}),
                                  500, "STORAGE_FAILED")
                self.assert_error(client.get(f"{OPERATIONS}/{body['operation_key']}"), 500, "STORAGE_FAILED")
                self.assert_error(client.post(START, json=body), 500, "STORAGE_FAILED")

    def test_committed_key_cannot_move_to_another_run_with_identical_input(self):
        with self.client() as client:
            original = self.body(self.stage(client)["staging_id"])
            second = self.body(self.stage(client)["staging_id"], operation_key="second-key")
            original_start = client.post(START, json=original)
            second_start = client.post(START, json=second)
            self.assertEqual(original_start.status_code, 201, original_start.text)
            self.assertEqual(second_start.status_code, 201, second_start.text)
            original_run = self.completed(client, original_start.json()["run_id"])
            second_run = self.completed(client, second_start.json()["run_id"])
            with closing(sqlite3.connect(self.settings.db_path)) as db, db:
                db.execute("PRAGMA foreign_keys = ON")
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("UPDATE operation_keys SET run_id = ? WHERE operation_key = ?",
                               (second_run["run_id"], original["operation_key"]))
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("UPDATE operation_keys SET kind = 'prediction' WHERE operation_key = ?",
                               (original["operation_key"],))
            self.assert_recovered(client, original, original_run)
            self.assert_recovered(client, second, second_run)
            self.assert_error(client.post(START, json={**original, "staging_id": second["staging_id"]}),
                              409, "OPERATION_KEY_CONFLICT")

    def test_start_boundary_and_fresh_stage_errors_are_safe(self):
        with self.client() as client:
            stage = self.stage(client)["staging_id"]
            body = self.body(stage)
            invalid_json = b'{"PRIVATE_VALUE":'
            self.assert_error(client.post(START, content=invalid_json, headers={
                "Host": "bad.test", "Origin": "https://bad.test",
            }), 400, "INVALID_HOST")
            self.assert_error(client.post(START, content=invalid_json, headers={"Origin": "https://bad.test"}), 403, "ORIGIN_FORBIDDEN")
            for content in (invalid_json, b"\xff", b'{"extra": NaN}'):
                self.assert_error(client.post(START, content=content), 400, "INVALID_JSON")
            duplicate_key = '{"operation_key":"PRIVATE_VALUE",' + json.dumps(body)[1:]
            self.assert_error(client.post(START, content=duplicate_key), 422, "INVALID_INPUT")
            self.assert_error(client.post(START, content=duplicate_key + "{"), 400, "INVALID_JSON")
            for field in body:
                self.assert_error(client.post(START, json={key: value for key, value in body.items() if key != field}), 422, "INVALID_INPUT")
            for values in (
                {"extra": "PRIVATE_VALUE"}, {"operation_key": "short"}, {"operation_key": "a" * 129},
                {"operation_key": "valid-key\n"}, {"operation_key": "é" * 8}, {"expected_source": "other"},
                {"expected_model_version": False}, {"staging_id": " "},
            ):
                with self.subTest(values=values):
                    self.assert_error(client.post(START, json={**body, **values}), 422, "INVALID_INPUT")
            self.assert_error(client.post(START, json={**body, "staging_id": "missing", "model_id": "PRIVATE_VALUE"}), 404, "RECORD_NOT_FOUND")
            self.assert_error(client.post(START, json={**body, "model_id": "PRIVATE_VALUE"}), 422, "UNKNOWN_MODEL")
            self.assert_error(client.post(START, json={**body, "expected_model_version": "PRIVATE_VALUE"}), 409, "MODEL_REVISION_MISMATCH")
            self.assert_error(client.post(START, json={**body, "expected_source": "trained"}), 409, "MODEL_REVISION_MISMATCH")
            self.assert_error(client.get(f"{START}/missing"), 404, "RECORD_NOT_FOUND")
            self.assert_error(client.get(f"{START}/missing?page=0"), 422, "INVALID_INPUT")
            self.assert_error(client.get(f"{START}/missing?page=0", headers={"Host": "bad.test"}), 400, "INVALID_HOST")
            self.assert_error(client.get(f"{OPERATIONS}/short"), 422, "INVALID_INPUT")
            self.assert_error(client.get(f"{OPERATIONS}/short", headers={"Host": "bad.test"}), 400, "INVALID_HOST")
            self.assert_error(client.get(f"{OPERATIONS}/unknown-key", headers={"Origin": "https://bad.test"}),
                              404, "RECORD_NOT_FOUND")
            with closing(sqlite3.connect(self.settings.db_path)) as db, db:
                db.execute("INSERT INTO bulk_staging SELECT 'expired', input_identity, staged_data, created_at, "
                           "'2000-01-01T00:00:00Z' FROM bulk_staging WHERE staging_id = ?", (stage,))
            self.assert_error(client.post(START, json={**body, "staging_id": "expired"}), 404, "RECORD_NOT_FOUND")
            for key in ("aa-AA_00", "a" * 128):
                response = client.post(START, json=self.body(self.stage(client)["staging_id"], operation_key=key))
                self.assertEqual(response.status_code, 201, response.text)
                self.completed(client, response.json()["run_id"])

        with self.client(replace(self.settings, allow_mocks=False)) as client:
            self.assert_error(client.post(START, json=body), 503, "MODEL_UNAVAILABLE")

    def test_rejects_old_label_mapping_and_a_key_bound_to_simulation(self):
        with self.client() as client:
            labeled = self.stage(client, b"request,label\nfirst,malicious\n")["staging_id"]
        manifest = build_valid_bundle(self.settings.bundle_dir, bias=np.array([0.0, 1.0]))
        write_valid_sample_pack(self.settings.samples_dir, manifest)
        with self.client() as client:
            selection = {
                "operation_key": "simulation-key",
                "model_id": "logistic_regression",
                "expected_model_version": "lr-fixture-1",
                "expected_source": "trained",
            }
            self.assert_error(client.post(START, json=self.body(labeled, **selection)), 409, "MODEL_REVISION_MISMATCH")
            simulation = client.post("/api/v1/runs/simulation", json=selection)
            self.assertEqual(simulation.status_code, 201, simulation.text)
            simulation_lookup = client.get(f"{OPERATIONS}/simulation-key")
            self.assertEqual(simulation_lookup.status_code, 200, simulation_lookup.text)
            self.assertEqual(simulation_lookup.json()["kind"], "simulation_start")
            self.assertEqual(simulation_lookup.json()["result"]["run_id"], simulation.json()["run_id"])
            self.assert_error(client.get(f"{START}/{simulation.json()['run_id']}"), 404, "RECORD_NOT_FOUND")
            self.assert_error(client.post(START, json=self.body("missing", **selection)), 409, "OPERATION_KEY_CONFLICT")
            selection["operation_key"] = "trained-bulk-key"
            response = client.post(START, json=self.body(self.stage(client)["staging_id"], **selection))
            self.assertEqual(response.status_code, 201, response.text)
            result = self.completed(client, response.json()["run_id"])
            self.assertEqual(result["bundle_id"], manifest["bundle_id"])
            self.assertEqual(result["items"]["rows"][0]["prediction"]["source"], "trained")
            self.assertEqual(result["observed"]["verdict_counts"], {"normal": 0, "malicious": 1})
            self.assertEqual(result["observed"]["category_counts"], {"sql_injection": 1})
            self.assert_error(client.post("/api/v1/runs/simulation", json=selection), 409, "OPERATION_KEY_CONFLICT")

    def test_pre_b5_predictions_survive_initialization_and_failed_admission_leaves_stage_unclaimed(self):
        with self.client() as client:
            manual = client.post("/api/v1/predictions", json={
                "model_id": "ann", "operation_key": "manual-key", "expected_model_version": "mock-ann-v1",
                "expected_source": "mock", "request_text": "first",
            })
            self.assertEqual(manual.status_code, 200, manual.text)
            receipt = client.get(f"{OPERATIONS}/manual-key").json()
        with closing(sqlite3.connect(self.settings.db_path)) as db, db:
            # The B5.3 migration is additive. Removing its side table recreates the v4 schema.
            db.execute("DROP TABLE bulk_runs")
            db.execute("PRAGMA user_version = 4")
            previous = db.execute("SELECT * FROM requests").fetchall()
            previous_alerts = db.execute("SELECT * FROM alerts").fetchall()

        with self.client() as client:
            self.assertEqual(client.get(f"{OPERATIONS}/manual-key").json(), receipt)
            body = self.body(self.stage(client)["staging_id"])
            self.assert_error(client.post(START, json={**body, "operation_key": "manual-key"}),
                              409, "OPERATION_KEY_CONFLICT")
            self.assertEqual(client.get(f"{OPERATIONS}/manual-key").json(), receipt)
            with closing(sqlite3.connect(self.settings.db_path)) as db, db:
                self.assertEqual(db.execute("SELECT * FROM requests").fetchall(), previous)
                self.assertEqual(db.execute("SELECT * FROM alerts").fetchall(), previous_alerts)
                db.execute("CREATE TRIGGER refuse_bulk_item BEFORE INSERT ON run_items "
                           "BEGIN SELECT RAISE(ABORT, 'PRIVATE_VALUE'); END")
            self.assert_error(client.post(START, json=body), 500, "STORAGE_FAILED")
            with closing(sqlite3.connect(self.settings.db_path)) as db, db:
                self.assertEqual(db.execute("SELECT count(*) FROM runs").fetchone(), (0,))
                self.assertEqual(db.execute("SELECT count(*) FROM bulk_runs").fetchone(), (0,))
                self.assertEqual(db.execute("SELECT count(*) FROM operation_keys").fetchone(), (1,))
                db.execute("DROP TRIGGER refuse_bulk_item")
            response = client.post(START, json=body)
            self.assertEqual(response.status_code, 201, response.text)
            self.completed(client, response.json()["run_id"])
