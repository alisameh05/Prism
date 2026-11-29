from __future__ import annotations

import logging
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest

from fastapi import HTTPException, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict

from backend.config import Settings, load_settings
from backend.main import create_app


class StrictMutation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str


@contextmanager
def make_client(settings: Settings | None = None):
    temporary_directory = tempfile.TemporaryDirectory() if settings is None else None
    configured = settings or Settings(db_path=Path(temporary_directory.name) / "prism.sqlite3")
    app = create_app(configured)

    @app.get("/api/v1/test-success")
    async def success():
        return {"ok": True}

    @app.post("/api/v1/test-mutation")
    async def mutation(body: StrictMutation):
        return {"value": body.value}

    @app.post("/api/v1/test-failure")
    async def failure(request: Request):
        raw = await request.body()
        raise RuntimeError(raw.decode() + " C:\\private\\prism.sqlite3")

    @app.get("/api/v1/test-http-error")
    async def http_error():
        raise HTTPException(status_code=409, detail="INERT_REQUEST_MARKER")

    base_host = f"[{configured.host}]" if ":" in configured.host else configured.host
    with TestClient(
        app,
        base_url=f"http://{base_host}:{configured.port}",
        raise_server_exceptions=False,
    ) as client:
        yield client
    if temporary_directory is not None:
        temporary_directory.cleanup()


