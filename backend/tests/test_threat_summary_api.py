"""Verify Threat Analysis counts and drill-downs through the public API."""

from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.storage import connect_database, insert_prediction_records
from backend.tests.api_contract import published_api_validator


ALERTS = "/api/v1/alerts"
SUMMARY = "/api/v1/threats/summary"
START = "2026-12-02T16:30:15.000Z"
END = "2026-12-02T16:33:30.000Z"


class ThreatSummaryApiTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        settings = Settings(db_path=folder / "prism.sqlite3", bundle_dir=folder / "bundle", samples_dir=folder / "samples")
        self.db_path = settings.db_path
        self.client = self.enterContext(TestClient(create_app(settings), base_url="http://127.0.0.1:8000"))

    def seed(self, db, key, *, at=START, category="alpha", label: str | None = "Captured Alpha", endpoint=None,
             provider="trained", run=None, malicious=True):
        insert_prediction_records(
            db, request_id=f"request-{key}", alert_id=f"alert-{key}" if malicious else None,
            analyzed_at=at, model_id="ann", model_revision="ann-fixture", provider=provider,
            classification="malicious" if malicious else "normal", class_id=category if malicious else "normal",
            class_label=label, confidence=0.8, inference_time_ms=1.2, request_text="inert fixture",
            parsed_metadata=json.dumps({"endpoint": endpoint}), mode="simulation" if run else "manual", run_id=run,
        )

    def read(self, path, params):
        response = self.client.get(path, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def read_summary(self, params):
        summary = self.read(SUMMARY, params)
        published_api_validator("ThreatSummary").validate(summary)
        return summary

    def assert_drill_downs(self, summary):
        self.assertEqual(self.read(ALERTS, summary["alert_filter"])["matching_count"], summary["total_alerts"])
        for bucket in summary["timeline"]["bins"] + summary["categories"] + summary["known_endpoints"]:
            with self.subTest(bucket=bucket):
                self.assertEqual(self.read(ALERTS, bucket["alert_filter"])["matching_count"], bucket["count"])
        unknown = summary["unknown_endpoint_filter"]
        if unknown is not None:
            self.assertEqual(unknown["endpoint"], "unknown")
            self.assertEqual(self.read(ALERTS, unknown)["matching_count"], summary["unknown_endpoint_count"])

    def test_clipped_bins_and_ranked_buckets_remain_pinned_after_commit(self):
        with connect_database(self.db_path) as db:
            self.seed(db, "below", at="2026-12-02T16:30:14.999999Z", endpoint="/z")
            self.seed(db, "first-z", at="2026-12-02T16:31:00Z", endpoint="/z", label=None)
            self.seed(db, "second-z", endpoint="/z")
            self.seed(db, "first-a", at="2026-12-02T16:33:29.999999Z", category="beta", label="Captured Beta", endpoint="/a")
            self.seed(db, "second-a", category="beta", label="Later Beta", endpoint="/a")
            self.seed(db, "unknown", category="gamma", label=None)
            self.seed(db, "upper", at=END)
        filters = {"from_ts": "2026-12-02T18:30:15+02:00", "to_ts": END, "include_unknown_endpoint": "true"}
        summary = self.read_summary(filters)
        self.assertEqual(summary["scope"], {
            "from_ts": START, "to_ts": END, "provider": "trained", "run_id": None,
            "category": None, "endpoint": None, "include_unknown_endpoint": True,
        })
        self.assertEqual(summary["as_of_commit_seq"], 7)
        self.assertEqual(datetime.fromisoformat(summary["read_at"]).tzinfo, timezone.utc)
        self.assertTrue(summary["has_saved_traffic"])
        self.assertEqual((summary["total_alerts"], summary["distinct_categories"], summary["unknown_endpoint_count"]), (5, 3, 1))
        timeline = summary["timeline"]
        self.assertEqual((timeline["interval_minutes"], timeline["from_ts"], timeline["to_ts"]), (1, START, END))
        self.assertEqual([(row["from_ts"], row["to_ts"], row["count"]) for row in timeline["bins"]], [
            (START, "2026-12-02T16:31:00.000Z", 3),
            ("2026-12-02T16:31:00.000Z", "2026-12-02T16:32:00.000Z", 1),
            ("2026-12-02T16:32:00.000Z", "2026-12-02T16:33:00.000Z", 0),
            ("2026-12-02T16:33:00.000Z", END, 1),
        ])
        self.assertEqual([(row["category"], row["category_label"], row["count"]) for row in summary["categories"]], [
            ("alpha", "Captured Alpha", 2), ("beta", "Captured Beta", 2), ("gamma", None, 1),
        ])
        self.assertEqual([(row["endpoint"], row["endpoint_filter"], row["count"]) for row in summary["known_endpoints"]], [
            ("/a", "alert-first-a", 2), ("/z", "alert-first-z", 2),
        ])
        self.assert_drill_downs(summary)
        with connect_database(self.db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            self.seed(db, "new-trained", endpoint="/z")
            self.seed(db, "new-mock", provider="mock", endpoint="/z")
            pending = self.read_summary(filters)
            self.assertEqual(pending, {**summary, "read_at": pending["read_at"]})
        self.assert_drill_downs(summary)
        pinned = self.read_summary({**filters, "as_of_commit_seq": summary["as_of_commit_seq"]})
        self.assertEqual(pinned, {**summary, "read_at": pinned["read_at"]})
        refreshed = self.read_summary(filters)
        self.assertEqual((refreshed["total_alerts"], refreshed["as_of_commit_seq"]), (6, 9))
        self.assert_drill_downs(refreshed)

    def test_drill_downs_preserve_run_provider_category_and_endpoint_scope(self):
        with connect_database(self.db_path) as db:
            db.executemany(
                "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, provider, bundle_id, state, "
                "created_at, updated_at) VALUES (?, 'simulation', 'fixture', 'ann', 'ann-fixture', ?, 'fixture', "
                "'completed', ?, ?)",
                [("run-trained", "trained", START, START), ("run-mock", "mock", START, START)],
            )
            self.seed(db, "external-selector", provider="mock", run="run-mock", endpoint="/Case?q=Fixture")
            self.seed(db, "mock-unknown", provider="mock", run="run-mock")
            self.seed(db, "trained-known", run="run-trained", endpoint="/Case?q=Fixture")
            self.seed(db, "trained-unknown", run="run-trained")
            self.seed(db, "trained-other", run="run-trained", endpoint="/case?q=Fixture")
            self.seed(db, "trained-other-category", run="run-trained", category="beta")
            self.seed(db, "manual-unknown")

        scope = {"run_id": "run-trained", "category": "alpha", "include_unknown_endpoint": "true"}
        selected = self.read_summary({**scope, "endpoint": "alert-external-selector"})
        self.assertEqual((selected["total_alerts"], selected["unknown_endpoint_count"]), (2, 1))
        self.assertEqual(selected["scope"]["provider"], "trained")
        self.assert_drill_downs(selected)
        bucket, = selected["known_endpoints"]
        self.assertEqual(bucket["endpoint_filter"], "alert-trained-known")
        self.assertEqual(bucket["alert_filter"], {
            **scope, "endpoint": "alert-trained-known", "include_unknown_endpoint": "false",
            "provider": "trained", "as_of_commit_seq": 7,
        })
        row, = self.read(ALERTS, bucket["alert_filter"])["rows"]
        self.assertEqual(row["alert_id"], "alert-trained-known")

        unknown_only = self.read_summary({**scope, "endpoint": "unknown"})
        self.assertEqual((unknown_only["total_alerts"], unknown_only["unknown_endpoint_count"], unknown_only["known_endpoints"]),
                         (1, 1, []))
        self.assert_drill_downs(unknown_only)
        known_only = self.read_summary({**scope, "include_unknown_endpoint": "false"})
        self.assertEqual((known_only["total_alerts"], known_only["unknown_endpoint_filter"]), (2, None))
        self.assert_drill_downs(known_only)

        all_providers = self.read_summary({"provider": "all"})
        self.assertEqual((all_providers["total_alerts"], all_providers["unknown_endpoint_count"]), (7, 4))
        self.assert_drill_downs(all_providers)
        mock = self.read_summary({"run_id": "run-mock"})
        self.assertEqual((mock["scope"]["provider"], mock["total_alerts"]), ("mock", 2))
        self.assert_drill_downs(mock)
        wrong_provider = self.read_summary({"run_id": "run-trained", "provider": "mock"})
        self.assertFalse(wrong_provider["has_saved_traffic"])
        self.assertEqual(wrong_provider["total_alerts"], 0)
        self.assert_drill_downs(wrong_provider)

    def test_empty_bounded_and_open_ranges_keep_population_status(self):
        empty = self.read_summary({})
        self.assertFalse(empty["has_saved_traffic"])
        self.assertEqual(empty["as_of_commit_seq"], 0)
        self.assertEqual(empty["timeline"], {
            "bins": [], "from_ts": None, "to_ts": None, "interval_minutes": None, "zone": "UTC",
        })
        with connect_database(self.db_path) as db:
            self.seed(db, "normal", at="2026-12-02T16:29:00Z", provider="mock", malicious=False)
        scoped = self.read_summary({"from_ts": START, "to_ts": END, "category": "absent"})
        self.assertTrue(scoped["has_saved_traffic"])
        self.assertEqual((scoped["scope"]["provider"], scoped["total_alerts"], scoped["distinct_categories"]), ("mock", 0, 0))
        self.assertEqual([bucket["count"] for bucket in scoped["timeline"]["bins"]], [0, 0, 0, 0])
        self.assert_drill_downs(scoped)
        open_scope = self.read_summary({"from_ts": START, "endpoint": "unknown"})
        self.assertEqual(open_scope["timeline"], {**empty["timeline"], "from_ts": START})
        self.assertTrue(open_scope["has_saved_traffic"])
        self.assertFalse(self.read_summary({"as_of_commit_seq": 0})["has_saved_traffic"])

    def test_open_bounds_cover_submillisecond_and_leap_second_rows(self):
        with connect_database(self.db_path) as db:
            self.seed(db, "first", at="1990-12-31T23:58:59.123456Z")
            self.seed(db, "leap", at="1990-12-31T23:59:60.999999Z")
            self.seed(db, "midnight", at="1991-01-01T00:00:00Z")
        for params, first, last, counts in (
            ({}, "1990-12-31T23:58:59.123Z", "1991-01-01T00:00:00.001Z", [1, 1, 1]),
            ({"to_ts": "1991-01-01T00:00:00Z"}, "1990-12-31T23:58:59.123Z", "1991-01-01T00:00:00.000Z", [1, 1]),
            ({"from_ts": "1990-12-31T15:59:60-08:00"}, "1990-12-31T23:59:60.000Z", "1991-01-01T00:00:00.001Z", [1, 1]),
            ({"as_of_commit_seq": 2}, "1990-12-31T23:58:59.123Z", "1991-01-01T00:00:00.000Z", [1, 1]),
        ):
            with self.subTest(params=params):
                summary = self.read_summary(params)
                timeline = summary["timeline"]
                self.assertEqual((timeline["from_ts"], timeline["to_ts"], timeline["interval_minutes"]), (first, last, 1))
                self.assertEqual([bucket["count"] for bucket in timeline["bins"]], counts)
                self.assert_drill_downs(summary)

    def test_choose_interval_from_actual_epoch_aligned_bin_count(self):
        for start, end, interval, count, first_end, last_start in (
            ("1970-01-01T00:00:00Z", "1970-01-01T02:00:00Z", 1, 120,
             "1970-01-01T00:01:00.000Z", "1970-01-01T01:59:00.000Z"),
            ("1969-12-31T23:59:59Z", "1970-01-01T01:59:59Z", 5, 25,
             "1970-01-01T00:00:00.000Z", "1970-01-01T01:55:00.000Z"),
            ("1970-01-01T00:00:01Z", "1974-08-08T00:00:00Z", 20160, 120,
             "1970-01-15T00:00:00.000Z", "1974-07-25T00:00:00.000Z"),
            ("1969-12-31T23:59:59Z", "1974-08-07T23:59:59Z", 30240, 81,
             "1970-01-01T00:00:00.000Z", "1974-07-18T00:00:00.000Z"),
        ):
            with self.subTest(start=start, end=end):
                summary = self.read_summary({"from_ts": start, "to_ts": end})
                timeline = summary["timeline"]
                bins = timeline["bins"]
                self.assertEqual((timeline["interval_minutes"], len(bins)), (interval, count))
                self.assertEqual((bins[0]["from_ts"], bins[0]["to_ts"], bins[-1]["from_ts"], bins[-1]["to_ts"]),
                                 (start.replace("Z", ".000Z"), first_end, last_start, end.replace("Z", ".000Z")))
                self.assertTrue(all(bucket["count"] == 0 for bucket in bins))

    def test_last_representable_utc_minute_keeps_the_newest_row_in_scope(self):
        with connect_database(self.db_path) as db:
            self.seed(db, "end-of-calendar", at="9999-12-31T23:59:59.999999Z")
        summary = self.read_summary({})
        timeline = summary["timeline"]
        self.assertEqual((timeline["from_ts"], timeline["to_ts"], timeline["interval_minutes"]),
                         ("9999-12-31T23:59:59.999Z", None, 1))
        bucket, = timeline["bins"]
        self.assertIsNone(bucket["to_ts"])
        self.assertNotIn("to_ts", bucket["alert_filter"])
        self.assertEqual(bucket["count"], 1)
        self.assert_drill_downs(summary)

    def test_invalid_filters_and_storage_failure_use_safe_uncached_errors(self):
        with connect_database(self.db_path) as db:
            self.seed(db, "null-endpoint")
        canary = "PRIVATE_SUMMARY_CANARY"
        cases = (
            ({"page": 1}, 422, "INVALID_INPUT"), ({"page_size": 25}, 422, "INVALID_INPUT"),
            ([("category", canary), ("category", canary)], 422, "INVALID_INPUT"),
            ({"endpoint": f"/{canary}"}, 422, "INVALID_INPUT"),
            ({"endpoint": "unknown", "include_unknown_endpoint": "false"}, 422, "INVALID_INPUT"),
            ({"endpoint": "alert-null-endpoint"}, 422, "INVALID_INPUT"),
            ({"from_ts": END, "to_ts": START}, 422, "INVALID_INPUT"),
            ({"as_of_commit_seq": 2}, 422, "INVALID_INPUT"),
            ({"endpoint": canary}, 404, "RECORD_NOT_FOUND"), ({"run_id": canary}, 404, "RECORD_NOT_FOUND"),
        )
        with self.assertLogs("prism.api") as captured:
            for params, status, code in cases:
                with self.subTest(params=params):
                    self.assert_safe_error(params, status, code, canary)
            with connect_database(self.db_path) as db:
                db.execute('ALTER TABLE alerts RENAME TO "PRIVATE_SUMMARY_CANARY"')
            self.assert_safe_error({"category": canary}, 500, "STORAGE_FAILED", canary)
        self.assertNotIn(canary, "\n".join(captured.output))
        self.assertNotIn(str(self.db_path), "\n".join(captured.output))

    def test_unreadable_captured_label_uses_the_storage_error(self):
        canary = "PRIVATE_CORRUPT_LABEL"
        with connect_database(self.db_path) as db:
            self.seed(db, "broken-label")
            db.execute("DROP TRIGGER requests_are_immutable")
            db.execute("UPDATE requests SET class_label = CAST(? AS BLOB)", (canary,))
        with self.assertLogs("prism.api", level="ERROR") as captured:
            self.assert_safe_error({}, 500, "STORAGE_FAILED", canary)
        self.assertNotIn(canary, "\n".join(captured.output))

    def assert_safe_error(self, params, status, code, canary):
        response = self.client.get(SUMMARY, params=params)
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(set(response.json()), {"error"})
        self.assertEqual(set(response.json()["error"]), {"code", "message"})
        self.assertEqual(response.json()["error"]["code"], code)
        self.assertNotIn(canary, response.text)
        self.assertNotIn(str(self.db_path), response.text)
