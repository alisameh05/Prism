"""Verify the Phase B6 handoff through the public FastAPI API."""

from dataclasses import replace
from datetime import datetime
from functools import partial
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from typing import Any
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
import numpy as np

from backend.config import Settings, load_settings
from backend.main import create_app
from backend.services.inference import run_inference
from backend.services.registry import ModelEntry
from backend.storage import connect_database
from backend.tests.api_contract import published_api_validator
from backend.tests.test_bundle_and_readiness import build_valid_bundle, write_valid_sample_pack
from core.features import FEATURE_NAMES


HISTORY = "/api/v1/requests/query"
LIVE = "/api/v1/traffic/live"
ALERTS = "/api/v1/alerts"
THREATS = "/api/v1/threats/summary"
OVERVIEW = "/api/v1/overview"
SIMULATION = "/api/v1/runs/simulation"
BULK = "/api/v1/runs/bulk"
MODEL = "logistic_regression"
REVISION = "lr-b6-fixture"
ON_TIME = "2026-12-02T10:00:30.000Z"
LATE = "2026-12-02T09:59:30.000Z"
NORMAL = "GET /health HTTP/1.1"
KNOWN = "POST /fixture?view=demo HTTP/1.1"
UNKNOWN = "inert bulk row"
LATE_SAMPLE_TEXT = "inert late sample"
EXAMPLES = Path(__file__).resolve().parents[2] / "docs" / "examples" / "b6-api.json"


class FixtureDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls.fromisoformat(ON_TIME).astimezone(tz)