class TestApiBoundary(unittest.TestCase):
    def test_settings_read_all_environment_values_and_safe_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp_path = Path(directory)
            values = {
                "PRISM_HOST": "127.0.0.1",
                "PRISM_PORT": "8123",
                "PRISM_ALLOWED_ORIGIN": "http://localhost:3000",
                "PRISM_DB_PATH": str(tmp_path / "db.sqlite3"),
                "PRISM_BUNDLE_DIR": str(tmp_path / "bundle"),
                "PRISM_SAMPLES_DIR": str(tmp_path / "samples"),
                "PRISM_ALLOW_MOCKS": "true",
            }
            settings = load_settings(values)
            self.assertEqual((settings.host, settings.port, settings.allowed_origin), (
                "127.0.0.1", 8123, "http://localhost:3000"
            ))
            self.assertEqual(settings.db_path, tmp_path / "db.sqlite3")
            self.assertEqual(settings.bundle_dir, tmp_path / "bundle")
            self.assertEqual(settings.samples_dir, tmp_path / "samples")
            self.assertTrue(settings.allow_mocks)
            defaults = load_settings({})
            self.assertEqual((defaults.host, defaults.port, defaults.allowed_origin, defaults.allow_mocks), (
                "127.0.0.1", 8000, "http://127.0.0.1:3000", False
            ))


    def test_settings_reject_non_loopback_listener(self):
        try:
            load_settings({"PRISM_HOST": "0.0.0.0"})
        except ValueError as error:
            self.assertIn("loopback", str(error))
        else:
            raise AssertionError("non-loopback listener should be rejected")


    def test_service_app_starts_without_model_or_sample_artifacts(self):
        with make_client() as client:
            response = client.get("/api/v1/not-installed-yet")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "RECORD_NOT_FOUND")
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_http_errors_keep_the_v1_error_envelope(self):
        with make_client() as client:
            response = client.get("/api/v1/test-http-error")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {
            "error": {
                "code": "HTTP_ERROR",
                "message": "The request could not be completed.",
            }
        })
        self.assertNotIn("INERT_REQUEST_MARKER", response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")


    def test_versioned_success_is_uncached_and_wrong_host_is_rejected(self):
        with make_client() as client:
            success = client.get("/api/v1/test-success")
            rejected = client.get("/api/v1/test-success", headers={"host": "example.test:8000"})
            unexpected_loopback = client.get(
                "/api/v1/test-success", headers={"host": "127.0.0.2:8000"}
            )
            unexpected_port = client.get(
                "/api/v1/test-success", headers={"host": "127.0.0.1:8001"}
            )
        self.assertEqual(success.status_code, 200)
        self.assertEqual(success.headers["cache-control"], "no-store")
        self.assertEqual(rejected.status_code, 400)
        self.assertEqual(rejected.json(), {
            "error": {"code": "INVALID_HOST", "message": "Host header is not allowed."}
        })
        self.assertEqual(rejected.headers["cache-control"], "no-store")
        self.assertEqual(unexpected_loopback.status_code, 400)
        self.assertEqual(unexpected_port.status_code, 400)


    def test_malformed_host_port_is_rejected(self):
        with make_client() as client:
            rejected = client.get("/api/v1/test-success", headers={"host": "localhost:invalid"})
        self.assertEqual(rejected.status_code, 400)
        self.assertEqual(rejected.json()["error"]["code"], "INVALID_HOST")


    def test_origin_guard_precedes_json_and_schema_validation(self):
        with make_client() as client:
            rejected = client.post(
                "/api/v1/test-mutation",
                content=b"{not valid json INERT_RAW_REQUEST",
                headers={"content-type": "application/json", "origin": "https://evil.test"},
            )
        self.assertEqual(rejected.status_code, 403)
        self.assertEqual(rejected.json()["error"]["code"], "ORIGIN_FORBIDDEN")
        self.assertNotIn("INERT_RAW_REQUEST", rejected.text)
        self.assertEqual(rejected.headers["cache-control"], "no-store")


    def test_allowed_origin_success_and_absent_origin_are_accepted(self):
        with make_client() as client:
            allowed = client.post(
                "/api/v1/test-mutation",
                json={"value": "safe"},
                headers={"origin": "http://127.0.0.1:3000"},
            )
            no_origin = client.post("/api/v1/test-mutation", json={"value": "safe"})
        self.assertEqual(allowed.status_code, no_origin.status_code)
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.headers["cache-control"], "no-store")


    def test_malformed_json_and_invalid_or_extra_input_use_safe_api_errors(self):
        captured = []
        class Capture(logging.Handler):
            def emit(self, record):
                captured.append(self.format(record))

        logger = logging.getLogger("prism.api")
        handler = Capture()
        logger.addHandler(handler)
        markers = ["INERT_REQUEST_MARKER", "INERT_CSV_MARKER", "C:\\private\\prism.sqlite3"]
        try:
            with make_client() as client:
                malformed = client.post(
                    "/api/v1/test-mutation",
                    content=("{ malformed " + markers[0]).encode(),
                    headers={"content-type": "application/json"},
                )
                invalid = client.post(
                    "/api/v1/test-mutation",
                    json={"csv_contents": markers[1], "local_path": markers[2]},
                )
        finally:
            logger.removeHandler(handler)
        self.assertEqual(malformed.status_code, 400)
        self.assertEqual(malformed.json()["error"]["code"], "INVALID_JSON")
        self.assertNotIn(markers[0], malformed.text)
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(invalid.json()["error"]["code"], "INVALID_INPUT")
        self.assertTrue(all(marker not in invalid.text for marker in markers[1:]))
        self.assertEqual(malformed.headers["cache-control"], "no-store")
        self.assertEqual(invalid.headers["cache-control"], "no-store")
        logs = "\n".join(captured)
        self.assertTrue(all(marker not in logs for marker in markers))
        self.assertIn("Invalid API request", logs)


    def test_unexpected_exception_is_safe_in_response_and_operational_logs(self):
        captured = []
        class Capture(logging.Handler):
            def emit(self, record):
                captured.append(self.format(record))
        logger = logging.getLogger("prism.api")
        handler = Capture()
        logger.addHandler(handler)
        logger.setLevel(logging.ERROR)
        markers = ["INERT_REQUEST_MARKER", "INERT_CSV_MARKER", "C:\\private\\prism.sqlite3"]
        try:
            with make_client() as client:
                response = client.post(
                    "/api/v1/test-failure",
                    content=markers[0] + " " + markers[1],
                    headers={"content-type": "text/plain"},
                )
        finally:
            logger.removeHandler(handler)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), {
            "error": {"code": "INTERNAL_ERROR", "message": "The request could not be completed."}
        })
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertTrue(all(marker not in response.text for marker in markers))
        logs = "\n".join(captured)
        self.assertTrue(all(marker not in logs for marker in markers))
        self.assertIn("Unhandled API request failure", logs)


if __name__ == "__main__":
    unittest.main()
