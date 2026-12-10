from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from backend.config import PROJECT_ROOT, load_settings


DEMO_CLI = PROJECT_ROOT / "release" / "demo.py"
DEMO_CONFIG = PROJECT_ROOT / "release" / "demo-config.json"


class TestReleaseDemoConfiguration(unittest.TestCase):
    def _run_cli(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        run_env = os.environ.copy() if env is None else env.copy()
        return subprocess.run(
            [sys.executable, str(DEMO_CLI), *args],
            cwd=PROJECT_ROOT,
            env=run_env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_locked_demo_config_standardizes_api_and_dashboard_environment(self):
        polluted_env = os.environ.copy()
        polluted_env.update({
            "PRISM_HOST": "0.0.0.0",
            "PRISM_PORT": "9999",
            "PRISM_ALLOWED_ORIGIN": "http://localhost:4000",
            "PRISM_BACKEND_URL": "http://127.0.0.1:9999",
            "PRISM_ALLOW_MOCKS": "true",
            "PRISM_DB_PATH": str(PROJECT_ROOT / "data" / "prism.sqlite3"),
            "PRISM_BUNDLE_DIR": str(PROJECT_ROOT / "artifacts" / "bundle_v1"),
            "PRISM_SAMPLES_DIR": str(PROJECT_ROOT / "artifacts" / "samples"),
            "NEXT_TELEMETRY_DISABLED": "0",
            "PORT": "4000",
        })

        result = self._run_cli("show-env", "--target", "all", "--format", "json", env=polluted_env)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)

        api_env = payload["api"]["env"]
        web_env = payload["web"]["env"]
        self.assertEqual(api_env["PRISM_HOST"], "127.0.0.1")
        self.assertEqual(api_env["PRISM_PORT"], "8000")
        self.assertEqual(api_env["PRISM_ALLOWED_ORIGIN"], "http://127.0.0.1:3000")
        self.assertEqual(api_env["PRISM_ALLOW_MOCKS"], "false")
        self.assertEqual(api_env["OPENBLAS_NUM_THREADS"], "1")
        self.assertEqual(
            Path(api_env["PRISM_INSTALL_DIR"]).resolve(),
            (PROJECT_ROOT / "ML" / "runs" / "m7-200-wamm-install").resolve(),
        )
        self.assertEqual(
            Path(api_env["PRISM_DB_PATH"]).resolve(),
            (PROJECT_ROOT / "demo" / "prism-demo.sqlite3").resolve(),
        )
        self.assertNotIn("PRISM_BUNDLE_DIR", api_env)
        self.assertNotIn("PRISM_SAMPLES_DIR", api_env)
        self.assertIn("PRISM_BUNDLE_DIR", payload["api"]["unset"])
        self.assertIn("PRISM_SAMPLES_DIR", payload["api"]["unset"])

        self.assertEqual(web_env["NEXT_TELEMETRY_DISABLED"], "1")
        self.assertEqual(web_env["PRISM_ALLOWED_ORIGIN"], "http://127.0.0.1:3000")
        self.assertEqual(web_env["PRISM_BACKEND_URL"], "http://127.0.0.1:8000")
        self.assertEqual(web_env["PORT"], "3000")

        # Verify backend settings loader accepts the standardized environment without separate bundle/sample paths
        if (PROJECT_ROOT / "ML" / "runs" / "m7-200-wamm-install" / "current").exists():
            settings = load_settings(api_env)
            self.assertEqual(settings.host, "127.0.0.1")
            self.assertEqual(settings.port, 8000)
            self.assertEqual(settings.allowed_origin, "http://127.0.0.1:3000")
            self.assertFalse(settings.allow_mocks)
            self.assertEqual(settings.db_path.resolve(), (PROJECT_ROOT / "demo" / "prism-demo.sqlite3").resolve())

    def test_rejects_non_loopback_mocks_telemetry_and_dev_or_test_db_locations(self):
        base = json.loads(DEMO_CONFIG.read_text(encoding="utf-8"))
        bad_cases = [
            ("non-loopback api", lambda c: c["api"].__setitem__("host", "0.0.0.0")),
            ("non-loopback dashboard", lambda c: c["dashboard"].__setitem__("host", "192.168.1.10")),
            ("enabled mocks", lambda c: c.__setitem__("allow_mocks", True)),
            ("enabled telemetry", lambda c: c.__setitem__("next_telemetry_disabled", "0")),
            ("dev data db", lambda c: c.__setitem__("db_path", "data/prism.sqlite3")),
            ("temp db", lambda c: c.__setitem__("db_path", str(Path(tempfile.gettempdir()) / "prism.sqlite3"))),
            ("backend tests db", lambda c: c.__setitem__("db_path", "backend/tests/prism.sqlite3")),
        ]
        with tempfile.TemporaryDirectory() as directory:
            for label, mutate in bad_cases:
                with self.subTest(label=label):
                    cfg = json.loads(json.dumps(base))
                    mutate(cfg)
                    cfg_path = Path(directory) / "bad.json"
                    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
                    res = self._run_cli("--config", str(cfg_path), "show-env")
                    self.assertEqual(res.returncode, 2, f"{label}: {res.stdout}\n{res.stderr}")

    def test_require_install_rejects_missing_installation_root(self):
        base = json.loads(DEMO_CONFIG.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as directory:
            base["install_dir"] = str(Path(directory) / "missing-install")
            cfg_path = Path(directory) / "missing-install.json"
            cfg_path.write_text(json.dumps(base), encoding="utf-8")
            res = self._run_cli("--config", str(cfg_path), "show-env", "--require-install")
            self.assertEqual(res.returncode, 2)
            self.assertIn("installation", res.stderr.lower())


if __name__ == "__main__":
    unittest.main()
