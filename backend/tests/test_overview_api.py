"""Verify Overview and its drill-downs through the public FastAPI routes."""

from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.storage import admit_simulation, connect_database, insert_prediction_records
from backend.tests.api_contract import published_api_validator
from backend.tests.test_bundle_and_readiness import (
    build_valid_bundle, default_ann_arrays, default_decision_tree_arrays, write_valid_benchmark_evidence,
)


OVERVIEW = "/api/v1/overview"
HISTORY = "/api/v1/requests/query"
ALERTS = "/api/v1/alerts"
THREATS = "/api/v1/threats/summary"
READINESS = "/api/v1/readiness"
START = "2026-12-02T16:30:15.000Z"
END = "2026-12-02T16:33:30.000Z"


class OverviewApiTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.settings = Settings(db_path=folder / "prism.sqlite3", bundle_dir=folder / "bundle", samples_dir=folder / "samples")
        self.app = create_app(self.settings)
        self.client = self.enterContext(TestClient(self.app, base_url="http://127.0.0.1:8000"))

    def seed(self, db, key, *, at=START, category="alpha", label="Captured Alpha", provider="trained",
             run=None, model="ann", duration=2.0):
        malicious = category is not None
        insert_prediction_records(
            db, request_id=f"request-{key}", alert_id=f"alert-{key}" if malicious else None,
            analyzed_at=at, model_id=model, model_revision=f"{model}-saved", provider=provider,
            classification="malicious" if malicious else "normal", class_id=category or "normal",
            class_label=label if malicious else "Normal", confidence=0.8, inference_time_ms=duration,
            request_text="inert fixture", parsed_metadata=json.dumps({"endpoint": "/fixture"}),
            mode="simulation" if run else "manual", run_id=run,
        )

    def read(self, path, params=None):
        response = self.client.post(path, json=params) if path == HISTORY else self.client.get(path, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        payload = response.json()
        if path == OVERVIEW:
            published_api_validator("OverviewResponse").validate(payload)
        return payload

    def assert_drill_downs(self, overview):
        activity = overview["activity"]["data"]
        history = self.read(HISTORY, activity["history_filter"])
        self.assertEqual(history["matching_count"], activity["total_predictions"])
        for verdict in ("normal", "malicious"):
            matching = self.read(HISTORY, {**activity["history_filter"], "verdict": verdict})
            self.assertEqual(matching["matching_count"], activity[f"{verdict}_predictions"])
        for bucket in activity["timeline"]["bins"]:
            with self.subTest(bucket=bucket):
                self.assertEqual(self.read(HISTORY, bucket["history_filter"])["matching_count"], bucket["count"])
        recent = overview["recent_alerts"]["data"]
        alerts = self.read(ALERTS, {**recent["alert_filter"], "page_size": 5})
        self.assertEqual(alerts["rows"], recent["rows"])
        self.assertEqual(alerts["matching_count"], activity["malicious_predictions"])
        for category in activity["categories"]:
            with self.subTest(category=category):
                self.assertEqual(self.read(ALERTS, category["alert_filter"])["matching_count"], category["count"])
                self.assertEqual(self.read(THREATS, category["alert_filter"])["total_alerts"], category["count"])

    def test_counts_bins_and_five_exact_alerts_keep_the_same_cutoff(self):
        with connect_database(self.settings.db_path) as db:
            self.seed(db, "below", at="2026-12-02T16:30:14.999999Z")
            for i in range(4):
                self.seed(db, f"alpha-{i}", duration=1.0)
            self.seed(db, "beta-1", at="2026-12-02T16:31:00Z", category="beta", label=None, duration=3.0)
            self.seed(db, "beta-2", at="2026-12-02T16:33:29.999999Z", category="beta", label="Captured Beta", duration=3.0)
            self.seed(db, "normal", category=None, model="decision_tree", duration=4.0)
            self.seed(db, "upper", at=END)
        filters = {"from_ts": "2026-12-02T18:30:15+02:00", "to_ts": END}
        overview = self.read(OVERVIEW, filters)
        self.assertEqual(overview["scope"], {"from_ts": START, "to_ts": END, "provider": "trained", "run_id": None})
        self.assertEqual(overview["as_of_commit_seq"], 9)
        self.assertEqual(datetime.fromisoformat(overview["read_at"]).tzinfo, timezone.utc)
        activity = overview["activity"]["data"]
        self.assertTrue(activity["has_saved_traffic"])
        self.assertEqual((activity["total_predictions"], activity["normal_predictions"], activity["malicious_predictions"]), (7, 1, 6))
        self.assertEqual(activity["malicious_share"], 6 / 7)
        self.assertEqual((activity["mean_inference_time_ms"], activity["mean_inference_sample_count"]), (2.0, 7))
        self.assertEqual(activity["history_filter"], {"from_ts": START, "to_ts": END, "provider": "trained", "as_of_commit_seq": 9})
        timeline = activity["timeline"]
        self.assertEqual((timeline["zone"], timeline["interval_minutes"], timeline["from_ts"], timeline["to_ts"]), ("UTC", 1, START, END))
        self.assertEqual([(row["from_ts"], row["to_ts"], row["count"]) for row in timeline["bins"]], [
            (START, "2026-12-02T16:31:00.000Z", 5),
            ("2026-12-02T16:31:00.000Z", "2026-12-02T16:32:00.000Z", 1),
            ("2026-12-02T16:32:00.000Z", "2026-12-02T16:33:00.000Z", 0),
            ("2026-12-02T16:33:00.000Z", END, 1),
        ])
        self.assertEqual([(row["category"], row["category_label"], row["count"]) for row in activity["categories"]], [
            ("alpha", "Captured Alpha", 4), ("beta", "Captured Beta", 2),
        ])
        recent = overview["recent_alerts"]["data"]
        self.assertEqual(recent["alert_filter"], activity["history_filter"])
        self.assertEqual([row["alert_id"] for row in recent["rows"]], [
            "alert-beta-2", "alert-beta-1", "alert-alpha-3", "alert-alpha-2", "alert-alpha-1",
        ])
        for row in recent["rows"]:
            self.assertEqual(self.read(f"{ALERTS}/{row['alert_id']}")["summary"], row)
            self.assertEqual(self.read(f"/api/v1/requests/{row['request_id']}")["alert_id"], row["alert_id"])
        self.assert_drill_downs(overview)

        with connect_database(self.settings.db_path) as db:
            self.seed(db, "late", at="2026-12-02T16:33:25Z")
        self.assert_drill_downs(overview)
        pinned = self.read(OVERVIEW, {**filters, "as_of_commit_seq": overview["as_of_commit_seq"]})
        self.assertEqual(pinned, {**overview, "read_at": pinned["read_at"]})
        fresh = self.read(OVERVIEW, filters)
        self.assertEqual((fresh["as_of_commit_seq"], fresh["activity"]["data"]["total_predictions"]), (10, 8))
        self.assert_drill_downs(fresh)

    def test_preserves_ready_panels_when_another_section_fails(self):
        canary = "PRIVATE_OVERVIEW_ERROR"
        with connect_database(self.settings.db_path) as db:
            self.seed(db, "saved")
        params = {"selected_model_id": "ann"}
        baseline = self.read(OVERVIEW, params)
        self.assertEqual(baseline["readiness"], {"status": "available", "reason": None, "data": self.read(READINESS)})
        self.assertEqual(baseline["benchmark"]["reason"]["code"], "MODEL_UNAVAILABLE")

        with self.assertLogs("prism.api", level="ERROR") as captured:
            with patch.object(self.app.state.registry, "readiness", side_effect=OSError(canary)):
                readiness_failure = self.read(OVERVIEW, params)
            with patch.object(self.app.state.registry, "get_model", side_effect=OSError(canary)):
                benchmark_failure = self.read(OVERVIEW, params)
            with connect_database(self.settings.db_path) as db:
                db.execute("DROP TRIGGER requests_are_immutable")
                db.execute("UPDATE requests SET inference_time_ms = ?", (canary,))
            activity_failure = self.read(OVERVIEW, params)
            with connect_database(self.settings.db_path) as db:
                db.execute("UPDATE requests SET inference_time_ms = 2.0")
                db.execute(f'ALTER TABLE alerts RENAME TO "{canary}"')
            recent_alerts_failure = self.read(OVERVIEW, params)
            with connect_database(self.settings.db_path) as db:
                db.execute("ALTER TABLE requests RENAME TO requests_unreadable")
            snapshot_failure = self.read(OVERVIEW, params)

        for result, affected, code in (
            (readiness_failure, "readiness", "READINESS_UNAVAILABLE"),
            (activity_failure, "activity", "STORAGE_FAILED"),
            (recent_alerts_failure, "recent_alerts", "STORAGE_FAILED"),
        ):
            with self.subTest(section=affected):
                section = result[affected]
                self.assertEqual((section["status"], section["data"], section["reason"]["code"]), ("unavailable", None, code))
                self.assertTrue(section["reason"]["message"])
                self.assertEqual({**result, affected: baseline[affected], "read_at": baseline["read_at"]}, baseline)
                self.assertNotIn(canary, json.dumps(result))
                self.assertNotIn(str(self.settings.db_path), str(result))
        self.assertIsNone(snapshot_failure["scope"])
        self.assertIsNone(snapshot_failure["as_of_commit_seq"])
        for section in ("activity", "recent_alerts"):
            self.assertEqual(snapshot_failure[section]["reason"]["code"], "STORAGE_FAILED")
        for section in ("readiness", "benchmark"):
            self.assertEqual(snapshot_failure[section], baseline[section])
        self.assertNotIn(canary, "\n".join(captured.output))
        self.assertNotIn(str(self.settings.db_path), "\n".join(captured.output))
        failed_benchmark = benchmark_failure["benchmark"]
        self.assertEqual((failed_benchmark["status"], failed_benchmark["reason"]["code"]), ("unavailable", "BENCHMARK_UNAVAILABLE"))
        self.assertNotIn(canary, json.dumps(benchmark_failure))
        self.assertEqual({**benchmark_failure, "benchmark": baseline["benchmark"], "read_at": baseline["read_at"]}, baseline)

    def test_selected_model_does_not_filter_activity_and_matching_metadata_does_not_imply_scores(self):
        manifest = build_valid_bundle(
            self.settings.bundle_dir, decision_tree=default_decision_tree_arrays(), ann=default_ann_arrays(),
        )
        with connect_database(self.settings.db_path) as db:
            self.seed(db, "saved-ann", model="ann")
            self.seed(db, "saved-tree", model="decision_tree")
        base = self.read(OVERVIEW, {"selected_model_id": "ann"})
        self.assertEqual(base["activity"]["data"]["total_predictions"], 2)
        self.assertEqual(base["benchmark"]["reason"]["code"], "MODEL_UNAVAILABLE")

        with TestClient(create_app(self.settings), base_url="http://127.0.0.1:8000") as no_evidence_client:
            response = no_evidence_client.get(OVERVIEW, params={"selected_model_id": "ann"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["cache-control"], "no-store")
            missing = response.json()
        self.assertEqual(missing["benchmark"]["reason"]["code"], "EVIDENCE_UNAVAILABLE")
        self.assertEqual(missing["benchmark"]["evidence_readiness"], missing["readiness"]["data"]["benchmark_evidence"])

        write_valid_benchmark_evidence(self.settings.bundle_dir, manifest)
        self.client = self.enterContext(TestClient(create_app(self.settings), base_url="http://127.0.0.1:8000"))
        for model_id in ("ann", "decision_tree"):
            with self.subTest(model_id=model_id):
                overview = self.read(OVERVIEW, {"selected_model_id": model_id})
                for key in ("activity", "recent_alerts", "scope", "as_of_commit_seq"):
                    self.assertEqual(overview[key], base[key])
                benchmark = overview["benchmark"]
                readiness = overview["readiness"]["data"]
                selected = next(model for model in readiness["models"] if model["model_id"] == model_id)
                self.assertEqual(benchmark["selected_model_id"], model_id)
                self.assertEqual(benchmark["model"], selected)
                self.assertEqual(benchmark["model"]["source"], "trained")
                self.assertEqual(benchmark["evidence_readiness"], {"status": "ready", "reason": None})
                self.assertEqual(benchmark["status"], "unavailable")
                self.assertEqual(benchmark["reason"]["code"], "BENCHMARK_SCORES_UNAVAILABLE")

    def test_provider_defaults_and_run_scope_follow_the_same_lists(self):
        with connect_database(self.settings.db_path) as db:
            db.executemany(
                "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, provider, bundle_id, state, "
                "created_at, updated_at) VALUES (?, 'simulation', 'fixture', 'ann', 'ann-saved', ?, 'fixture', "
                "'completed', ?, ?)",
                [("run-mock", "mock", START, START), ("run-trained", "trained", START, START)],
            )
            self.seed(db, "mock", provider="mock", run="run-mock")
            self.seed(db, "trained", run="run-trained")
            self.seed(db, "manual", category=None)
        for params, provider, count, run_id in (
            ({"as_of_commit_seq": 1}, "mock", 1, None),
            ({}, "trained", 2, None),
            ({"provider": "all"}, "all", 3, None),
            ({"run_id": "run-mock"}, "mock", 1, "run-mock"),
            ({"run_id": "run-trained", "provider": "all"}, "all", 1, "run-trained"),
            ({"run_id": "run-trained", "provider": "mock"}, "mock", 0, "run-trained"),
        ):
            with self.subTest(params=params):
                result = self.read(OVERVIEW, params)
                activity = result["activity"]["data"]
                self.assertEqual(result["scope"]["provider"], provider)
                self.assertEqual(activity["total_predictions"], count)
                self.assertEqual(activity["history_filter"].get("run_id"), run_id)
                self.assertEqual(activity["has_saved_traffic"], count > 0)
                self.assert_drill_downs(result)

    def test_empty_store_filtered_empty_and_normal_only_traffic(self):
        empty = self.read(OVERVIEW)
        self.assertEqual(empty["as_of_commit_seq"], 0)
        self.assertEqual(empty["scope"]["provider"], "trained")
        self.assertEqual(empty["benchmark"]["reason"]["code"], "MODEL_NOT_SELECTED")
        self.assertIsNone(empty["benchmark"]["model"])
        self.assertFalse(empty["activity"]["data"]["has_saved_traffic"])
        self.assertEqual(empty["activity"]["data"]["timeline"], {
            "from_ts": None, "to_ts": None, "interval_minutes": None, "zone": "UTC", "bins": [],
        })
        with connect_database(self.settings.db_path) as db:
            self.seed(db, "normal", category=None, duration=0)
        filtered = self.read(OVERVIEW, {"from_ts": "2026-12-02T16:31:00Z", "to_ts": END})
        self.assertTrue(filtered["activity"]["data"]["has_saved_traffic"])
        self.assertEqual([bucket["count"] for bucket in filtered["activity"]["data"]["timeline"]["bins"]], [0, 0, 0])
        for result in (empty, filtered):
            data = result["activity"]["data"]
            self.assertEqual((data["total_predictions"], data["normal_predictions"], data["malicious_predictions"]), (0, 0, 0))
            self.assertEqual((data["malicious_share"], data["mean_inference_time_ms"], data["mean_inference_sample_count"]), (None, None, 0))
            self.assert_drill_downs(result)

        normal = self.read(OVERVIEW)
        data = normal["activity"]["data"]
        self.assertTrue(data["has_saved_traffic"])
        self.assertEqual((data["total_predictions"], data["normal_predictions"], data["malicious_predictions"]), (1, 1, 0))
        self.assertEqual((data["malicious_share"], data["mean_inference_time_ms"], data["mean_inference_sample_count"]), (0, 0, 1))
        self.assertEqual(data["categories"], [])
        self.assertEqual(normal["recent_alerts"]["data"]["rows"], [])
        self.assert_drill_downs(normal)

    def test_reports_the_published_active_simulation_snapshot(self):
        snapshot, _ = admit_simulation(
            self.settings.db_path, operation_key="active-fixture", input_identity="fixture", model_id="ann",
            model_revision="ann-saved", provider="trained", bundle_id="fixture", sample_pack_id="fixture-pack",
            dataset_revision="fixture-dataset", split="test", split_id="fixture-test", sample_count=2,
            requests_per_second=1.0, created_at=START,
        )
        actual = self.read(OVERVIEW)["readiness"]["data"]
        self.assertEqual(actual, self.read(READINESS))
        self.assertEqual(actual["active_simulation"], snapshot)

    def test_rejects_invalid_and_repeated_queries_with_safe_uncached_errors(self):
        canary = "PRIVATE_OVERVIEW_INPUT"
        for params, status, code in (
            ([('provider', 'all'), ('provider', 'mock')], 422, "INVALID_INPUT"),
            ({"from_ts": END, "to_ts": START}, 422, "INVALID_INPUT"),
            ({"as_of_commit_seq": -1}, 422, "INVALID_INPUT"),
            ({"as_of_commit_seq": "1.0"}, 422, "INVALID_INPUT"),
            ({"as_of_commit_seq": 1}, 422, "INVALID_INPUT"),
            ({"model_id": canary}, 422, "INVALID_INPUT"),
            ({"run_id": canary}, 404, "RECORD_NOT_FOUND"),
            ({"selected_model_id": canary}, 422, "UNKNOWN_MODEL"),
        ):
            with self.subTest(params=params):
                response = self.client.get(OVERVIEW, params=params)
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.headers["cache-control"], "no-store")
                self.assertEqual(response.json()["error"]["code"], code)
                self.assertNotIn(canary, response.text)