class B6HandoffTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(TemporaryDirectory()))
        self.settings = load_settings({
            "PRISM_DB_PATH": str(root / "prism.sqlite3"),
            "PRISM_BUNDLE_DIR": str(root / "bundle"),
            "PRISM_SAMPLES_DIR": str(root / "samples"),
            "PRISM_ALLOW_MOCKS": "true",
        })
        self.aliases: dict[str, str] = {}

    def client(self, settings: Settings | None = None) -> TestClient:
        return TestClient(create_app(settings or self.settings), base_url="http://127.0.0.1:8000")

    def check(self, response: httpx.Response, status: int = 200) -> Any:
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["content-type"], "application/json")
        return response.json()

    def example(
        self, name: str, request: dict[str, Any], request_schema: str | None,
        response: httpx.Response, response_schema: str, status: int = 200,
    ) -> Any:
        actual = self.check(response, status)
        expected = json.loads(EXAMPLES.read_text(encoding="utf-8"))[name]
        published_api_validator(response_schema).validate(actual)
        published_api_validator(response_schema).validate(expected["response"])
        if request_schema:
            validator = published_api_validator(request_schema)
            validator.validate(request)
            validator.validate(expected["request"])
        if response.request.method == "POST":
            self.assertEqual(json.loads(response.request.content), request)
        elif response_schema in {"SavedAlertDetail", "SavedRequestDetail"} or request_schema in {
            "SavedRequestDetailPath", "SavedAlertDetailPath",
        }:
            self.assertEqual(response.request.url.path.rsplit("/", 1)[-1], next(iter(request.values())))
        else:
            self.assertEqual(response.request.url.params.multi_items(),
                             [(key, str(value)) for key, value in request.items()])
        self.assertEqual(expected, {
            "method": response.request.method,
            "path": self.alias_path(response.request.url.path),
            "request": self.normalize(request),
            "status": status,
            "response": self.normalize(actual),
        }, name)
        return actual

    def alias_path(self, path: str) -> str:
        base, _, record_id = path.rpartition("/")
        return f"{base}/{self.aliases.get(record_id, record_id)}"

    def normalize(self, value: Any) -> Any:
        if isinstance(value, list):
            return [self.normalize(entry) for entry in value]
        if isinstance(value, dict):
            return {key: self.normalize_field(key, entry) for key, entry in value.items()}
        return self.aliases.get(value, value) if isinstance(value, str) else value

    def normalize_field(self, key: str, value: Any) -> Any:
        if key == "read_at":
            self.assertIsNotNone(datetime.fromisoformat(value).utcoffset())
            return "2026-12-02T10:01:00.000Z"
        if key in {"inference_time_ms", "mean_inference_time_ms"} and value is not None:
            self.assertGreaterEqual(value, 0)
            return 1.0
        if key == "confidence" and isinstance(value, (int, float)):
            return round(value, 12)
        return self.normalize(value)

    def install_fixture(self) -> None:
        weights = np.zeros((len(FEATURE_NAMES), 2))
        weights[FEATURE_NAMES.index("method_get"), 0] = 2  # v3 leaves method_get unscaled: GET logits [1, 0], POST [-1, 0], as v2 centring gave
        manifest = build_valid_bundle(self.settings.bundle_dir, model_version=REVISION, weights=weights, bias=np.array([-1.0, 0.0]))
        write_valid_sample_pack(self.settings.samples_dir, manifest, samples=[
            {"sample_id": "first", "class_id": "normal", "request_text": NORMAL},
            {"sample_id": "second", "class_id": "sql_injection", "request_text": LATE_SAMPLE_TEXT},
            {"sample_id": "third", "class_id": "sql_injection", "request_text": KNOWN},
        ])

    def manual(self, client: TestClient, name: str, request_text: str, verdict: str) -> dict[str, Any]:
        prediction = self.check(client.post("/api/v1/predictions", json={"model_id": MODEL, "request_text": request_text}))
        self.assertEqual((prediction["classification"], prediction["model_version"], prediction["source"]),
                         (verdict, REVISION, "trained"))
        receipt = prediction["save_receipt"]
        self.assertEqual(receipt["save_status"], "saved")
        self.register_receipt(name, receipt, verdict)
        return receipt

    def register_receipt(self, name: str, receipt: dict[str, Any], verdict: str) -> None:
        self.assertIsInstance(receipt["request_id"], str)
        self.aliases[receipt["request_id"]] = f"request-{name}"
        if verdict == "malicious":
            self.assertIsInstance(receipt["alert_id"], str)
            self.aliases[receipt["alert_id"]] = f"alert-{name}"
        else:
            self.assertIsNone(receipt["alert_id"])

    def poll(self, client: TestClient, path: str, state: str) -> dict[str, Any]:
        deadline = monotonic() + 5
        while True:
            snapshot = self.check(client.get(path))
            if snapshot["state"] == state:
                return snapshot
            self.assertIn(snapshot["state"], {"starting", "running", "pausing"})
            self.assertLess(monotonic(), deadline, f"Run did not reach {state}")
            sleep(0.01)

    def history(self, client: TestClient, filters: dict[str, Any]) -> dict[str, Any]:
        return self.check(client.post(HISTORY, json=filters))

    def test_empty_pages_and_live_bootstrap(self) -> None:
        with self.client() as client:
            self.example("history-empty", {}, "RequestHistoryQuery", client.post(HISTORY, json={}), "RequestHistoryPage")
            self.example("alerts-empty", {}, "SavedAlertsQuery", client.get(ALERTS), "SavedAlertsPage")
            self.example("live-empty", {}, "LiveStreamQuery", client.get(LIVE), "LiveStreamResponse")
            self.example("threats-empty", {}, "ThreatSummaryQuery", client.get(THREATS), "ThreatSummary")

    def save_simulation(self, client: TestClient) -> None:
        late_started, release = Event(), Event()

        def inference(model: ModelEntry, request_text: str):
            if request_text == LATE_SAMPLE_TEXT:
                late_started.set()
                if not release.wait(10):
                    raise TimeoutError("Fixture did not release the in-flight prediction")
            return run_inference(model, request_text)

        with (
            patch("backend.services.simulation.run_inference", side_effect=inference),
            patch("backend.services.simulation._timestamp", side_effect=lambda: LATE if release.is_set() else ON_TIME),
        ):
            try:
                run = self.check(client.post(SIMULATION, json={
                    "operation_key": "b6-simulation", "model_id": MODEL, "expected_model_version": REVISION,
                    "expected_source": "trained", "requests_per_second": 10,
                }), 201)
                run_id = run["run_id"]
                self.aliases[run_id] = "run-simulation"
                self.assertTrue(late_started.wait(5))
                bootstrap_request = {"run_id": run_id}
                response = client.get(LIVE, params=bootstrap_request)
                bootstrap = self.check(response)
                first, = bootstrap["rows"]
                self.aliases[first["request_id"]] = "request-simulation-first"
                self.example("live-bootstrap", bootstrap_request, "LiveStreamQuery", response, "LiveStreamResponse")
                self.assertEqual(first["verdict"], "normal")
                self.assertEqual((first["analyzed_at"], first["commit_seq"]), (ON_TIME, 3))
                request = {"run_id": run_id, "after_commit_seq": 3, "limit": 1, "count_only": "true"}
                before = self.check(client.get(LIVE, params=request))
                self.assertEqual((before["rows"], before["waiting_count"], before["next_commit_seq"]), ([], 0, 3))
                release.set()
                self.assertEqual(self.poll(client, f"{SIMULATION}/{run_id}", "completed")["saved_count"], 3)
            finally:
                release.set()

        paused = self.example("live-paused", request, "LiveStreamQuery", client.get(LIVE, params=request), "LiveStreamResponse")
        self.assertEqual((paused["rows"], paused["waiting_count"], paused["next_commit_seq"]), ([], 2, 3))
        catch_up = {"run_id": run_id, "after_commit_seq": 3, "limit": 1}
        response = client.get(LIVE, params=catch_up)
        late, = self.check(response)["rows"]
        self.aliases[late["request_id"]] = "request-simulation-late"
        self.example("live-catch-up", catch_up, "LiveStreamQuery", response, "LiveStreamResponse")
        self.assertEqual((late["analyzed_at"], late["commit_seq"], late["endpoint"], late["verdict"]), (LATE, 4, None, "malicious"))
        next_page = self.check(client.get(LIVE, params={**catch_up, "after_commit_seq": 4}))
        last, = next_page["rows"]
        self.aliases[last["request_id"]] = "request-simulation-last"
        self.assertEqual((last["analyzed_at"], last["commit_seq"], last["endpoint"], last["verdict"]),
                         (LATE, 5, "/fixture?view=demo", "malicious"))
        self.assertFalse(next_page["has_more"])
        self.assertEqual(self.check(client.get(LIVE, params={**catch_up, "after_commit_seq": 5}))["rows"], [])
        errors = self.check(client.get(LIVE, params={**catch_up, "after_commit_seq": 2}), 422)
        self.assertEqual(errors["error"]["code"], "INVALID_INPUT")

    def save_bulk(self, client: TestClient) -> list[dict[str, Any]]:
        source = f"request\n{NORMAL}\n{UNKNOWN}\n"
        stage = self.check(client.post("/api/v1/bulk/validate", headers={"content-type": "text/csv"}, content=source))
        run = self.check(client.post(BULK, json={
            "operation_key": "b6-bulk-start", "staging_id": stage["staging_id"], "model_id": "ann",
            "expected_model_version": "mock-ann-v1", "expected_source": "mock",
        }), 201)
        self.aliases[run["run_id"]] = "run-bulk"
        rows = self.poll(client, f"{BULK}/{run['run_id']}", "completed")["items"]["rows"]
        for name, row, verdict in zip(("bulk-normal", "bulk-attack"), rows, ("normal", "malicious"), strict=True):
            self.assertEqual(row["save_state"], "saved")
            self.assertEqual(row["prediction"]["classification"], verdict)
            self.register_receipt(name, row, verdict)
        return rows

    def test_all_save_modes_feed_pinned_reads_and_exact_details_after_restart(self) -> None:
        self.install_fixture()
        with (
            self.client() as client,
            patch("backend.api.routes_models.datetime", FixtureDateTime),
            patch("backend.bulk_storage.datetime", FixtureDateTime),
        ):
            self.manual(client, "manual-normal", NORMAL, "normal")
            manual = self.manual(client, "manual-attack", KNOWN, "malicious")
            self.save_simulation(client)
            _, bulk = self.save_bulk(client)

            filters = {"provider": "all", "page_size": 2}
            page = self.example("history-first-page", filters, "RequestHistoryQuery",
                                client.post(HISTORY, json=filters), "RequestHistoryPage")
            self.assertEqual((page["matching_count"], page["as_of_commit_seq"]), (7, 7))
            pinned = {**filters, "as_of_commit_seq": 7}
            history = self.history(client, {"provider": "all"})
            self.assertEqual([self.aliases[row["request_id"]] for row in history["rows"]], [
                "request-bulk-attack", "request-bulk-normal", "request-simulation-first", "request-manual-attack",
                "request-manual-normal", "request-simulation-last", "request-simulation-late",
            ])
            self.assertEqual(self.history(client, {})["scope"]["provider"], "trained")
            mock_run = self.history(client, {"run_id": history["rows"][0]["run_id"]})
            self.assertEqual((mock_run["scope"]["provider"], mock_run["matching_count"]), ("mock", 2))

            alert_params = {"provider": "all", "as_of_commit_seq": 7}
            alerts = self.check(client.get(ALERTS, params=alert_params))
            by_request = {row["request_id"]: row for row in alerts["rows"]}
            self.assertEqual(len(by_request), 4)
            for row in history["rows"]:
                self.assertEqual(row["request_id"] in by_request, row["verdict"] == "malicious")
                expected_identity = ("mock", "mock-ann-v1") if row["mode"] == "bulk" else ("trained", REVISION)
                self.assertEqual((row["source"], row["model_version"]), expected_identity)
                if row["mode"] == "simulation" and row["verdict"] == "malicious":
                    alert = by_request[row["request_id"]]
                    self.aliases[alert["alert_id"]] = self.aliases[row["request_id"]].replace("request-", "alert-", 1)

            bounds = {"from_ts": "2026-12-02T11:59:00+02:00", "to_ts": "2026-12-02T10:01:00Z", "provider": "all"}
            threat = self.example("threats-drill-down", bounds, "ThreatSummaryQuery",
                                  client.get(THREATS, params=bounds), "ThreatSummary")
            self.assertEqual((threat["total_alerts"], threat["unknown_endpoint_count"], threat["distinct_categories"]), (4, 2, 2))
            self.assertEqual([entry["count"] for entry in threat["timeline"]["bins"]], [2, 2])
            endpoint_filter = threat["known_endpoints"][0]["alert_filter"]
            unknown_filter = threat["unknown_endpoint_filter"]
            unknown = self.example("alerts-unknown", unknown_filter, "SavedAlertsQuery",
                                   client.get(ALERTS, params=unknown_filter), "SavedAlertsPage")
            self.assertEqual([row["endpoint"] for row in unknown["rows"]], [None, None])
            self.assertEqual({row["endpoint"] for row in self.check(client.get(ALERTS, params=endpoint_filter))["rows"]},
                             {"/fixture?view=demo"})

            overview = self.check(client.get(OVERVIEW, params=alert_params))
            activity = overview["activity"]["data"]
            self.assertEqual((activity["total_predictions"], activity["normal_predictions"], activity["malicious_predictions"]), (7, 3, 4))
            self.assertEqual(activity["malicious_share"], 4 / 7)
            self.assertEqual(activity["mean_inference_sample_count"], 7)
            self.assertAlmostEqual(activity["mean_inference_time_ms"], sum(row["inference_time_ms"] for row in history["rows"]) / 7)
            for bucket in activity["timeline"]["bins"]:
                self.assertEqual(self.history(client, bucket["history_filter"])["matching_count"], bucket["count"])

            self.manual(client, "refresh-one", KNOWN, "malicious")
            self.manual(client, "refresh-two", KNOWN, "malicious")
            refresh = self.example("history-refresh", filters, "RequestHistoryQuery",
                                   client.post(HISTORY, json=filters), "RequestHistoryPage")
            self.assertEqual((refresh["matching_count"], refresh["as_of_commit_seq"]), (9, 9))
            self.assertEqual(self.history(client, pinned), page)
            page_two_params = {**pinned, "page": 2}
            page_two = self.example("history-pinned-page", page_two_params, "RequestHistoryQuery",
                                    client.post(HISTORY, json=page_two_params), "RequestHistoryPage")
            self.assertEqual(page_two["rows"], history["rows"][2:4])
            self.assertEqual(self.check(client.get(ALERTS, params=alert_params)), alerts)
            pinned_threat = self.check(client.get(THREATS, params=threat["alert_filter"]))
            self.assertEqual({**pinned_threat, "read_at": threat["read_at"]}, threat)
            self.assertEqual(self.check(client.get(THREATS, params=bounds))["total_alerts"], 6)
            for bucket in threat["timeline"]["bins"] + threat["categories"] + threat["known_endpoints"]:
                self.assertEqual(self.check(client.get(ALERTS, params=bucket["alert_filter"]))["matching_count"], bucket["count"])
            pinned_overview = self.check(client.get(OVERVIEW, params=alert_params))
            self.assertEqual({**pinned_overview, "read_at": overview["read_at"]}, overview)
            fresh_overview = self.check(client.get(OVERVIEW, params={"provider": "all"}))
            fresh_alerts = self.check(client.get(ALERTS, params={"provider": "all"}))
            self.assertEqual(fresh_overview["recent_alerts"]["data"]["rows"], fresh_alerts["rows"][:5])
            self.assertEqual(len(fresh_overview["recent_alerts"]["data"]["rows"]), 5)

        unavailable = replace(self.settings, bundle_dir=self.settings.bundle_dir.with_name("absent"), allow_mocks=False)
        with self.client(unavailable) as client:
            models = self.check(client.get("/api/v1/models"))["models"]
            self.assertTrue(all(entry["status"] == "unavailable" for entry in models))
            failed = self.check(client.post("/api/v1/predictions", json={"model_id": MODEL, "request_text": NORMAL}), 503)
            self.assertEqual(failed["error"]["code"], "MODEL_UNAVAILABLE")
            self.assertEqual(self.history(client, {"provider": "all", "as_of_commit_seq": 7}), history)
            self.assertEqual(self.check(client.get(ALERTS, params=alert_params)), alerts)
            sim_run_id = history["rows"][-1]["run_id"]
            stream = self.check(client.get(LIVE, params={"run_id": sim_run_id}))
            self.assertEqual((stream["state"], stream["next_commit_seq"]), ("completed", 5))
            self.assertEqual([self.aliases[row["request_id"]] for row in stream["rows"]],
                             ["request-simulation-first", "request-simulation-last", "request-simulation-late"])
            opposing = self.history(client, {"mode": "simulation", "verdict": "normal", "provider": "all"})
            self.assertEqual(len(opposing["rows"]), 1)
            for name, receipt, text, label in (
                ("manual", manual, KNOWN, None), ("bulk", bulk, UNKNOWN, None),
                ("simulation", by_request[history["rows"][-1]["request_id"]], LATE_SAMPLE_TEXT, "sql_injection"),
            ):
                alert_args = {"alert_id": receipt["alert_id"]}
                alert = self.example(f"alert-detail-{name}", alert_args, "SavedAlertDetailPath",
                                     client.get(f"{ALERTS}/{receipt['alert_id']}"), "SavedAlertDetail")
                request_id = alert["summary"]["request_id"]
                self.assertEqual(request_id, receipt["request_id"])
                detail = self.example(f"request-detail-{name}", {"request_id": request_id}, "SavedRequestDetailPath",
                                      client.get(f"/api/v1/requests/{request_id}"), "SavedRequestDetail")
                self.assertEqual((detail["summary"], detail["request_text"], detail["reference_label"], detail["alert_id"]),
                                 (alert["request"], text, label, receipt["alert_id"]))

            path = f"/api/v1/requests/{bulk['request_id']}"
            ignore_text = partial(self.without_request_column, ignored_column="request_text")
            with patch("backend.request_storage.connect_database", side_effect=ignore_text):
                detail = self.example("request-evidence-unavailable", {"request_id": bulk["request_id"]},
                                      "SavedRequestDetailPath", client.get(path), "SavedRequestDetail")
                self.assertEqual((detail["request_text_availability"], detail["request_text"]), ("unavailable", None))

            ignore_request_id = partial(self.without_request_column, ignored_column="request_id")
            with patch("backend.alert_storage.connect_database", side_effect=ignore_request_id):
                detail = self.example("alert-evidence-unavailable", {"alert_id": bulk["alert_id"]},
                                      "SavedAlertDetailPath", client.get(f"{ALERTS}/{bulk['alert_id']}"), "SavedAlertDetail")
                self.assertEqual((detail["request_availability"], detail["request"]), ("unavailable", None))
                self.assertEqual(detail["summary"]["request_id"], bulk["request_id"])

            with connect_database(self.settings.db_path) as db:
                db.execute("ALTER TABLE alerts RENAME TO PRIVATE_STORAGE_DIAGNOSTIC")
            partial_params = {"provider": "all", "as_of_commit_seq": 7, "selected_model_id": MODEL}
            with self.assertLogs("prism.api", "ERROR") as logs:
                degraded_overview = self.example("overview-partial", partial_params, "OverviewQuery",
                                                 client.get(OVERVIEW, params=partial_params), "OverviewResponse")
            self.assertEqual(degraded_overview["activity"]["data"], activity)
            self.assertEqual(degraded_overview["recent_alerts"]["status"], "unavailable")
            self.assertEqual(degraded_overview["readiness"]["status"], "available")
            self.assertNotIn("PRIVATE_STORAGE_DIAGNOSTIC", "\n".join(logs.output) + json.dumps(degraded_overview))

    @staticmethod
    def without_request_column(path: Path, *, read_only: bool, ignored_column: str) -> sqlite3.Connection:
        connection = connect_database(path, read_only=read_only)

        def hide_column(action: int, table: str | None, column: str | None, *_unused: object) -> int:
            if action == sqlite3.SQLITE_READ and (table, column) == ("requests", ignored_column):
                return sqlite3.SQLITE_IGNORE
            return sqlite3.SQLITE_OK

        connection.set_authorizer(hide_column)
        return connection

    def test_safe_errors_guards_and_precedence(self) -> None:
        missing_request, missing_alert = "missing-request", "missing-alert"
        canaries = ("PRIVATE_TEXT", "PRIVATE_SEARCH", "PRIVATE_ENDPOINT", "PRIVATE_EXCEPTION")
        with self.client() as client:
            self.example("request-missing", {"request_id": missing_request}, "SavedRequestDetailPath",
                         client.get(f"/api/v1/requests/{missing_request}"), "B6ApiError", 404)
            self.example("alert-missing", {"alert_id": missing_alert}, "SavedAlertDetailPath",
                         client.get(f"{ALERTS}/{missing_alert}"), "B6ApiError", 404)
            with self.assertLogs("prism.api", "WARNING") as logs:
                failures = [
                    (client.post(HISTORY, headers={"host": "wrong.test:8000", "origin": "https://wrong.test"}, content="{"),
                     400, "INVALID_HOST"),
                    (client.get(THREATS, headers={"host": "wrong.test:8000"}), 400, "INVALID_HOST"),
                    (client.post(HISTORY, headers={"origin": "https://wrong.test"}, content="{"), 403, "ORIGIN_FORBIDDEN"),
                    (client.post(HISTORY, params={"search": canaries[1]}, content="{"), 415, "UNSUPPORTED_MEDIA_TYPE"),
                    (client.post(HISTORY, params={"search": canaries[1]}, headers={"content-type": "application/json"}, content="{"),
                     422, "INVALID_INPUT"),
                    (client.post(HISTORY, headers={"content-type": "application/json"}, content=f'{{"search":"{canaries[1]}"'),
                     400, "INVALID_JSON"),
                    (client.post(HISTORY, json={"search": canaries[1], "request_text": canaries[0]}), 422, "INVALID_INPUT"),
                ]
                with patch("backend.request_storage.connect_database", side_effect=sqlite3.OperationalError(canaries[3])):
                    failures.append((client.post(HISTORY, json={"search": canaries[1]}), 500, "STORAGE_FAILED"))
                for response, status, code in failures:
                    body = self.check(response, status)
                    published_api_validator("B6ApiError").validate(body)
                    self.assertEqual(body["error"]["code"], code)
                    for private in canaries:
                        self.assertNotIn(private, response.text)
            for private in canaries:
                self.assertNotIn(private, "\n".join(logs.output))
            self.check(client.post(HISTORY, json={}, headers={"origin": self.settings.allowed_origin}))
            self.check(client.get(LIVE, headers={"origin": "https://other.test"}))

    def test_query_schemas_and_runtime_limits(self) -> None:
        private_endpoint = "PRIVATE_ENDPOINT"
        with self.client() as client, self.assertLogs("prism.api", "WARNING") as logs:
            request = {"endpoint": f"/{private_endpoint}"}
            error = self.example("safe-error", request, None, client.get(ALERTS, params=request), "B6ApiError", 422)
            self.assertNotIn(private_endpoint, json.dumps(error))
            self.assertNotIn(private_endpoint, "\n".join(logs.output))
            self.assertFalse(published_api_validator("SavedAlertsQuery").is_valid(request))
            for path, schema, params in (
                (LIVE, "LiveStreamQuery", {"after_commit_seq": 0}),
                (LIVE, "LiveStreamQuery", {"run_id": "sim", "count_only": "true"}),
                (ALERTS, "SavedAlertsQuery", {"endpoint": "unknown", "include_unknown_endpoint": "false"}),
                (THREATS, "ThreatSummaryQuery", {"page": 1}),
                (OVERVIEW, "OverviewQuery", {"provider": "example"}),
            ):
                with self.subTest(path=path, params=params):
                    self.assertFalse(published_api_validator(schema).is_valid(params))
                    self.assertEqual(self.check(client.get(path, params=params), 422)["error"]["code"], "INVALID_INPUT")

            last_page = 2**63
            for request_body in ({"search": "é" * 512}, {"page": last_page, "page_size": 1}):
                with self.subTest(request_body=request_body):
                    self.check(client.post(HISTORY, json=request_body))
            for request_body in ({"search": "é" * 513}, {"page": last_page, "page_size": 2}, {"page": 1.0}):
                with self.subTest(request_body=request_body):
                    error = self.check(client.post(HISTORY, json=request_body), 422)
                    self.assertEqual(error["error"]["code"], "INVALID_INPUT")
