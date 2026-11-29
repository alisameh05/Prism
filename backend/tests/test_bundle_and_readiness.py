from __future__ import annotations

from contextlib import contextmanager
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

import numpy as np
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.storage import connect_database, initialize_database
from core.features import FEATURE_NAMES, Preprocessor


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_valid_lr_bundle(
    bundle_dir: Path,
    *,
    model_version: str = "lr-fixture-1",
    bundle_id: str = "bundle-fixture-1",
    weights: np.ndarray | None = None,
    bias: np.ndarray | None = None,
) -> dict[str, object]:
    bundle_dir.mkdir(parents=True, exist_ok=True)
    preprocessor = Preprocessor.fit(
        [
            "GET /health HTTP/1.1\r\nHost: example.test\r\n\r\n",
            "POST /login?user=admin' OR '1'='1 HTTP/1.1\r\nHost: example.test\r\n\r\na=1",
        ]
    )
    pre_bytes = json.dumps(preprocessor.to_dict()).encode("utf-8")
    (bundle_dir / "preprocessor.json").write_bytes(pre_bytes)

    labels_payload = {
        "label_schema_version": 1,
        "classes": [
            {
                "index": 0,
                "class_id": "normal",
                "display_label": "Normal",
                "source_labels": ["Normal"],
            },
            {
                "index": 1,
                "class_id": "sql_injection",
                "display_label": "SQL Injection",
                "source_labels": ["SQL Injection"],
            },
        ],
    }
    labels_bytes = json.dumps(labels_payload).encode("utf-8")
    (bundle_dir / "labels.json").write_bytes(labels_bytes)

    feature_count = len(FEATURE_NAMES)
    class_count = len(labels_payload["classes"])
    lr_weights = weights if weights is not None else np.zeros((feature_count, class_count), dtype=np.float64)
    lr_bias = bias if bias is not None else np.array([1.0, 0.0], dtype=np.float64)
    lr_path = bundle_dir / "logistic_regression.npz"
    np.savez(lr_path, weights=lr_weights, bias=lr_bias)
    lr_bytes = lr_path.read_bytes()

    manifest: dict[str, object] = {
        "bundle_schema_version": 1,
        "bundle_id": bundle_id,
        "feature_schema_version": 1,
        "label_schema_version": 1,
        "dataset_revision": "fixture-ds-1",
        "split_ids": {
            "train": "split-train-1",
            "validation": "split-val-1",
            "test": "split-test-1",
        },
        "shared": {
            "preprocessor": {"path": "preprocessor.json", "sha256": sha256_bytes(pre_bytes)},
            "labels": {"path": "labels.json", "sha256": sha256_bytes(labels_bytes)},
        },
        "models": {
            "logistic_regression": {
                "model_version": model_version,
                "path": "logistic_regression.npz",
                "sha256": sha256_bytes(lr_bytes),
            }
        },
    }
    (bundle_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


def _rewrite_manifest_with_lr_bytes(bundle_dir: Path, lr_bytes: bytes, *, model_version: str = "lr-fixture-1") -> None:
    lr_path = bundle_dir / "logistic_regression.npz"
    lr_path.write_bytes(lr_bytes)
    manifest_path = bundle_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["models"]["logistic_regression"] = {
        "model_version": model_version,
        "path": "logistic_regression.npz",
        "sha256": sha256_bytes(lr_bytes),
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


@contextmanager
def make_client(bundle_dir: Path, db_path: Path | None = None):
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        settings = Settings(
            db_path=db_path or (tmp_path / "prism.sqlite3"),
            bundle_dir=bundle_dir,
            samples_dir=tmp_path / "samples",
        )
        app = create_app(settings)
        with TestClient(
            app,
            base_url=f"http://{settings.host}:{settings.port}",
            raise_server_exceptions=False,
        ) as client:
            yield client


class TestBundleAndReadiness(unittest.TestCase):
    def test_valid_lr_bundle_serves_discovery_and_readiness_with_no_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_lr_bundle(bundle_dir, model_version="lr-fixture-1")

            with make_client(bundle_dir) as client:
                models_res = client.get("/api/v1/models")
                readiness_res = client.get("/api/v1/readiness")

            self.assertEqual(models_res.status_code, 200)
            self.assertEqual(models_res.headers["cache-control"], "no-store")
            self.assertEqual(
                models_res.json(),
                {
                    "models": [
                        {
                            "model_id": "logistic_regression",
                            "status": "ready",
                            "model_version": "lr-fixture-1",
                            "source": "trained",
                        },
                        {
                            "model_id": "decision_tree",
                            "status": "unavailable",
                            "model_version": None,
                            "source": None,
                        },
                        {
                            "model_id": "ann",
                            "status": "unavailable",
                            "model_version": None,
                            "source": None,
                        },
                    ]
                },
            )

            self.assertEqual(readiness_res.status_code, 200)
            self.assertEqual(readiness_res.headers["cache-control"], "no-store")
            readiness = readiness_res.json()
            self.assertEqual(readiness["service"], {"status": "ready", "reason": None})
            self.assertEqual(readiness["storage"], {"status": "ready", "reason": None})
            self.assertEqual(readiness["sample_pack"]["status"], "unavailable")
            self.assertEqual(readiness["benchmark_evidence"]["status"], "unavailable")
            self.assertIsNone(readiness["active_simulation"])
            self.assertEqual([m["model_id"] for m in readiness["models"]], ["logistic_regression", "decision_tree", "ann"])
            self.assertIsNone(readiness["models"][0]["reason"])
            self.assertEqual(readiness["models"][1]["reason"]["code"], "MODEL_NOT_SUPPORTED")
            self.assertEqual(readiness["models"][2]["reason"]["code"], "MODEL_NOT_SUPPORTED")

    def test_no_bundle_keeps_discovery_up_and_preserves_b1_startup_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "prism.sqlite3"
            missing_bundle = tmp_path / "does_not_exist"
            initialize_database(db_path)
            ts = "2026-01-01T00:00:00Z"
            with connect_database(db_path) as connection:
                connection.execute(
                    "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, "
                    "provider, bundle_id, state, created_at, updated_at) "
                    "VALUES ('run_active', 'simulation', '{}', 'logistic_regression', 'lr-1', "
                    "'trained', 'b1', 'running', ?, ?)",
                    (ts, ts),
                )
                connection.execute(
                    "INSERT INTO operation_keys (operation_key, input_identity, expected_model_id, "
                    "expected_model_revision, expected_provider, state, created_at, updated_at) "
                    "VALUES ('op_pending', 'sha256:x', 'logistic_regression', 'lr-1', 'trained', 'active', ?, ?)",
                    (ts, ts),
                )

            with make_client(missing_bundle, db_path=db_path) as client:
                models_res = client.get("/api/v1/models")
                readiness_res = client.get("/api/v1/readiness")
                bad_host_res = client.get("/api/v1/readiness", headers={"host": "evil.test:8000"})

            self.assertEqual(models_res.status_code, 200)
            self.assertEqual(models_res.headers["cache-control"], "no-store")
            for entry in models_res.json()["models"]:
                self.assertEqual(entry["status"], "unavailable")
                self.assertIsNone(entry["model_version"])
                self.assertIsNone(entry["source"])

            self.assertEqual(readiness_res.status_code, 200)
            self.assertEqual(readiness_res.headers["cache-control"], "no-store")
            readiness = readiness_res.json()
            self.assertEqual(readiness["service"]["status"], "ready")
            self.assertEqual(readiness["storage"]["status"], "ready")
            for entry in readiness["models"]:
                self.assertEqual(entry["status"], "unavailable")
                self.assertEqual(entry["reason"]["code"], "BUNDLE_MISSING")
                self.assertNotIn(str(tmp_path), entry["reason"]["message"])

            self.assertEqual(bad_host_res.status_code, 400)
            self.assertEqual(bad_host_res.json()["error"]["code"], "INVALID_HOST")
            self.assertEqual(bad_host_res.headers["cache-control"], "no-store")

            with connect_database(db_path) as connection:
                run_state = connection.execute("SELECT state FROM runs WHERE run_id = 'run_active'").fetchone()[0]
                op_state = connection.execute("SELECT state FROM operation_keys WHERE operation_key = 'op_pending'").fetchone()[0]
            self.assertEqual(run_state, "interrupted")
            self.assertEqual(op_state, "interrupted")

    def test_unsupported_schema_versions_disable_trained_models(self):
        for field in ("bundle_schema_version", "feature_schema_version", "label_schema_version"):
            with self.subTest(field=field):
                with tempfile.TemporaryDirectory() as tmp:
                    bundle_dir = Path(tmp) / "bundle_v1"
                    manifest = build_valid_lr_bundle(bundle_dir)
                    manifest[field] = 2
                    (bundle_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

                    with make_client(bundle_dir) as client:
                        models_res = client.get("/api/v1/models")
                        readiness_res = client.get("/api/v1/readiness")

                    self.assertEqual(models_res.status_code, 200)
                    self.assertEqual(models_res.json()["models"][0]["status"], "unavailable")
                    self.assertIsNone(models_res.json()["models"][0]["model_version"])
                    self.assertEqual(readiness_res.status_code, 200)
                    self.assertEqual(readiness_res.json()["models"][0]["reason"]["code"], "UNSUPPORTED_SCHEMA_VERSION")

    def test_invalid_manifest_and_missing_or_invalid_shared_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_lr_bundle(bundle_dir)
            (bundle_dir / "manifest.json").write_text("{not-json", encoding="utf-8")
            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()
            self.assertEqual(readiness["models"][0]["reason"]["code"], "BUNDLE_INVALID")

        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            manifest = build_valid_lr_bundle(bundle_dir)
            del manifest["split_ids"]
            (bundle_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()
            self.assertEqual(readiness["models"][0]["reason"]["code"], "BUNDLE_INVALID")

        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_lr_bundle(bundle_dir)
            (bundle_dir / "preprocessor.json").unlink()
            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()
            self.assertEqual(readiness["models"][0]["reason"]["code"], "COMPONENT_MISSING")

        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            manifest = build_valid_lr_bundle(bundle_dir)
            bad_labels = {
                "label_schema_version": 1,
                "classes": [
                    {"index": 0, "class_id": "sql_injection", "display_label": "SQLi", "source_labels": ["SQLi"]},
                    {"index": 1, "class_id": "normal", "display_label": "Normal", "source_labels": ["Normal"]},
                ],
            }
            bad_labels_bytes = json.dumps(bad_labels).encode("utf-8")
            (bundle_dir / "labels.json").write_bytes(bad_labels_bytes)
            manifest["shared"]["labels"]["sha256"] = sha256_bytes(bad_labels_bytes)  # type: ignore[index]
            (bundle_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()
            self.assertEqual(readiness["models"][0]["reason"]["code"], "SHARED_ARTIFACT_INVALID")

    def test_digest_verified_before_decoding_and_path_containment_enforced(self):
        # Tampered preprocessor with unparseable bytes must fail SHA-256 BEFORE decoding JSON
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_lr_bundle(bundle_dir)
            (bundle_dir / "preprocessor.json").write_bytes(b"corrupt non-json bytes")
            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()
            self.assertEqual(readiness["models"][0]["reason"]["code"], "COMPONENT_DIGEST_MISMATCH")

        # Tampered LR digest only disables LR
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_lr_bundle(bundle_dir)
            (bundle_dir / "logistic_regression.npz").write_bytes(b"not an npz")
            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()
            self.assertEqual(readiness["models"][0]["status"], "unavailable")
            self.assertEqual(readiness["models"][0]["reason"]["code"], "COMPONENT_DIGEST_MISMATCH")
            self.assertEqual(readiness["service"]["status"], "ready")
            self.assertEqual(readiness["storage"]["status"], "ready")

        # Path traversal and absolute path escape are rejected
        for bad_path in ("../escape.npz", "/abs/escape.npz", "sub/../escape.npz"):
            with self.subTest(bad_path=bad_path):
                with tempfile.TemporaryDirectory() as tmp:
                    bundle_dir = Path(tmp) / "bundle_v1"
                    manifest = build_valid_lr_bundle(bundle_dir)
                    manifest["models"]["logistic_regression"]["path"] = bad_path  # type: ignore[index]
                    (bundle_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
                    with make_client(bundle_dir) as client:
                        readiness = client.get("/api/v1/readiness").json()
                    self.assertEqual(readiness["models"][0]["reason"]["code"], "COMPONENT_PATH_INVALID")

    def test_symlink_escape_outside_bundle_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            outside_dir = tmp_path / "outside_dir"
            outside_dir.mkdir()
            outside = outside_dir / "outside.npz"
            outside.write_bytes(b"outside secret")
            bundle_dir = tmp_path / "bundle_v1"
            manifest = build_valid_lr_bundle(bundle_dir)
            link_target = bundle_dir / "logistic_regression.npz"
            link_target.unlink()
            try:
                os.symlink(outside, link_target)
                rel_path = "logistic_regression.npz"
            except OSError:
                # Windows unprivileged accounts cannot create file symlinks; test directory junction containment instead.
                subprocess.check_call(
                    ["cmd", "/c", "mklink", "/J", str(bundle_dir / "models"), str(outside_dir)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                rel_path = "models/outside.npz"
            manifest["models"]["logistic_regression"]["path"] = rel_path  # type: ignore[index]
            manifest["models"]["logistic_regression"]["sha256"] = sha256_bytes(outside.read_bytes())  # type: ignore[index]
            (bundle_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()
            self.assertEqual(readiness["models"][0]["reason"]["code"], "COMPONENT_PATH_INVALID")
            self.assertNotIn(str(tmp_path), readiness["models"][0]["reason"]["message"])

    def test_runtime_storage_failure_is_isolated_from_model_readiness(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            db_path = tmp_path / "prism.sqlite3"
            build_valid_lr_bundle(bundle_dir, model_version="lr-fixture-1")

            with make_client(bundle_dir, db_path=db_path) as client:
                db_path.unlink()
                readiness_res = client.get("/api/v1/readiness")

            self.assertEqual(readiness_res.status_code, 200)
            readiness = readiness_res.json()
            self.assertEqual(readiness["service"]["status"], "ready")
            self.assertEqual(readiness["storage"]["status"], "unavailable")
            self.assertEqual(readiness["storage"]["reason"]["code"], "STORAGE_UNAVAILABLE")
            self.assertEqual(readiness["models"][0]["status"], "ready")
            self.assertEqual(readiness["models"][0]["model_version"], "lr-fixture-1")

    def test_missing_logistic_regression_artifact_only_disables_logistic_regression(self):
        # Missing logistic_regression.npz file on disk
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_lr_bundle(bundle_dir)
            (bundle_dir / "logistic_regression.npz").unlink()
            with make_client(bundle_dir) as client:
                models_res = client.get("/api/v1/models")
                readiness_res = client.get("/api/v1/readiness")

            self.assertEqual(models_res.status_code, 200)
            self.assertEqual(models_res.json()["models"][0]["status"], "unavailable")
            self.assertIsNone(models_res.json()["models"][0]["model_version"])
            self.assertIsNone(models_res.json()["models"][0]["source"])
            readiness = readiness_res.json()
            self.assertEqual(readiness["service"]["status"], "ready")
            self.assertEqual(readiness["storage"]["status"], "ready")
            self.assertEqual(readiness["models"][0]["reason"]["code"], "MODEL_ARTIFACT_MISSING")

        # Omitted logistic_regression entry in manifest.models
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            manifest = build_valid_lr_bundle(bundle_dir)
            manifest["models"] = {}
            (bundle_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()

            self.assertEqual(readiness["service"]["status"], "ready")
            self.assertEqual(readiness["storage"]["status"], "ready")
            self.assertEqual(readiness["models"][0]["reason"]["code"], "MODEL_ARTIFACT_MISSING")

    def test_invalid_logistic_regression_arrays_and_pickle_rejection(self):
        feature_count = len(FEATURE_NAMES)
        class_count = 2

        # 1. Wrong array name
        buf = io.BytesIO()
        np.savez(
            buf,
            coef=np.zeros((feature_count, class_count), dtype=np.float64),
            bias=np.zeros((class_count,), dtype=np.float64),
        )
        wrong_name_bytes = buf.getvalue()

        # 2. Wrong shape
        buf = io.BytesIO()
        np.savez(
            buf,
            weights=np.zeros((feature_count - 1, class_count), dtype=np.float64),
            bias=np.zeros((class_count,), dtype=np.float64),
        )
        wrong_shape_bytes = buf.getvalue()

        # 3. Wrong dtype (float32)
        buf = io.BytesIO()
        np.savez(
            buf,
            weights=np.zeros((feature_count, class_count), dtype=np.float32),
            bias=np.zeros((class_count,), dtype=np.float64),
        )
        wrong_dtype_bytes = buf.getvalue()

        # 4. Non-finite values (NaN)
        nan_weights = np.zeros((feature_count, class_count), dtype=np.float64)
        nan_weights[0, 0] = np.nan
        buf = io.BytesIO()
        np.savez(buf, weights=nan_weights, bias=np.zeros((class_count,), dtype=np.float64))
        nan_bytes = buf.getvalue()

        # 5. Pickled object array (must fail allow_pickle=False)
        obj_weights = np.empty((feature_count, class_count), dtype=object)
        obj_weights.fill("pickled")
        buf = io.BytesIO()
        np.savez(buf, weights=obj_weights, bias=np.zeros((class_count,), dtype=np.float64))
        pickled_bytes = buf.getvalue()

        # 6. Corrupt zip archive
        corrupt_bytes = b"not-a-zip-archive"

        # 7. Valid .npy array masquerading as .npz archive
        npy_buf = io.BytesIO()
        np.save(npy_buf, np.zeros((feature_count, class_count), dtype=np.float64), allow_pickle=False)
        npy_bytes = npy_buf.getvalue()

        cases = [
            ("wrong_name", wrong_name_bytes),
            ("wrong_shape", wrong_shape_bytes),
            ("wrong_dtype", wrong_dtype_bytes),
            ("nan_value", nan_bytes),
            ("pickled_object", pickled_bytes),
            ("corrupt_npz", corrupt_bytes),
            ("npy_instead_of_npz", npy_bytes),
        ]

        for label, payload_bytes in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmp:
                    tmp_path = Path(tmp)
                    bundle_dir = tmp_path / "bundle_v1"
                    build_valid_lr_bundle(bundle_dir)
                    _rewrite_manifest_with_lr_bytes(bundle_dir, payload_bytes)
                    with make_client(bundle_dir) as client:
                        models_res = client.get("/api/v1/models")
                        readiness_res = client.get("/api/v1/readiness")
                    self.assertEqual(models_res.status_code, 200)
                    lr_discovery = models_res.json()["models"][0]
                    self.assertEqual(lr_discovery["status"], "unavailable")
                    self.assertIsNone(lr_discovery["model_version"])
                    self.assertIsNone(lr_discovery["source"])

                    readiness = readiness_res.json()
                    lr_readiness = readiness["models"][0]
                    self.assertEqual(lr_readiness["reason"]["code"], "MODEL_ARTIFACT_INVALID")
                    self.assertNotIn(str(tmp_path), lr_readiness["reason"]["message"])
                    self.assertNotIn("Traceback", lr_readiness["reason"]["message"])

    def test_restart_to_reload_keeps_startup_snapshot_until_new_lifespan(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            db_path = tmp_path / "prism.sqlite3"
            build_valid_lr_bundle(bundle_dir, model_version="lr-rev-1")

            with make_client(bundle_dir, db_path=db_path) as client:
                first = client.get("/api/v1/models").json()
                build_valid_lr_bundle(bundle_dir, model_version="lr-rev-2")
                still_first = client.get("/api/v1/models").json()

            self.assertEqual(first["models"][0]["model_version"], "lr-rev-1")
            self.assertEqual(still_first["models"][0]["model_version"], "lr-rev-1")

            with make_client(bundle_dir, db_path=db_path) as client:
                reloaded = client.get("/api/v1/models").json()
            self.assertEqual(reloaded["models"][0]["model_version"], "lr-rev-2")

    def test_diagnostics_omit_raw_paths_and_exception_details_in_logs(self):
        captured: list[str] = []

        class Capture(logging.Handler):
            def emit(self, record):
                captured.append(self.format(record))

        logger = logging.getLogger("prism")
        handler = Capture()
        logger.addHandler(handler)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                bundle_dir = tmp_path / "bundle_v1"
                build_valid_lr_bundle(bundle_dir)
                _rewrite_manifest_with_lr_bytes(bundle_dir, b"corrupt-zip")
                with make_client(bundle_dir) as client:
                    readiness = client.get("/api/v1/readiness").json()
                self.assertNotIn(str(tmp_path), json.dumps(readiness))
        finally:
            logger.removeHandler(handler)
        self.assertNotIn(str(tmp_path), "\n".join(captured))


if __name__ == "__main__":
    unittest.main()
