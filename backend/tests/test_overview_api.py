"""Verify Overview and its drill-downs through the public FastAPI routes."""

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.storage import admit_simulation, connect_database, insert_prediction_records
from backend.tests.api_contract import published_api_validator
from backend.tests.test_bundle_and_readiness import (
    build_valid_bundle, default_ann_arrays, default_decision_tree_arrays, update_benchmark_digest,
    write_valid_benchmark_evidence,
)


OVERVIEW = "/api/v1/overview"
HISTORY = "/api/v1/requests/query"
ALERTS = "/api/v1/alerts"
THREATS = "/api/v1/threats/summary"
READINESS = "/api/v1/readiness"
BENCHMARK = "/api/v1/benchmark"
START = "2026-12-02T16:30:15.000Z"
END = "2026-12-02T16:33:30.000Z"


class OverviewApiTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.settings = Settings(db_path=folder / "prism.sqlite3", bundle_dir=folder / "bundle", samples_dir=folder / "samples")
        self.client = self.enterContext(TestClient(create_app(self.settings), base_url="http://127.0.0.1:8000"))

    def seed(self, db, key, *, at=START, category: str | None = "alpha", label: str | None = "Captured Alpha",
             provider="trained", run=None, model="ann", duration=2.0):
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

    def held_out_fixture(self):
        manifest = build_valid_bundle(
            self.settings.bundle_dir, decision_tree=default_decision_tree_arrays(), ann=default_ann_arrays(),
        )
        path = write_valid_benchmark_evidence(self.settings.bundle_dir, manifest)
        artifact = json.loads(path.read_bytes())
        artifact["held_out"] = {
            model_id: {
                "dataset_revision": artifact["dataset_revision"],
                "split_id": artifact["split_id"],
                "sample_count": 4,
                "model_version": model["model_version"],
                "protocol": {
                    "id": "overview-test-v1",
                    "class_ids": [entry["class_id"] for entry in artifact["classes"]],
                    "averaging": {
                        "precision": "macro", "recall": "macro", "f1": "macro",
                        "macro_f1": "macro", "weighted_f1": "weighted",
                    },
                    "undefined_class": "zero",
                },
                "metrics": {
                    "accuracy": score, "precision": score, "recall": score, "f1": score,
                    "macro_f1": score, "weighted_f1": score,
                    "attack_false_positive_rate": 0, "attack_false_negative_rate": None,
                },
                "metric_reasons": {"attack_false_negative_rate": "NO_ATTACK_SAMPLES"},
            }
            for (model_id, model), score in zip(artifact["models"].items(), (0.5, 0.75, 1), strict=True)
        }
        return path, artifact

    def install_evidence(self, path, artifact):
        path.write_text(json.dumps(artifact), encoding="utf-8")
        update_benchmark_digest(self.settings.bundle_dir)
        return TestClient(create_app(self.settings), base_url="http://127.0.0.1:8000")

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
            active = self.admit_active_simulation()
            invalid_reason = json.dumps({"code": "FIXTURE", "message": f"{canary}\ud800"})
            with connect_database(self.settings.db_path) as db:
                db.execute("UPDATE runs SET failure_reason = ? WHERE run_id = ?", (invalid_reason, active["run_id"]))
            readiness_failure = self.read(OVERVIEW, params)
            with connect_database(self.settings.db_path) as db:
                db.execute("UPDATE runs SET state = 'interrupted', failure_reason = NULL WHERE run_id = ?", (active["run_id"],))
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

    def test_unencodable_model_metadata_preserves_saved_sections(self):
        canary = "PRIVATE_OVERVIEW_REVISION"
        with connect_database(self.settings.db_path) as db:
            self.seed(db, "saved")
        baseline = self.read(OVERVIEW)
        build_valid_bundle(self.settings.bundle_dir, model_version=f"{canary}\ud800", ann=default_ann_arrays())
        self.client = self.enterContext(TestClient(create_app(self.settings), base_url="http://127.0.0.1:8000"))
        with self.assertLogs("prism.api", level="ERROR") as captured:
            unencodable = self.read(OVERVIEW, {"selected_model_id": "logistic_regression"})
            encodable = self.read(OVERVIEW, {"selected_model_id": "ann"})
        for result in (unencodable, encodable):
            self.assertEqual(result["readiness"]["reason"]["code"], "READINESS_UNAVAILABLE")
            for key in ("scope", "as_of_commit_seq", "activity", "recent_alerts"):
                self.assertEqual(result[key], baseline[key])
            self.assertNotIn(canary, json.dumps(result))
        self.assertEqual(unencodable["benchmark"]["reason"]["code"], "BENCHMARK_UNAVAILABLE")
        self.assertIsNone(unencodable["benchmark"]["model"])
        self.assertEqual(encodable["benchmark"]["reason"]["code"], "EVIDENCE_UNAVAILABLE")
        self.assertEqual(encodable["benchmark"]["model"]["status"], "ready")
        self.assertNotIn(canary, "\n".join(captured.output))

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

    def test_selected_held_out_scores_match_benchmark_and_keep_the_saved_snapshot(self):
        path, artifact = self.held_out_fixture()
        with connect_database(self.settings.db_path) as db:
            self.seed(db, "saved-ann")
            self.seed(db, "saved-tree", model="decision_tree")
            self.seed(db, "after-cutoff")
        params = {"as_of_commit_seq": 2}
        baseline = self.read(OVERVIEW, params)
        self.assertEqual(baseline["activity"]["data"]["total_predictions"], 2)
        self.assertEqual([row["alert_id"] for row in baseline["recent_alerts"]["data"]["rows"]], [
            "alert-saved-tree", "alert-saved-ann",
        ])
        with self.install_evidence(path, artifact) as self.client:
            overview = self.read(OVERVIEW, {**params, "selected_model_id": "ann"})
            benchmark = self.read(BENCHMARK)

        panel = overview["benchmark"]
        self.assertEqual(panel["status"], "available")
        self.assertIsNone(panel["reason"])
        self.assertEqual(panel["selected_model_id"], "ann")
        self.assertEqual(panel["model"]["model_version"], "ann-fixture-1")
        self.assertEqual(panel["evidence_readiness"], {"status": "ready", "reason": None})
        data = panel["data"]
        self.assertEqual(data["metrics"]["accuracy"], 1)
        self.assertEqual(data["metrics"]["attack_false_positive_rate"], 0)
        self.assertEqual(data["metric_reasons"]["attack_false_negative_rate"]["code"], "NO_ATTACK_SAMPLES")
        self.assertEqual(data["split_id"], "split-test-1")
        self.assertEqual(data["model_version"], "ann-fixture-1")
        result = benchmark["measurements"]["held_out"]["ann"]["result"]
        self.assertEqual(data, {key: value for key, value in result.items()
                                if key not in {"per_class", "confusion_matrix", "detail_reasons"}})
        for key in ("scope", "as_of_commit_seq", "activity", "recent_alerts"):
            self.assertEqual(overview[key], baseline[key])
        incomplete = deepcopy(overview)
        incomplete["benchmark"]["data"]["protocol"]["id"] = None
        self.assertFalse(published_api_validator("OverviewResponse").is_valid(incomplete))

    def test_other_models_do_not_gate_the_selected_held_out_summary(self):
        path, original = self.held_out_fixture()
        for other_state in ("stale", "missing"):
            with self.subTest(other_state=other_state):
                artifact = deepcopy(original)
                if other_state == "stale":
                    artifact["models"]["decision_tree"]["model_version"] = "old-tree"
                    artifact["held_out"]["decision_tree"]["model_version"] = "old-tree"
                else:
                    del artifact["models"]["decision_tree"]
                    del artifact["held_out"]["decision_tree"]
                with self.install_evidence(path, artifact) as self.client:
                    panel = self.read(OVERVIEW, {"selected_model_id": "ann"})["benchmark"]
                    self.assertEqual(panel["status"], "available")
                    self.assertEqual(panel["data"]["metrics"]["accuracy"], 1)
                    self.assertEqual(panel["evidence_readiness"]["status"], "unavailable")

                del artifact["held_out"]["ann"]
                with self.install_evidence(path, artifact) as self.client:
                    panel = self.read(OVERVIEW, {"selected_model_id": "ann"})["benchmark"]
                    self.assertEqual(panel["reason"]["code"], "BENCHMARK_SCORES_UNAVAILABLE")
                    self.assertIsNone(panel["data"])

    def test_selected_held_out_provenance_mismatch_leaves_other_sections_readable(self):
        path, original = self.held_out_fixture()
        with connect_database(self.settings.db_path) as db:
            self.seed(db, "saved")
        baseline = self.read(OVERVIEW)
        self.assertEqual(baseline["benchmark"]["reason"]["code"], "MODEL_NOT_SELECTED")
        self.assertIsNone(baseline["benchmark"]["data"])

        for field, stale_value in (
            ("model_version", "ann-fixture-0"), ("split_id", "earlier-test"), ("dataset_revision", "earlier-dataset"),
        ):
            with self.subTest(field=field):
                artifact = deepcopy(original)
                artifact["held_out"]["ann"][field] = stale_value
                with self.install_evidence(path, artifact) as self.client:
                    overview = self.read(OVERVIEW, {"selected_model_id": "ann"})
                    benchmark = self.read(BENCHMARK)
                self.assertEqual(overview["benchmark"]["reason"]["code"], "EVIDENCE_UNAVAILABLE")
                self.assertIsNone(overview["benchmark"]["data"])
                for key in ("scope", "as_of_commit_seq", "activity", "recent_alerts"):
                    self.assertEqual(overview[key], baseline[key])
                row = benchmark["measurements"]["held_out"]["ann"]
                self.assertEqual(row["status"], "historical")
                self.assertEqual(row["result"][field], stale_value)

    def test_ambiguous_test_split_is_unverified_even_when_the_selected_scores_are_missing(self):
        path, artifact = self.held_out_fixture()
        del artifact["held_out"]["ann"]
        manifest_path = self.settings.bundle_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        manifest["split_ids"]["train"] = manifest["split_ids"]["test"]
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

        with self.install_evidence(path, artifact) as self.client:
            panel = self.read(OVERVIEW, {"selected_model_id": "ann"})["benchmark"]
        self.assertEqual(panel["reason"]["code"], "EVIDENCE_UNAVAILABLE")
        self.assertIsNone(panel["data"])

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

    def admit_active_simulation(self):
        snapshot, _ = admit_simulation(
            self.settings.db_path, operation_key="active-fixture", input_identity="fixture", model_id="ann",
            model_revision="ann-saved", provider="trained", bundle_id="fixture", sample_pack_id="fixture-pack",
            dataset_revision="fixture-dataset", split="test", split_id="fixture-test", sample_count=2,
            requests_per_second=1.0, created_at=START,
        )
        return snapshot

    def test_reports_the_published_active_simulation_snapshot(self):
        snapshot = self.admit_active_simulation()
        actual = self.read(OVERVIEW)["readiness"]["data"]
        self.assertEqual(actual, self.read(READINESS))
        self.assertEqual(actual["active_simulation"], snapshot)
        with connect_database(self.settings.db_path) as db:
            db.execute("UPDATE runs SET failure_reason = 'unreadable json' WHERE run_id = ?", (snapshot["run_id"],))
        unavailable = self.read(OVERVIEW)
        readiness = unavailable["readiness"]["data"]
        self.assertEqual(readiness, self.read(READINESS))
        self.assertIsNone(readiness["active_simulation"])
        self.assertEqual(readiness["storage"]["reason"]["code"], "STORAGE_UNAVAILABLE")
        self.assertEqual(unavailable["activity"]["status"], "available")

    def test_rejects_invalid_and_repeated_queries_with_safe_uncached_errors(self):
        canary = "PRIVATE_OVERVIEW_INPUT"
        for params, status, code in (
            ([("provider", "all"), ("provider", "mock")], 422, "INVALID_INPUT"),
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
