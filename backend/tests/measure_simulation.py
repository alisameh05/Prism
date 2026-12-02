"""Measure B4 pacing and response latency over local HTTP on a demo laptop."""

from contextlib import contextmanager
from pathlib import Path
import platform
import socket
import sqlite3
from statistics import median
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter, sleep

import httpx
import numpy as np
import uvicorn

from backend.config import load_settings
from backend.main import create_app
from backend.tests.test_bundle_and_readiness import build_valid_bundle, write_valid_sample_pack


SIMULATIONS = "/api/v1/runs/simulation"
SAMPLE_COUNT = 12


@contextmanager
def local_backend(root: Path):
    bundle_dir = root / "bundle"
    manifest = build_valid_bundle(bundle_dir, bias=np.array([0.0, 1.0]))
    samples_dir = root / "samples"
    write_valid_sample_pack(samples_dir, manifest, samples=[
        {
            "sample_id": f"timing-{index}",
            "class_id": "normal" if index % 2 == 0 else "sql_injection",
            "request_text": f"GET /timing/{index} HTTP/1.1\r\nHost: example.test\r\n\r\n",
        }
        for index in range(SAMPLE_COUNT)
    ])

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        settings = load_settings({
            "PRISM_PORT": str(port),
            "PRISM_DB_PATH": str(root / "prism.sqlite3"),
            "PRISM_BUNDLE_DIR": str(bundle_dir),
            "PRISM_SAMPLES_DIR": str(samples_dir),
        })
        server = uvicorn.Server(uvicorn.Config(create_app(settings), log_level="warning", access_log=False))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]})
        thread.start()
        try:
            deadline = perf_counter() + 10
            while not server.started and thread.is_alive() and perf_counter() < deadline:
                sleep(0.01)
            if not server.started:
                raise RuntimeError("Local backend failed to start")
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                yield client
        finally:
            server.should_exit = True
            thread.join()


def start_run(client: httpx.Client, rate: float, purpose: str) -> str:
    response = client.post(SIMULATIONS, json={
        "operation_key": f"timing-{purpose}-{rate:g}".replace(".", "_"),
        "model_id": "logistic_regression",
        "expected_model_version": "lr-fixture-1",
        "expected_source": "trained",
        "requests_per_second": rate,
    })
    response.raise_for_status()
    snapshot = response.json()
    if response.status_code != 201 or snapshot["effective_requests_per_second"] != rate:
        raise RuntimeError("Unexpected admission or effective rate")
    return f"{SIMULATIONS}/{snapshot['run_id']}"


def measure(client: httpx.Client, rate: float) -> None:
    read_ms: list[float] = []
    control_ms: list[float] = []

    def timed(method, route, timings, **kwargs):
        began = perf_counter()
        response = client.request(method, route, **kwargs)
        timings.append((perf_counter() - began) * 1000)
        response.raise_for_status()
        return response.json()

    def wait_for(predicate):
        deadline = perf_counter() + 60
        while perf_counter() < deadline:
            snapshot = timed("GET", run_url, read_ms)
            if predicate(snapshot):
                return snapshot
            if snapshot["state"] in {"failed", "interrupted"}:
                raise RuntimeError("Simulation ended before the expected outcome")
            sleep(0.02)
        raise RuntimeError("Timed out waiting for simulation progress")

    run_url = start_run(client, rate, "pace")
    first = wait_for(lambda snapshot: snapshot["saved_count"] > 0)
    first_seen = perf_counter()
    last = wait_for(lambda snapshot: snapshot["state"] == "completed")
    elapsed = perf_counter() - first_seen
    if last["saved_count"] != SAMPLE_COUNT or last["failed_count"]:
        raise RuntimeError("Pacing run did not save the full sample pack")
    observed = (last["saved_count"] - first["saved_count"]) / elapsed

    run_url = start_run(client, rate, "controls")
    wait_for(lambda snapshot: snapshot["state"] == "running")
    timed("GET", f"{SIMULATIONS}/current", read_ms)
    timed("GET", "/api/v1/readiness", read_ms)
    timed("PATCH", run_url, control_ms, json={"action": "pause"})
    wait_for(lambda snapshot: snapshot["state"] == "paused")
    timed("PATCH", run_url, control_ms, json={"action": "set_speed", "requests_per_second": rate})
    timed("PATCH", run_url, control_ms, json={"action": "resume"})
    timed("PATCH", run_url, control_ms, json={"action": "stop"})
    wait_for(lambda snapshot: snapshot["state"] == "stopped")

    print(f"{rate:.1f} configured | {observed:.3f} observed req/s | "
          f"{len(read_ms)} reads, median/max {median(read_ms):.1f}/{max(read_ms):.1f} ms | "
          f"{len(control_ms)} controls, median/max {median(control_ms):.1f}/{max(control_ms):.1f} ms")


if __name__ == "__main__":
    print(f"{platform.platform()} | Python {platform.python_version()} | "
          f"SQLite {sqlite3.sqlite_version} | {SAMPLE_COUNT} inert samples per pacing run")
    with TemporaryDirectory(prefix="prism-b4-timing-") as directory, local_backend(Path(directory)) as api:
        for setting in (0.5, 2.0, 10.0):
            measure(api, setting)
