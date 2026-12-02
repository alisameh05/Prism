from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from queue import Queue
import tempfile
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import live_storage, storage
from backend.config import load_settings
from backend.main import create_app
from backend.services import simulation
from backend.storage import connect_database
from backend.tests.test_bundle_and_readiness import build_valid_bundle, write_valid_sample_pack


LIVE = "/api/v1/traffic/live"
SIMULATIONS = "/api/v1/runs/simulation"
TIME = "2026-12-02T16:30:00.000Z"


class TestLiveStreamApi(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = load_settings({
            "PRISM_DB_PATH": str(root / "prism.sqlite3"),
            "PRISM_BUNDLE_DIR": str(root / "bundle"),
            "PRISM_SAMPLES_DIR": str(root / "samples"),
        })
        self.client_scope = self.enterContext(ExitStack())
        self.open_client()

    def open_client(self):
        self.client_scope.close()
        self.client = self.client_scope.enter_context(
            TestClient(create_app(self.settings), base_url="http://127.0.0.1:8000"),
        )

    def read_live(self, **query):
        response = self.client.get(LIVE, params=query)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def test_no_simulation_has_an_empty_stream_without_run_context(self):
        self.assertEqual(self.read_live(), {
            "run_id": None, "state": None, "model_id": None, "model_version": None, "source": None,
            "bundle_id": None, "rows": [], "next_commit_seq": 0, "waiting_count": 0, "has_more": False,
        })

    def seed_run(self, db, run_id, *, mode="simulation", state="completed", created_at=TIME):
        db.execute(
            "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, provider, bundle_id, "
            "state, created_at, updated_at) VALUES (?, ?, 'test-pack', 'ann', 'ann-original', "
            "'trained', 'original-bundle', ?, ?, ?)",
            (run_id, mode, state, created_at, created_at),
        )

    def seed_row(self, db, request_id, run_id=None, *, mode="simulation", analyzed_at=TIME):
        db.execute(
            "INSERT INTO requests (request_id, analyzed_at, mode, model_id, model_revision, provider, "
            "classification, class_id, confidence, inference_time_ms, request_text, parsed_metadata, run_id) "
            "VALUES (?, ?, ?, 'ann', 'ann-original', 'trained', 'normal', 'normal', 0.8, 1.2, "
            "'private fixture', '{\"method\":\"GET\",\"endpoint\":\"/fixture\"}', ?)",
            (request_id, analyzed_at, mode, run_id),
        )

    def test_bootstrap_watermark_covers_hidden_rows_and_catch_up_delivers_late_commits_once(self):
        with connect_database(self.settings.db_path) as writer:
            self.seed_run(writer, "simulation-a")
            self.seed_run(writer, "simulation-b", created_at="2026-12-02T16:31:00.000Z")
            self.seed_run(writer, "bulk", mode="bulk", created_at="2026-12-02T16:32:00.000Z")
            self.seed_row(writer, "tie-first", "simulation-a", analyzed_at="2026-12-02T18:30:00+02:00")
            self.seed_row(writer, "tie-last", "simulation-a")
            self.seed_row(writer, "bootstrap-hidden", "simulation-a", analyzed_at="2026-12-02T15:30:00Z")

        bootstrap = self.read_live(run_id="simulation-a", limit=2)
        self.assertEqual([row["request_id"] for row in bootstrap["rows"]], ["tie-last", "tie-first"])
        self.assertEqual([row["commit_seq"] for row in bootstrap["rows"]], [2, 1])
        self.assertEqual(bootstrap["next_commit_seq"], 3)
        history = self.client.post("/api/v1/requests/query", json={"run_id": "simulation-a"}).json()
        self.assertEqual([{key: value for key, value in row.items() if key != "commit_seq"}
                          for row in bootstrap["rows"]], history["rows"][:2])
        # Changing the scan order must leave equal analyzed times in descending commit order.
        with connect_database(self.settings.db_path) as writer:
            writer.execute("DROP INDEX requests_run_commit_idx")
            writer.execute("CREATE INDEX fixture_ascending_run_commit_idx ON requests(run_id, commit_cursor ASC)")
        self.assertEqual(self.read_live(run_id="simulation-a", limit=2), bootstrap)

        query = {"run_id": "simulation-a", "after_commit_seq": bootstrap["next_commit_seq"], "limit": 1}
        with connect_database(self.settings.db_path) as writer:
            self.seed_row(writer, "unrelated-manual", mode="manual")
            self.seed_row(writer, "late-one", "simulation-a", analyzed_at="2026-12-02T14:30:00Z")
            self.seed_row(writer, "unrelated-bulk", "bulk", mode="bulk")
            self.seed_row(writer, "unrelated-simulation", "simulation-b")
            self.seed_row(writer, "late-two", "simulation-a", analyzed_at="2026-12-02T13:30:00Z")
            self.seed_row(writer, "late-three", "simulation-a")

        paused = self.read_live(**query, count_only=True)
        self.assertEqual(paused, {**bootstrap, "rows": [], "waiting_count": 3, "has_more": True})
        self.assertEqual(self.read_live(**query, count_only=True), paused)

        delivered = []
        for count in (3, 2, 1):
            page = self.read_live(**query, count_only=False)
            row, = page["rows"]
            delivered.append((row["request_id"], row["commit_seq"]))
            self.assertEqual(page["next_commit_seq"], row["commit_seq"])
            self.assertEqual((page["waiting_count"], page["has_more"]), (count, count > 1))
            query["after_commit_seq"] = page["next_commit_seq"]
        self.assertEqual(delivered, [("late-one", 5), ("late-two", 8), ("late-three", 9)])
        exhausted = {**bootstrap, "rows": [], "next_commit_seq": 9}
        self.assertEqual(self.read_live(**query), exhausted)
        self.assertEqual(self.read_live(**query, count_only=True), exhausted)

        other = self.read_live()
        self.assertEqual(other["run_id"], "simulation-b")
        self.assertEqual(other["next_commit_seq"], 7)
        self.assertEqual([row["request_id"] for row in other["rows"]], ["unrelated-simulation"])
        self.assertEqual(self.read_live(run_id="simulation-b", after_commit_seq=0)["rows"], other["rows"])

    def test_active_simulation_keeps_committing_during_display_pause_and_hides_rolled_back_rows(self):
        manifest = build_valid_bundle(self.settings.bundle_dir)
        endpoints = ("/first", "/late", "/roll-back")
        write_valid_sample_pack(self.settings.samples_dir, manifest, samples=[
            {
                "sample_id": f"sample-{index}", "request_text": f"GET {endpoint} HTTP/1.1",
                "class_id": "sql_injection" if index == 1 else "normal",
            }
            for index, endpoint in enumerate(endpoints)
        ])
        # An active simulation takes precedence over even a terminal run with a newer creation time.
        with connect_database(self.settings.db_path) as writer:
            self.seed_run(writer, "old-run", created_at="2026-12-03T00:00:00.000Z")
            writer.execute("""
                CREATE TRIGGER hold_simulation_write AFTER INSERT ON requests WHEN NEW.mode = 'simulation'
                BEGIN
                    SELECT hold_write(NEW.request_id, NEW.commit_cursor);
                    SELECT CASE WHEN instr(NEW.request_text, '/roll-back') > 0
                        THEN RAISE(ABORT, 'private rollback detail') END;
                END
            """)
        self.open_client()

        arrived: Queue[tuple[str, int]] = Queue()
        release: Queue[None] = Queue()
        analyzed_at = TIME

        def hold_write(request_id: str, cursor: int) -> None:
            arrived.put((request_id, cursor))
            release.get(timeout=5)

        def connect_with_barrier(path, *, read_only=False):
            connection = connect_database(path, read_only=read_only)
            if not read_only:
                connection.create_function("hold_write", 2, hold_write)
            return connection

        with (patch.object(storage, "connect_database", connect_with_barrier),
              patch.object(simulation, "_timestamp", lambda: analyzed_at),
              self.assertLogs("prism.simulation", level="ERROR") as logs):
            try:
                started = self.client.post(SIMULATIONS, json={
                    "operation_key": "live-stream-demo", "model_id": "logistic_regression",
                    "expected_model_version": "lr-fixture-1", "expected_source": "trained", "requests_per_second": 10,
                })
                self.assertEqual(started.status_code, 201, started.text)
                run = started.json()
                run_id = run["run_id"]
                first_id, first_seq = arrived.get(timeout=5)
                initial = self.read_live()
                self.assertEqual(initial, {
                    **{key: run[key] for key in ("run_id", "model_id", "model_version", "source", "bundle_id")},
                    "state": "running", "rows": [], "next_commit_seq": 0, "waiting_count": 0, "has_more": False,
                })
                pause = {"run_id": run_id, "after_commit_seq": 0, "count_only": True}
                self.assertEqual(self.read_live(**pause), initial)

                analyzed_at = "2026-12-02T15:30:00.000Z"
                release.put(None)
                late_id, late_seq = arrived.get(timeout=5)
                self.assertEqual(self.read_live(**pause), {**initial, "waiting_count": 1, "has_more": True})
                first, = self.read_live()["rows"]
                self.assertEqual((first["request_id"], first["commit_seq"], first["analyzed_at"]),
                                 (first_id, first_seq, TIME))

                release.put(None)
                rejected_id, rejected_seq = arrived.get(timeout=5)
                self.assertEqual(self.read_live(**pause), {**initial, "waiting_count": 2, "has_more": True})
                self.assertEqual(self.read_live(**pause)["waiting_count"], 2)
                self.assert_error(self.client.get(LIVE, params={"run_id": run_id, "after_commit_seq": rejected_seq}),
                                  422, "INVALID_INPUT")

                release.put(None)
                finished = self.wait_for_completion(run_id)
                self.assertEqual((finished["saved_count"], finished["storage_failed_count"]), (2, 1))
            finally:
                for _ in endpoints:
                    release.put(None)

        replay = self.read_live(run_id=run_id, after_commit_seq=first_seq)
        late, = replay["rows"]
        self.assertEqual((late["request_id"], late["commit_seq"], late["analyzed_at"]),
                         (late_id, late_seq, analyzed_at))
        self.assertLess(late["analyzed_at"], first["analyzed_at"])
        self.assertEqual(replay["state"], "completed")
        self.assertEqual([row["request_id"] for row in self.read_live(run_id=run_id)["rows"]], [first_id, late_id])
        self.assertNotIn(rejected_id, {first_id, late_id})
        self.assert_error(self.client.get(LIVE, params={"run_id": run_id, "after_commit_seq": rejected_seq}),
                          422, "INVALID_INPUT")
        self.assertNotIn("private rollback detail", "\n".join(logs.output))

    def test_scope_count_and_batch_stay_consistent_if_a_writer_commits_mid_read(self):
        with connect_database(self.settings.db_path) as writer:
            self.seed_run(writer, "simulation")
            self.seed_row(writer, "already-visible", "simulation")

        batch_started = Event()
        committed = Event()

        def hold_batch(statement: str) -> None:
            if "ORDER BY request.commit_cursor ASC" in statement:
                batch_started.set()
                committed.wait(timeout=5)

        def connect_with_barrier(path, *, read_only=False):
            connection = connect_database(path, read_only=read_only)
            connection.set_trace_callback(hold_batch)
            return connection

        query = {"run_id": "simulation", "after_commit_seq": 0}
        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(live_storage, "connect_database", connect_with_barrier):
            pending = pool.submit(self.read_live, **query)
            try:
                self.assertTrue(batch_started.wait(timeout=5))
                with connect_database(self.settings.db_path) as writer:
                    self.seed_row(writer, "committed-mid-read", "simulation")
            finally:
                committed.set()
            page = pending.result(timeout=5)

        self.assertEqual([row["request_id"] for row in page["rows"]], ["already-visible"])
        self.assertEqual((page["waiting_count"], page["next_commit_seq"], page["has_more"]), (1, 1, False))
        next_page = self.read_live(run_id="simulation", after_commit_seq=page["next_commit_seq"])
        self.assertEqual([row["request_id"] for row in next_page["rows"]], ["committed-mid-read"])

    def test_saved_rows_and_captured_identity_survive_restart_of_a_nonterminal_run(self):
        with connect_database(self.settings.db_path) as writer:
            self.seed_run(writer, "in-progress", state="paused")
            self.seed_row(writer, "preserved", "in-progress")

        before = self.read_live()
        self.assertEqual((before["run_id"], before["state"], before["next_commit_seq"]), ("in-progress", "paused", 1))
        self.assertEqual((before["model_id"], before["model_version"], before["source"], before["bundle_id"]),
                         ("ann", "ann-original", "trained", "original-bundle"))
        self.open_client()

        after = self.read_live(run_id="in-progress", after_commit_seq=0)
        self.assertEqual(after, {**before, "state": "interrupted", "waiting_count": 1})
        self.assertEqual(self.read_live(), {**after, "waiting_count": 0})

    def test_batch_defaults_to_50_and_accepts_100(self):
        with connect_database(self.settings.db_path) as writer:
            self.seed_run(writer, "long-run")
            for number in range(101):
                self.seed_row(writer, f"request-{number}", "long-run")

        bootstrap = self.read_live()
        self.assertEqual(len(bootstrap["rows"]), 50)
        self.assertEqual(bootstrap["next_commit_seq"], 101)
        defaults = self.read_live(run_id="long-run", after_commit_seq=0)
        self.assertEqual((len(defaults["rows"]), defaults["next_commit_seq"], defaults["waiting_count"]), (50, 50, 101))
        maximum = self.read_live(run_id="long-run", after_commit_seq=0, limit=100)
        self.assertEqual((len(maximum["rows"]), maximum["next_commit_seq"], maximum["has_more"]), (100, 100, True))

    def test_invalid_limits_cursors_and_scopes_use_safe_errors(self):
        with connect_database(self.settings.db_path) as writer:
            self.seed_run(writer, "simulation")
            self.seed_run(writer, "other-run")
            self.seed_run(writer, "bulk", mode="bulk")
            self.seed_row(writer, "own-row", "simulation")
            self.seed_row(writer, "other-row", "other-run")

        canary = "PRIVATE_QUERY_CANARY"
        for query in (
            [("after_commit_seq", 0)], [("count_only", "true")], [("run_id", "simulation"), ("count_only", "true")],
            [("limit", 0)], [("limit", -1)], [("limit", 101)], [("limit", "1.0")], [("limit", "")],
            [("limit", canary)], [("limit", "9" * 5000)], [("limit", "１")], [("extra", canary)],
            [("count_only", "yes")], [("run_id", "")], [("run_id", f"/{canary}")],
            [("run_id", "simulation"), ("after_commit_seq", 0), ("after_commit_seq", 1)],
            [("run_id", "simulation"), ("limit", 1), ("limit", 1)],
        ):
            with self.subTest(query=repr(query)[:100]):
                result = self.client.get(LIVE, params=query)
                self.assert_error(result, 422, "INVALID_INPUT")
                self.assertNotIn(canary, result.text)

        for cursor in (-1, "", "1.0", " 1", "１", 2, 3, 2**63, canary):
            with self.subTest(cursor=cursor):
                result = self.client.get(LIVE, params={"run_id": "simulation", "after_commit_seq": cursor})
                self.assert_error(result, 422, "INVALID_INPUT")
                self.assertNotIn(canary, result.text)

        for run_id in (canary, "bulk"):
            for cursor in ({}, {"after_commit_seq": 0, "count_only": True}):
                response = self.client.get(LIVE, params={"run_id": run_id, **cursor})
                self.assert_error(response, 404, "RECORD_NOT_FOUND")
                self.assertNotIn(run_id, response.text)

    def test_storage_errors_are_safe_and_uncacheable(self):
        with connect_database(self.settings.db_path) as writer:
            self.seed_run(writer, "simulation")
            self.seed_row(writer, "private-row", "simulation")
            writer.execute("ALTER TABLE requests RENAME TO private_table")
        with self.assertLogs("prism.api", level="ERROR") as logs:
            result = self.client.get(LIVE, params={"run_id": "simulation", "after_commit_seq": 0})
        self.assert_error(result, 500, "STORAGE_FAILED")
        for detail in ("private-row", "private_table", "no such table", str(self.settings.db_path)):
            self.assertNotIn(detail, result.text)
            self.assertNotIn(detail, "\n".join(logs.output))

    def wait_for_completion(self, run_id):
        deadline = monotonic() + 5
        while True:
            response = self.client.get(f"{SIMULATIONS}/{run_id}")
            self.assertEqual(response.status_code, 200, response.text)
            status = response.json()
            if status["state"] == "completed":
                return status
            self.assertEqual(status["state"], "running")
            self.assertLess(monotonic(), deadline, "Simulation did not finish")
            sleep(0.01)

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(set(response.json()), {"error"})
        self.assertEqual(set(response.json()["error"]), {"code", "message"})
        self.assertEqual(response.json()["error"]["code"], code)
