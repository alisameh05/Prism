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
from typing import Any
import unittest
import zipfile

import numpy as np
from fastapi.testclient import TestClient

from backend.config import load_settings
from backend.main import create_app
from backend.storage import connect_database, initialize_database
from core.contracts import SUPPORTED_FEATURE_SCHEMA_VERSION
from core.features import FEATURE_NAMES, Preprocessor, feature_names_for


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_valid_bundle(
    bundle_dir: Path,
    *,
    model_version: str = "lr-fixture-1",
    bundle_id: str = "bundle-fixture-1",
    weights: np.ndarray | None = None,
    bias: np.ndarray | None = None,
    decision_tree: dict[str, np.ndarray] | None = None,
    tree_version: str = "dt-fixture-1",
    ann: dict[str, np.ndarray] | None = None,
    ann_version: str = "ann-fixture-1",
    classes: list[dict[str, object]] | None = None,
    training_requests: list[str] | None = None,
    feature_schema_version: int = SUPPORTED_FEATURE_SCHEMA_VERSION,
) -> dict[str, Any]:
    bundle_dir.mkdir(parents=True, exist_ok=True)
    preprocessor = Preprocessor.fit(
        training_requests if training_requests is not None else [
            "GET /health HTTP/1.1\r\nHost: example.test\r\n\r\n",
            "POST /login?user=admin' OR '1'='1 HTTP/1.1\r\nHost: example.test\r\n\r\na=1",
        ],
        schema_version=feature_schema_version,
    )
    pre_bytes = json.dumps(preprocessor.to_dict()).encode("utf-8")
    (bundle_dir / "preprocessor.json").write_bytes(pre_bytes)

    labels_payload = {
        "label_schema_version": 1,
        "classes": classes
        or [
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

    feature_count = len(feature_names_for(feature_schema_version))
    class_count = len(labels_payload["classes"])
    lr_weights = weights if weights is not None else np.zeros((feature_count, class_count), dtype=np.float64)
    lr_bias = bias if bias is not None else np.array([1.0, 0.0], dtype=np.float64)
    lr_path = bundle_dir / "logistic_regression.npz"
    np.savez(lr_path, weights=lr_weights, bias=lr_bias)
    lr_bytes = lr_path.read_bytes()

    models_manifest: dict[str, object] = {
        "logistic_regression": {
            "model_version": model_version,
            "path": "logistic_regression.npz",
            "sha256": sha256_bytes(lr_bytes),
        }
    }
    if decision_tree is not None:
        dt_path = bundle_dir / "decision_tree.npz"
        np.savez(dt_path, **decision_tree)
        dt_bytes = dt_path.read_bytes()
        models_manifest["decision_tree"] = {
            "model_version": tree_version,
            "path": "decision_tree.npz",
            "sha256": sha256_bytes(dt_bytes),
        }
    if ann is not None:
        ann_path = bundle_dir / "ann.npz"
        np.savez(ann_path, **ann)
        ann_bytes = ann_path.read_bytes()
        models_manifest["ann"] = {
            "model_version": ann_version,
            "path": "ann.npz",
            "sha256": sha256_bytes(ann_bytes),
        }

    manifest: dict[str, object] = {
        "bundle_schema_version": 1,
        "bundle_id": bundle_id,
        "feature_schema_version": feature_schema_version,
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
        "models": models_manifest,
    }
    (bundle_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


def default_decision_tree_arrays(feature_idx: int = 0) -> dict[str, np.ndarray]:
    return {
        "feature_index": np.array([feature_idx, -1, -1], dtype=np.int64),
        "threshold": np.array([0.0, 0.0, 0.0], dtype=np.float64),
        "left_child": np.array([1, -1, -1], dtype=np.int64),
        "right_child": np.array([2, -1, -1], dtype=np.int64),
        "class_counts": np.array([[5, 5], [4, 1], [1, 4]], dtype=np.int64),
    }


def default_ann_arrays(
    feature_count: int = len(FEATURE_NAMES),
    hidden_width: int = 4,
    class_count: int = 2,
) -> dict[str, np.ndarray]:
    return {
        "hidden_weights": np.zeros((feature_count, hidden_width), dtype=np.float64),
        "hidden_bias": np.zeros((hidden_width,), dtype=np.float64),
        "output_weights": np.zeros((hidden_width, class_count), dtype=np.float64),
        "output_bias": np.array([1.0] + [0.0] * (class_count - 1), dtype=np.float64),
    }


def _rewrite_manifest_model_bytes(
    bundle_dir: Path,
    model_id: str,
    filename: str,
    payload: bytes,
    *,
    model_version: str,
) -> None:
    model_path = bundle_dir / filename
    model_path.write_bytes(payload)
    manifest_path = bundle_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["models"][model_id] = {
        "model_version": model_version,
        "path": filename,
        "sha256": sha256_bytes(payload),
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


@contextmanager
def make_client(
    bundle_dir: Path,
    db_path: Path | None = None,
    *,
    samples_dir: Path | None = None,
    allow_mocks: str | None = None,
):
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        env = {
            "PRISM_DB_PATH": str(db_path or (tmp_path / "prism.sqlite3")),
            "PRISM_BUNDLE_DIR": str(bundle_dir),
            "PRISM_SAMPLES_DIR": str(samples_dir or (tmp_path / "samples")),
        }
        if allow_mocks is not None:
            env["PRISM_ALLOW_MOCKS"] = allow_mocks
        settings = load_settings(env)
        app = create_app(settings)
        with TestClient(
            app,
            base_url=f"http://{settings.host}:{settings.port}",
            raise_server_exceptions=False,
        ) as client:
            yield client


def write_valid_sample_pack(
    samples_dir: Path,
    manifest: dict[str, object],
    *,
    samples: list[dict[str, object]] | None = None,
    dataset_revision: str | None = None,
    split_id: str | None = None,
) -> Path:
    samples_dir.mkdir(parents=True, exist_ok=True)
    pack_path = samples_dir / "sample-pack.json"
    pack_samples = samples or [
        {
            "sample_id": "test-normal-1",
            "class_id": "normal",
            "request_text": "GET /health HTTP/1.1\r\nHost: example.test\r\n\r\n",
        },
        {
            "sample_id": "test-malicious-1",
            "class_id": "sql_injection",
            "request_text": "GET /search?q=%27%20OR%201%3D1 HTTP/1.1\r\nHost: example.test\r\n\r\n",
        },
    ]
    payload: dict[str, object] = {
        "schema_version": 1,
        "dataset_revision": dataset_revision if dataset_revision is not None else manifest["dataset_revision"],
        "split": "test",
        "split_id": split_id if split_id is not None else manifest["split_ids"]["test"],  # type: ignore[index]
        "samples": pack_samples,
    }
    identity_payload = {key: payload[key] for key in ("dataset_revision", "split", "split_id", "samples")}
    canonical = json.dumps(
        identity_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    payload["sample_pack_id"] = f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"
    pack_path.write_text(
        json.dumps(payload),
        encoding="utf-8",
    )
    return pack_path


def write_valid_benchmark_evidence(
    bundle_dir: Path,
    manifest: dict[str, object],
    *,
    overrides: dict[str, object] | None = None,
) -> Path:
    models = manifest["models"]
    evidence: dict[str, object] = {
        "benchmark_schema_version": 1,
        "bundle_id": manifest["bundle_id"],
        "dataset_revision": manifest["dataset_revision"],
        "feature_schema_version": manifest["feature_schema_version"],
        "feature_names": json.loads((bundle_dir / "preprocessor.json").read_text(encoding="utf-8"))["feature_names"],
        "label_schema_version": manifest["label_schema_version"],
        "classes": json.loads((bundle_dir / "labels.json").read_text(encoding="utf-8"))["classes"],
        "evaluation_split": "test",
        "split_id": manifest["split_ids"]["test"],  # type: ignore[index]
        "models": {
            model_id: {"model_version": entry["model_version"], "source": "trained"}
            for model_id, entry in models.items()  # type: ignore[union-attr]
        },
    }
    evidence.update(overrides or {})
    evidence_path = bundle_dir / "benchmark.json"
    evidence_bytes = json.dumps(evidence).encode("utf-8")
    evidence_path.write_bytes(evidence_bytes)
    manifest_path = bundle_dir / "manifest.json"
    current_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    current_manifest["benchmark"] = {
        "path": evidence_path.name,
        "sha256": sha256_bytes(evidence_bytes),
    }
    manifest_path.write_text(json.dumps(current_manifest), encoding="utf-8")
    return evidence_path


def update_benchmark_digest(bundle_dir: Path) -> None:
    evidence_path = bundle_dir / "benchmark.json"
    manifest_path = bundle_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["benchmark"]["sha256"] = sha256_bytes(evidence_path.read_bytes())
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


class TestBundleAndReadiness(unittest.TestCase):
    def test_matching_benchmark_evidence_is_current_in_readiness(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            manifest = build_valid_bundle(
                bundle_dir,
                decision_tree=default_decision_tree_arrays(),
                ann=default_ann_arrays(),
            )
            write_valid_benchmark_evidence(bundle_dir, manifest)

            with make_client(bundle_dir) as client:
                response = client.get("/api/v1/readiness")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        readiness = response.json()
        self.assertEqual(readiness["benchmark_evidence"], {"status": "ready", "reason": None})
        self.assertTrue(all(model["status"] == "ready" for model in readiness["models"]))

    def test_missing_benchmark_evidence_leaves_inference_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_bundle(bundle_dir)

            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()

        self.assertEqual(readiness["benchmark_evidence"]["status"], "unavailable")
        self.assertEqual(readiness["benchmark_evidence"]["reason"]["code"], "EVIDENCE_UNAVAILABLE")
        self.assertEqual(readiness["service"]["status"], "ready")
        self.assertEqual(readiness["storage"]["status"], "ready")
        self.assertEqual(readiness["models"][0]["status"], "ready")

    def test_malformed_benchmark_evidence_leaves_inference_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            manifest = build_valid_bundle(bundle_dir)
            write_valid_benchmark_evidence(bundle_dir, manifest)
            (bundle_dir / "benchmark.json").write_text("{invalid", encoding="utf-8")
            update_benchmark_digest(bundle_dir)

            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()

        self.assertEqual(readiness["benchmark_evidence"]["status"], "unavailable")
        self.assertEqual(readiness["benchmark_evidence"]["reason"]["code"], "EVIDENCE_UNAVAILABLE")
        self.assertEqual(readiness["models"][0]["status"], "ready")

    def test_benchmark_digest_mismatch_leaves_inference_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            manifest = build_valid_bundle(bundle_dir)
            evidence_path = write_valid_benchmark_evidence(bundle_dir, manifest)
            evidence_path.write_text(evidence_path.read_text(encoding="utf-8") + " ", encoding="utf-8")

            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()

        self.assertEqual(readiness["benchmark_evidence"]["status"], "unavailable")
        self.assertEqual(readiness["models"][0]["status"], "ready")

    def test_malformed_benchmark_reference_leaves_inference_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            manifest = build_valid_bundle(bundle_dir)
            write_valid_benchmark_evidence(bundle_dir, manifest)
            manifest_path = bundle_dir / "manifest.json"
            manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest_payload["benchmark"]["sha256"] = "invalid-digest"
            manifest_path.write_text(json.dumps(manifest_payload), encoding="utf-8")

            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()

        self.assertEqual(readiness["benchmark_evidence"]["status"], "unavailable")
        self.assertEqual(readiness["models"][0]["status"], "ready")

    def test_mismatched_benchmark_identity_and_model_revision_are_not_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            manifest = build_valid_bundle(
                bundle_dir,
                decision_tree=default_decision_tree_arrays(),
                ann=default_ann_arrays(),
            )
            write_valid_benchmark_evidence(
                bundle_dir,
                manifest,
                overrides={
                    "dataset_revision": "other-dataset",
                    "models": {
                        "logistic_regression": {"model_version": "lr-previous", "source": "trained"},
                        "decision_tree": {"model_version": "dt-fixture-1", "source": "trained"},
                        "ann": {"model_version": "ann-fixture-1", "source": "trained"},
                    },
                },
            )

            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()

        self.assertEqual(readiness["benchmark_evidence"]["status"], "unavailable")
        self.assertEqual(readiness["benchmark_evidence"]["reason"]["code"], "EVIDENCE_UNAVAILABLE")
        self.assertTrue(all(model["status"] == "ready" for model in readiness["models"]))

    def test_mismatched_feature_label_schema_or_test_split_is_not_current(self):
        for override in (
            {"feature_names": ["different_feature"]},
            {"classes": []},
            {"split_id": "different-test-split"},
        ):
            with self.subTest(override=override), tempfile.TemporaryDirectory() as tmp:
                bundle_dir = Path(tmp) / "bundle_v1"
                manifest = build_valid_bundle(
                    bundle_dir,
                    decision_tree=default_decision_tree_arrays(),
                    ann=default_ann_arrays(),
                )
                write_valid_benchmark_evidence(bundle_dir, manifest, overrides=override)

                with make_client(bundle_dir) as client:
                    readiness = client.get("/api/v1/readiness").json()

                self.assertEqual(readiness["benchmark_evidence"]["status"], "unavailable")
                self.assertTrue(all(model["status"] == "ready" for model in readiness["models"]))

    def test_enabled_mock_never_makes_benchmark_evidence_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            manifest = build_valid_bundle(
                bundle_dir,
                decision_tree=default_decision_tree_arrays(),
                ann=default_ann_arrays(),
            )
            write_valid_benchmark_evidence(bundle_dir, manifest)
            (bundle_dir / "ann.npz").write_bytes(b"invalid model fixture")

            with make_client(bundle_dir, allow_mocks="true") as client:
                readiness = client.get("/api/v1/readiness").json()

        self.assertEqual(readiness["models"][2]["source"], "mock")
        self.assertEqual(readiness["benchmark_evidence"]["status"], "unavailable")
        self.assertEqual(readiness["benchmark_evidence"]["reason"]["code"], "EVIDENCE_UNAVAILABLE")

    def test_verified_held_out_sample_pack_is_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            samples_dir = tmp_path / "samples"
            manifest = build_valid_bundle(bundle_dir)
            write_valid_sample_pack(samples_dir, manifest)

            with make_client(bundle_dir, samples_dir=samples_dir) as client:
                readiness = client.get("/api/v1/readiness").json()

        self.assertEqual(readiness["sample_pack"], {"status": "ready", "reason": None})
        self.assertEqual(readiness["models"][0]["status"], "ready")

    def test_missing_malformed_and_unverified_sample_packs_are_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            samples_dir = tmp_path / "samples"
            manifest = build_valid_bundle(bundle_dir)
            samples_dir.mkdir()
            pack_path = samples_dir / "sample-pack.json"
            cases = {
                "missing": None,
                "malformed": "{not-json",
                "wrong split provenance": json.dumps(
                    {
                        "schema_version": 1,
                        "sample_pack_id": "pack-1",
                        "dataset_revision": manifest["dataset_revision"],
                        "split": "test",
                        "split_id": "another-test-split",
                        "samples": [
                            {"sample_id": "normal-1", "class_id": "normal", "request_text": "GET / HTTP/1.1"},
                            {"sample_id": "malicious-1", "class_id": "sql_injection", "request_text": "GET /?q=x HTTP/1.1"},
                        ],
                    }
                ),
            }

            for name, pack_contents in cases.items():
                with self.subTest(name=name):
                    if pack_contents is None:
                        pack_path.unlink(missing_ok=True)
                    else:
                        pack_path.write_text(pack_contents, encoding="utf-8")
                    with make_client(bundle_dir, samples_dir=samples_dir) as client:
                        readiness = client.get("/api/v1/readiness").json()

                    self.assertEqual(readiness["sample_pack"]["status"], "unavailable")
                    self.assertEqual(readiness["sample_pack"]["reason"]["code"], "SAMPLE_PACK_UNAVAILABLE")
                    self.assertNotIn(str(tmp_path), json.dumps(readiness["sample_pack"]))
                    self.assertEqual(readiness["models"][0]["status"], "ready")

    def test_sample_pack_validator_returns_ordered_snapshot_for_run_binding(self):
        from backend.services.sample_pack import validate_sample_pack
        from core.bundle_loader import load_bundle

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            samples_dir = tmp_path / "samples"
            db_path = tmp_path / "prism.sqlite3"
            manifest = build_valid_bundle(bundle_dir)
            ordered_samples = [
                {"sample_id": "s-2", "class_id": "sql_injection", "request_text": "GET /a HTTP/1.1\r\n\r\n"},
                {"sample_id": "s-1", "class_id": "normal", "request_text": "GET /b HTTP/1.1\r\n\r\n"},
                {"sample_id": "s-3", "class_id": "normal", "request_text": "  GET /c HTTP/1.1  "},
            ]
            pack_path = write_valid_sample_pack(samples_dir, manifest, samples=ordered_samples)
            raw_pack = json.loads(pack_path.read_text(encoding="utf-8"))
            loaded_bundle = load_bundle(bundle_dir)

            with make_client(bundle_dir, db_path=db_path, samples_dir=samples_dir) as client:
                registry = client.app.state.registry
                result = registry.validate_sample_pack()
                direct = validate_sample_pack(
                    samples_dir,
                    dataset_revision=registry.dataset_revision,
                    split_ids=registry.split_ids,
                    label_map=loaded_bundle.label_map,
                )

            self.assertEqual(result, direct)
            self.assertEqual(result.readiness.status, "ready")
            self.assertIsNone(result.readiness.reason)
            self.assertIsNotNone(result.snapshot)
            assert result.snapshot is not None
            self.assertEqual(result.snapshot.sample_pack_id, raw_pack["sample_pack_id"])
            self.assertEqual(result.snapshot.dataset_revision, manifest["dataset_revision"])
            self.assertEqual(result.snapshot.split, "test")
            self.assertEqual(result.snapshot.split_id, manifest["split_ids"]["test"])  # type: ignore[index]
            self.assertEqual(
                [(item.sample_id, item.class_id, item.request_text) for item in result.snapshot.samples],
                [(item["sample_id"], item["class_id"], item["request_text"]) for item in ordered_samples],
            )

    def test_sample_pack_enforces_utf8_byte_limit_encodability_and_installed_label_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            samples_dir = tmp_path / "samples"
            db_path = tmp_path / "prism.sqlite3"
            manifest = build_valid_bundle(bundle_dir)

            # Exact 65,536 decoded UTF-8 byte boundary (32,768 * 2-byte chars) is accepted.
            boundary_text = "é" * 32768
            write_valid_sample_pack(
                samples_dir,
                manifest,
                samples=[
                    {"sample_id": "boundary-normal", "class_id": "normal", "request_text": boundary_text},
                    {"sample_id": "boundary-malicious", "class_id": "sql_injection", "request_text": "GET /?q=1 HTTP/1.1"},
                ],
            )
            with make_client(bundle_dir, db_path=db_path, samples_dir=samples_dir) as client:
                boundary_readiness = client.get("/api/v1/readiness").json()
                boundary_snapshot = client.app.state.registry.validate_sample_pack().snapshot
            self.assertEqual(boundary_readiness["sample_pack"], {"status": "ready", "reason": None})
            self.assertIsNotNone(boundary_snapshot)
            assert boundary_snapshot is not None
            self.assertEqual(boundary_snapshot.samples[0].request_text, boundary_text)

            # Exceeding 65,536 UTF-8 bytes is rejected even when sample_pack_id matches canonical content.
            for oversized_label, oversized_text in (
                ("65537 ascii bytes", "a" * 65537),
                ("65538 utf8 bytes", "é" * 32769),
            ):
                with self.subTest(case=oversized_label):
                    write_valid_sample_pack(
                        samples_dir,
                        manifest,
                        samples=[
                            {"sample_id": "too-large-normal", "class_id": "normal", "request_text": oversized_text},
                            {"sample_id": "valid-malicious", "class_id": "sql_injection", "request_text": "GET /?q=1 HTTP/1.1"},
                        ],
                    )
                    with make_client(bundle_dir, db_path=db_path, samples_dir=samples_dir) as client:
                        readiness = client.get("/api/v1/readiness").json()
                        validation = client.app.state.registry.validate_sample_pack()
                    self.assertEqual(readiness["sample_pack"]["status"], "unavailable")
                    self.assertEqual(readiness["sample_pack"]["reason"]["code"], "SAMPLE_PACK_UNAVAILABLE")
                    self.assertNotIn(str(tmp_path), json.dumps(readiness["sample_pack"]))
                    self.assertIsNone(validation.snapshot)
                    self.assertEqual(readiness["models"][0]["status"], "ready")

            # Unencodable lone UTF-16 surrogate in JSON must return 200 SAMPLE_PACK_UNAVAILABLE, never 500.
            surrogate_samples = [
                {"sample_id": "surrogate-normal", "class_id": "normal", "request_text": "SURROGATE_MARKER"},
                {"sample_id": "valid-malicious", "class_id": "sql_injection", "request_text": "GET /?q=1 HTTP/1.1"},
            ]
            pack_path = write_valid_sample_pack(samples_dir, manifest, samples=surrogate_samples)
            raw_json = pack_path.read_text(encoding="utf-8").replace("SURROGATE_MARKER", r"\ud800")
            pack_path.write_text(raw_json, encoding="utf-8")
            with make_client(bundle_dir, db_path=db_path, samples_dir=samples_dir) as client:
                surrogate_res = client.get("/api/v1/readiness")
                validation = client.app.state.registry.validate_sample_pack()
            self.assertEqual(surrogate_res.status_code, 200)
            self.assertEqual(surrogate_res.headers["cache-control"], "no-store")
            self.assertEqual(surrogate_res.json()["sample_pack"]["status"], "unavailable")
            self.assertEqual(surrogate_res.json()["sample_pack"]["reason"]["code"], "SAMPLE_PACK_UNAVAILABLE")
            self.assertIsNone(validation.snapshot)

            # Installed label map is required even when PRISM_ALLOW_MOCKS=true.
            mock_pack_samples = [
                {"sample_id": "mock-normal", "class_id": "normal", "request_text": "GET / HTTP/1.1"},
                {"sample_id": "mock-malicious", "class_id": "malicious", "request_text": "GET /bad HTTP/1.1"},
            ]
            write_valid_sample_pack(samples_dir, manifest, samples=mock_pack_samples)
            (bundle_dir / "labels.json").unlink()
            with make_client(bundle_dir, db_path=db_path, samples_dir=samples_dir, allow_mocks="true") as client:
                mock_readiness = client.get("/api/v1/readiness").json()
                mock_validation = client.app.state.registry.validate_sample_pack()
            self.assertEqual(mock_readiness["models"][0]["status"], "ready")
            self.assertEqual(mock_readiness["models"][0]["source"], "mock")
            self.assertEqual(mock_readiness["sample_pack"]["status"], "unavailable")
            self.assertEqual(mock_readiness["sample_pack"]["reason"]["code"], "SAMPLE_PACK_UNAVAILABLE")
            self.assertIsNone(mock_validation.snapshot)

    def test_fresh_readiness_rechecks_sample_pack_changes_and_restorations_after_startup(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            samples_dir = tmp_path / "samples"
            db_path = tmp_path / "prism.sqlite3"
            manifest = build_valid_bundle(
                bundle_dir,
                decision_tree=default_decision_tree_arrays(),
                ann=default_ann_arrays(),
            )
            write_valid_benchmark_evidence(bundle_dir, manifest)

            # Start with samples_dir missing, then restore a valid sample-pack.json without restarting.
            with make_client(bundle_dir, db_path=db_path, samples_dir=samples_dir) as client:
                self.assertEqual(client.app.state.registry.startup_sample_pack_state.status, "unavailable")
                initial_res = client.get("/api/v1/readiness")
                self.assertEqual(initial_res.status_code, 200)
                self.assertEqual(initial_res.headers["cache-control"], "no-store")
                initial = initial_res.json()
                self.assertEqual(initial["sample_pack"]["status"], "unavailable")
                self.assertEqual(initial["sample_pack"]["reason"]["code"], "SAMPLE_PACK_UNAVAILABLE")
                self.assertEqual(initial["benchmark_evidence"], {"status": "ready", "reason": None})
                self.assertTrue(all(m["status"] == "ready" for m in initial["models"]))

                write_valid_sample_pack(samples_dir, manifest)
                restored_res = client.get("/api/v1/readiness")
                self.assertEqual(restored_res.status_code, 200)
                self.assertEqual(restored_res.headers["cache-control"], "no-store")
                restored = restored_res.json()
                self.assertEqual(restored["sample_pack"], {"status": "ready", "reason": None})
                self.assertEqual(restored["benchmark_evidence"], {"status": "ready", "reason": None})
                self.assertEqual(restored["storage"], {"status": "ready", "reason": None})
                self.assertEqual(restored["service"], {"status": "ready", "reason": None})
                self.assertIsNone(restored["active_simulation"])
                self.assertTrue(all(m["status"] == "ready" for m in restored["models"]))

            # Start ready, mutate/corrupt/delete after startup, and restore again on a fresh readiness read.
            pack_path = write_valid_sample_pack(samples_dir, manifest)
            sentinel = "INERT_PACK_CANARY"
            with make_client(bundle_dir, db_path=db_path, samples_dir=samples_dir) as client:
                self.assertEqual(client.app.state.registry.startup_sample_pack_state.status, "ready")
                ready_res = client.get("/api/v1/readiness")
                self.assertEqual(ready_res.status_code, 200)
                self.assertEqual(ready_res.json()["sample_pack"], {"status": "ready", "reason": None})

                invalid_mutations = {
                    "stale digest after content edit": lambda: pack_path.write_text(
                        json.dumps({
                            **json.loads(pack_path.read_text(encoding="utf-8")),
                            "samples": [
                                {"sample_id": "test-normal-1", "class_id": "normal", "request_text": f"GET /{sentinel} HTTP/1.1"},
                                {"sample_id": "test-malicious-1", "class_id": "sql_injection", "request_text": "GET /?q=1 HTTP/1.1"},
                            ],
                        }),
                        encoding="utf-8",
                    ),
                    "mismatched dataset_revision": lambda: write_valid_sample_pack(
                        samples_dir, manifest, dataset_revision="other-ds"
                    ),
                    "mismatched split_id": lambda: write_valid_sample_pack(
                        samples_dir, manifest, split_id="other-split-test"
                    ),
                    "duplicate sample_id": lambda: write_valid_sample_pack(
                        samples_dir,
                        manifest,
                        samples=[
                            {"sample_id": "dup-id", "class_id": "normal", "request_text": "GET /1 HTTP/1.1"},
                            {"sample_id": "dup-id", "class_id": "sql_injection", "request_text": "GET /2 HTTP/1.1"},
                        ],
                    ),
                    "blank request_text": lambda: write_valid_sample_pack(
                        samples_dir,
                        manifest,
                        samples=[
                            {"sample_id": "blank-1", "class_id": "normal", "request_text": "   \r\n\t  "},
                            {"sample_id": "mal-1", "class_id": "sql_injection", "request_text": "GET /2 HTTP/1.1"},
                        ],
                    ),
                    "missing malicious coverage": lambda: write_valid_sample_pack(
                        samples_dir,
                        manifest,
                        samples=[
                            {"sample_id": "norm-1", "class_id": "normal", "request_text": "GET /1 HTTP/1.1"},
                            {"sample_id": "norm-2", "class_id": "normal", "request_text": "GET /2 HTTP/1.1"},
                        ],
                    ),
                    "missing normal coverage": lambda: write_valid_sample_pack(
                        samples_dir,
                        manifest,
                        samples=[
                            {"sample_id": "mal-1", "class_id": "sql_injection", "request_text": "GET /1 HTTP/1.1"},
                            {"sample_id": "mal-2", "class_id": "sql_injection", "request_text": "GET /2 HTTP/1.1"},
                        ],
                    ),
                    "unknown reference class": lambda: write_valid_sample_pack(
                        samples_dir,
                        manifest,
                        samples=[
                            {"sample_id": "norm-1", "class_id": "normal", "request_text": "GET /1 HTTP/1.1"},
                            {"sample_id": "unk-1", "class_id": "xss", "request_text": "GET /2 HTTP/1.1"},
                        ],
                    ),
                    "oversized sample": lambda: write_valid_sample_pack(
                        samples_dir,
                        manifest,
                        samples=[
                            {"sample_id": "big-1", "class_id": "normal", "request_text": "x" * 65537},
                            {"sample_id": "mal-1", "class_id": "sql_injection", "request_text": "GET /2 HTTP/1.1"},
                        ],
                    ),
                    "malformed json": lambda: pack_path.write_text("{broken", encoding="utf-8"),
                    "unhashable sample_id": lambda: write_valid_sample_pack(
                        samples_dir,
                        manifest,
                        samples=[
                            {"sample_id": ["not-a-str"], "class_id": "normal", "request_text": "GET /1 HTTP/1.1"},
                            {"sample_id": "mal-1", "class_id": "sql_injection", "request_text": "GET /2 HTTP/1.1"},
                        ],
                    ),
                    "deleted pack": lambda: pack_path.unlink(),
                }

                for case_name, mutate in invalid_mutations.items():
                    with self.subTest(case=case_name):
                        mutate()
                        res = client.get("/api/v1/readiness")
                        self.assertEqual(res.status_code, 200)
                        self.assertEqual(res.headers["cache-control"], "no-store")
                        body = res.json()
                        self.assertEqual(body["sample_pack"]["status"], "unavailable")
                        self.assertEqual(body["sample_pack"]["reason"]["code"], "SAMPLE_PACK_UNAVAILABLE")
                        serialized_reason = json.dumps(body["sample_pack"])
                        self.assertNotIn(str(tmp_path), serialized_reason)
                        self.assertNotIn(sentinel, serialized_reason)
                        self.assertEqual(body["benchmark_evidence"], {"status": "ready", "reason": None})
                        self.assertEqual(body["storage"], {"status": "ready", "reason": None})
                        self.assertTrue(all(m["status"] == "ready" for m in body["models"]))

                replacement_samples = [
                    {"sample_id": "restored-1", "class_id": "sql_injection", "request_text": "GET /restored-a HTTP/1.1"},
                    {"sample_id": "restored-2", "class_id": "normal", "request_text": "GET /restored-b HTTP/1.1"},
                ]
                write_valid_sample_pack(samples_dir, manifest, samples=replacement_samples)
                final_res = client.get("/api/v1/readiness")
                self.assertEqual(final_res.status_code, 200)
                self.assertEqual(final_res.headers["cache-control"], "no-store")
                self.assertEqual(final_res.json()["sample_pack"], {"status": "ready", "reason": None})
                self.assertEqual(
                    [s.sample_id for s in client.app.state.registry.validate_sample_pack().snapshot.samples],
                    ["restored-1", "restored-2"],
                )

    def test_sample_pack_content_change_invalidates_its_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            samples_dir = tmp_path / "samples"
            manifest = build_valid_bundle(bundle_dir)
            pack_path = write_valid_sample_pack(samples_dir, manifest)
            payload = json.loads(pack_path.read_text(encoding="utf-8"))
            payload["samples"][0]["request_text"] = "GET /changed HTTP/1.1"
            pack_path.write_text(json.dumps(payload), encoding="utf-8")

            with make_client(bundle_dir, samples_dir=samples_dir) as client:
                readiness = client.get("/api/v1/readiness").json()

        self.assertEqual(readiness["sample_pack"]["status"], "unavailable")
        self.assertEqual(readiness["sample_pack"]["reason"]["code"], "SAMPLE_PACK_UNAVAILABLE")
        self.assertEqual(readiness["models"][0]["status"], "ready")

    def test_explicit_mocks_with_missing_bundle_are_ready_on_both_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_bundle = Path(tmp) / "missing_bundle"
            with make_client(missing_bundle, allow_mocks="true") as client:
                discovery = client.get("/api/v1/models")
                readiness = client.get("/api/v1/readiness")

            self.assertEqual(discovery.status_code, 200)
            self.assertEqual(readiness.status_code, 200)
            models = discovery.json()["models"]
            self.assertEqual([model["model_id"] for model in models], ["logistic_regression", "decision_tree", "ann"])
            for model in models:
                self.assertEqual(model["status"], "ready")
                self.assertEqual(model["source"], "mock")
                self.assertTrue(model["model_version"].startswith("mock-"))
            self.assertEqual(readiness.json()["models"], [{**model, "reason": None} for model in models])
            self.assertEqual(readiness.json()["benchmark_evidence"]["status"], "unavailable")

            with make_client(missing_bundle, allow_mocks="true") as client:
                self.assertEqual(client.get("/api/v1/models").json()["models"], models)

    def test_explicit_mocks_replace_only_the_invalid_artifact_in_a_mixed_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_bundle(bundle_dir, decision_tree=default_decision_tree_arrays(), ann=default_ann_arrays())
            (bundle_dir / "ann.npz").write_bytes(b"corrupt fixture")

            with make_client(bundle_dir, allow_mocks="true") as client:
                discovery = client.get("/api/v1/models")
                readiness = client.get("/api/v1/readiness")

            self.assertEqual(discovery.status_code, 200)
            self.assertEqual(readiness.status_code, 200)
            models = discovery.json()["models"]
            self.assertEqual(
                [(model["model_id"], model["status"], model["source"], model["model_version"]) for model in models],
                [
                    ("logistic_regression", "ready", "trained", "lr-fixture-1"),
                    ("decision_tree", "ready", "trained", "dt-fixture-1"),
                    ("ann", "ready", "mock", "mock-ann-v1"),
                ],
            )
            self.assertEqual(readiness.json()["models"], [{**model, "reason": None} for model in models])
            self.assertEqual(readiness.json()["benchmark_evidence"]["status"], "unavailable")

    def test_valid_lr_bundle_serves_discovery_and_readiness_with_no_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_bundle(bundle_dir, model_version="lr-fixture-1")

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
            self.assertEqual(readiness["models"][1]["reason"]["code"], "MODEL_ARTIFACT_MISSING")
            self.assertEqual(readiness["models"][2]["reason"]["code"], "MODEL_ARTIFACT_MISSING")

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
                    manifest = build_valid_bundle(bundle_dir)
                    manifest[field] = 99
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
            build_valid_bundle(bundle_dir)
            (bundle_dir / "manifest.json").write_text("{not-json", encoding="utf-8")
            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()
            self.assertEqual(readiness["models"][0]["reason"]["code"], "BUNDLE_INVALID")

        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            manifest = build_valid_bundle(bundle_dir)
            del manifest["split_ids"]
            (bundle_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()
            self.assertEqual(readiness["models"][0]["reason"]["code"], "BUNDLE_INVALID")

        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_bundle(bundle_dir)
            (bundle_dir / "preprocessor.json").unlink()
            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()
            self.assertEqual(readiness["models"][0]["reason"]["code"], "COMPONENT_MISSING")

        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            manifest = build_valid_bundle(bundle_dir)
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
            build_valid_bundle(bundle_dir)
            (bundle_dir / "preprocessor.json").write_bytes(b"corrupt non-json bytes")
            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()
            self.assertEqual(readiness["models"][0]["reason"]["code"], "COMPONENT_DIGEST_MISMATCH")

        # Tampered LR digest only disables LR
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_bundle(bundle_dir)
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
                    manifest = build_valid_bundle(bundle_dir)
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
            manifest = build_valid_bundle(bundle_dir)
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
            samples_dir = tmp_path / "samples"
            manifest = build_valid_bundle(bundle_dir, model_version="lr-fixture-1")
            write_valid_sample_pack(samples_dir, manifest)

            with make_client(bundle_dir, db_path=db_path, samples_dir=samples_dir) as client:
                db_path.unlink()
                readiness_res = client.get("/api/v1/readiness")

            self.assertEqual(readiness_res.status_code, 200)
            readiness = readiness_res.json()
            self.assertEqual(readiness["service"]["status"], "ready")
            self.assertEqual(readiness["storage"]["status"], "unavailable")
            self.assertEqual(readiness["storage"]["reason"]["code"], "STORAGE_UNAVAILABLE")
            self.assertEqual(readiness["sample_pack"], {"status": "ready", "reason": None})
            self.assertEqual(readiness["models"][0]["status"], "ready")
            self.assertEqual(readiness["models"][0]["model_version"], "lr-fixture-1")

    def test_readiness_checks_preserve_existing_saved_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            db_path = tmp_path / "prism.sqlite3"
            manifest = build_valid_bundle(bundle_dir)
            initialize_database(db_path)
            with connect_database(db_path) as connection:
                connection.execute(
                    "INSERT INTO requests (request_id, analyzed_at, mode, model_id, model_revision, provider, "
                    "classification, class_id, confidence, inference_time_ms, request_text) "
                    "VALUES ('req_readiness', '2026-01-01T00:00:00Z', 'manual', 'logistic_regression', "
                    "'lr-fixture-1', 'trained', 'normal', 'normal', 0.9, 1.0, 'GET /saved HTTP/1.1')"
                )

            with make_client(bundle_dir, db_path=db_path) as client:
                for _ in range(2):
                    self.assertEqual(client.get("/api/v1/readiness").status_code, 200)

            with connect_database(db_path) as connection:
                saved_rows = connection.execute(
                    "SELECT request_id, request_text FROM requests WHERE request_id = 'req_readiness'"
                ).fetchall()
            self.assertEqual([tuple(row) for row in saved_rows], [("req_readiness", "GET /saved HTTP/1.1")])

    def test_missing_logistic_regression_artifact_only_disables_logistic_regression(self):
        # Missing logistic_regression.npz file on disk
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_bundle(bundle_dir)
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
            manifest = build_valid_bundle(bundle_dir)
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
                    build_valid_bundle(bundle_dir)
                    _rewrite_manifest_model_bytes(
                        bundle_dir,
                        "logistic_regression",
                        "logistic_regression.npz",
                        payload_bytes,
                        model_version="lr-fixture-1",
                    )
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
            build_valid_bundle(bundle_dir, model_version="lr-rev-1")

            with make_client(bundle_dir, db_path=db_path) as client:
                first = client.get("/api/v1/models").json()
                build_valid_bundle(bundle_dir, model_version="lr-rev-2")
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
                build_valid_bundle(bundle_dir)
                _rewrite_manifest_model_bytes(
                    bundle_dir,
                    "logistic_regression",
                    "logistic_regression.npz",
                    b"corrupt-zip",
                    model_version="lr-fixture-1",
                )
                with make_client(bundle_dir) as client:
                    readiness = client.get("/api/v1/readiness").json()
                self.assertNotIn(str(tmp_path), json.dumps(readiness))
        finally:
            logger.removeHandler(handler)
        self.assertNotIn(str(tmp_path), "\n".join(captured))

    def test_valid_decision_tree_fixture_is_ready_in_discovery_and_readiness(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_bundle(
                bundle_dir,
                model_version="lr-fixture-1",
                decision_tree=default_decision_tree_arrays(),
                tree_version="dt-fixture-9",
            )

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
                            "status": "ready",
                            "model_version": "dt-fixture-9",
                            "source": "trained",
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
            self.assertEqual(readiness["models"][1]["status"], "ready")
            self.assertEqual(readiness["models"][1]["model_version"], "dt-fixture-9")
            self.assertEqual(readiness["models"][1]["source"], "trained")
            self.assertIsNone(readiness["models"][1]["reason"])
            self.assertEqual(readiness["models"][2]["reason"]["code"], "MODEL_ARTIFACT_MISSING")

    def test_malformed_decision_tree_only_disables_decision_tree_while_lr_stays_ready(self):
        feature_count = len(FEATURE_NAMES)

        def npz_bytes(**arrays: np.ndarray) -> bytes:
            buf = io.BytesIO()
            np.savez(buf, **arrays)
            return buf.getvalue()

        valid = default_decision_tree_arrays()

        # Missing required array
        missing_arr = {k: v for k, v in valid.items() if k != "class_counts"}
        # Wrong dtype on threshold
        bad_dtype = {**valid, "threshold": valid["threshold"].astype(np.float32)}
        # Non-finite threshold
        nan_threshold = {**valid, "threshold": np.array([np.inf, 0.0, 0.0], dtype=np.float64)}
        # Unpaired leaf sentinel
        unpaired_leaf = {**valid, "right_child": np.array([2, 0, -1], dtype=np.int64)}
        # Out-of-bounds child index
        oob_child = {**valid, "right_child": np.array([9, -1, -1], dtype=np.int64)}
        # Out-of-bounds internal feature index
        oob_feature = {**valid, "feature_index": np.array([feature_count, -1, -1], dtype=np.int64)}
        # Cycle in tree graph
        cycle = {
            **valid,
            "feature_index": np.array([0, 0, -1], dtype=np.int64),
            "left_child": np.array([1, 0, -1], dtype=np.int64),
            "right_child": np.array([2, 2, -1], dtype=np.int64),
        }
        # Unreachable node
        unreachable = {
            "feature_index": np.array([0, -1, -1, -1], dtype=np.int64),
            "threshold": np.array([0.0, 0.0, 0.0, 0.0], dtype=np.float64),
            "left_child": np.array([1, -1, -1, -1], dtype=np.int64),
            "right_child": np.array([2, -1, -1, -1], dtype=np.int64),
            "class_counts": np.array([[5, 5], [4, 1], [1, 4], [2, 2]], dtype=np.int64),
        }
        # Zero leaf class distribution
        zero_leaf = {
            **valid,
            "class_counts": np.array([[5, 5], [0, 0], [1, 4]], dtype=np.int64),
        }
        # Pickled object array
        obj_thresh = np.empty((3,), dtype=object)
        obj_thresh.fill("bad")
        pickled = {**valid, "threshold": obj_thresh}

        cases = [
            ("missing_array", npz_bytes(**missing_arr)),
            ("bad_dtype", npz_bytes(**bad_dtype)),
            ("inf_threshold", npz_bytes(**nan_threshold)),
            ("unpaired_leaf", npz_bytes(**unpaired_leaf)),
            ("oob_child", npz_bytes(**oob_child)),
            ("oob_feature", npz_bytes(**oob_feature)),
            ("cycle", npz_bytes(**cycle)),
            ("unreachable", npz_bytes(**unreachable)),
            ("zero_leaf", npz_bytes(**zero_leaf)),
            ("pickled_object", npz_bytes(**pickled)),
            ("corrupt_archive", b"not-a-zip"),
        ]

        for label, payload in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmp:
                    tmp_path = Path(tmp)
                    bundle_dir = tmp_path / "bundle_v1"
                    build_valid_bundle(
                        bundle_dir,
                        model_version="lr-still-ready",
                        decision_tree=valid,
                        tree_version="dt-broken",
                    )
                    _rewrite_manifest_model_bytes(
                        bundle_dir,
                        "decision_tree",
                        "decision_tree.npz",
                        payload,
                        model_version="dt-broken",
                    )

                    with make_client(bundle_dir) as client:
                        models_res = client.get("/api/v1/models")
                        readiness_res = client.get("/api/v1/readiness")

                    self.assertEqual(models_res.status_code, 200)
                    models = models_res.json()["models"]
                    self.assertEqual(models[0]["status"], "ready")
                    self.assertEqual(models[0]["model_version"], "lr-still-ready")
                    self.assertEqual(models[0]["source"], "trained")

                    self.assertEqual(models[1]["status"], "unavailable")
                    self.assertIsNone(models[1]["model_version"])
                    self.assertIsNone(models[1]["source"])

                    readiness = readiness_res.json()
                    self.assertEqual(readiness["models"][0]["status"], "ready")
                    self.assertEqual(readiness["models"][1]["status"], "unavailable")
                    self.assertEqual(readiness["models"][1]["reason"]["code"], "MODEL_ARTIFACT_INVALID")
                    self.assertNotIn(str(tmp_path), readiness["models"][1]["reason"]["message"])
                    self.assertNotIn("Traceback", readiness["models"][1]["reason"]["message"])

    def test_missing_or_tampered_decision_tree_keeps_logistic_regression_ready(self):
        # Missing decision_tree.npz on disk
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_bundle(
                bundle_dir,
                model_version="lr-ready-1",
                decision_tree=default_decision_tree_arrays(),
                tree_version="dt-missing-file",
            )
            (bundle_dir / "decision_tree.npz").unlink()
            with make_client(bundle_dir) as client:
                models_res = client.get("/api/v1/models")
                readiness_res = client.get("/api/v1/readiness")

            models = models_res.json()["models"]
            self.assertEqual(models[0]["status"], "ready")
            self.assertEqual(models[0]["model_version"], "lr-ready-1")
            self.assertEqual(models[1]["status"], "unavailable")
            self.assertIsNone(models[1]["model_version"])
            self.assertIsNone(models[1]["source"])
            readiness = readiness_res.json()
            self.assertEqual(readiness["models"][1]["reason"]["code"], "MODEL_ARTIFACT_MISSING")

        # Tampered decision_tree.npz digest
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_bundle(
                bundle_dir,
                model_version="lr-ready-2",
                decision_tree=default_decision_tree_arrays(),
                tree_version="dt-bad-digest",
            )
            (bundle_dir / "decision_tree.npz").write_bytes(b"tampered bytes")
            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()

            self.assertEqual(readiness["models"][0]["status"], "ready")
            self.assertEqual(readiness["models"][1]["status"], "unavailable")
            self.assertEqual(readiness["models"][1]["reason"]["code"], "COMPONENT_DIGEST_MISMATCH")

    def test_valid_ann_and_all_three_trained_models_ready_in_discovery_and_readiness(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_bundle(
                bundle_dir,
                model_version="lr-fixture-1",
                decision_tree=default_decision_tree_arrays(),
                tree_version="dt-fixture-9",
                ann=default_ann_arrays(),
                ann_version="ann-fixture-3",
            )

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
                            "status": "ready",
                            "model_version": "dt-fixture-9",
                            "source": "trained",
                        },
                        {
                            "model_id": "ann",
                            "status": "ready",
                            "model_version": "ann-fixture-3",
                            "source": "trained",
                        },
                    ]
                },
            )

            self.assertEqual(readiness_res.status_code, 200)
            self.assertEqual(readiness_res.headers["cache-control"], "no-store")
            readiness = readiness_res.json()
            self.assertEqual(readiness["service"], {"status": "ready", "reason": None})
            self.assertEqual(readiness["storage"], {"status": "ready", "reason": None})
            for idx, (model_id, version) in enumerate(
                [
                    ("logistic_regression", "lr-fixture-1"),
                    ("decision_tree", "dt-fixture-9"),
                    ("ann", "ann-fixture-3"),
                ]
            ):
                self.assertEqual(readiness["models"][idx]["model_id"], model_id)
                self.assertEqual(readiness["models"][idx]["status"], "ready")
                self.assertEqual(readiness["models"][idx]["model_version"], version)
                self.assertEqual(readiness["models"][idx]["source"], "trained")
                self.assertIsNone(readiness["models"][idx]["reason"])

    def test_malformed_ann_only_disables_ann_while_lr_and_dt_stay_ready(self):
        feature_count = len(FEATURE_NAMES)
        class_count = 2

        def npz_bytes(**arrays: np.ndarray) -> bytes:
            buf = io.BytesIO()
            np.savez(buf, **arrays)
            return buf.getvalue()

        valid = default_ann_arrays(feature_count=feature_count, hidden_width=4, class_count=class_count)

        missing_arr = {k: v for k, v in valid.items() if k != "output_bias"}
        wrong_name = {**valid}
        wrong_name["W1"] = wrong_name.pop("hidden_weights")
        zero_hidden = default_ann_arrays(feature_count=feature_count, hidden_width=0, class_count=class_count)
        bad_feature_shape = {**valid, "hidden_weights": np.zeros((feature_count - 1, 4), dtype=np.float64)}
        bad_hidden_mismatch = {**valid, "hidden_bias": np.zeros((5,), dtype=np.float64)}
        bad_class_shape = {**valid, "output_weights": np.zeros((4, class_count + 1), dtype=np.float64)}
        bad_dtype = {**valid, "hidden_weights": valid["hidden_weights"].astype(np.float32)}
        nan_weights = {**valid, "output_weights": np.full((4, class_count), np.nan, dtype=np.float64)}
        inf_bias = {**valid, "hidden_bias": np.array([0.0, np.inf, 0.0, 0.0], dtype=np.float64)}
        obj_arr = np.empty((4, class_count), dtype=object)
        obj_arr.fill("bad")
        pickled = {**valid, "output_weights": obj_arr}

        cases = [
            ("missing_array", npz_bytes(**missing_arr)),
            ("wrong_name", npz_bytes(**wrong_name)),
            ("zero_hidden_width", npz_bytes(**zero_hidden)),
            ("bad_feature_shape", npz_bytes(**bad_feature_shape)),
            ("bad_hidden_mismatch", npz_bytes(**bad_hidden_mismatch)),
            ("bad_class_shape", npz_bytes(**bad_class_shape)),
            ("bad_dtype", npz_bytes(**bad_dtype)),
            ("nan_weights", npz_bytes(**nan_weights)),
            ("inf_bias", npz_bytes(**inf_bias)),
            ("pickled_object", npz_bytes(**pickled)),
            ("corrupt_archive", b"not-a-zip"),
        ]

        for label, payload in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmp:
                    tmp_path = Path(tmp)
                    bundle_dir = tmp_path / "bundle_v1"
                    build_valid_bundle(
                        bundle_dir,
                        model_version="lr-still-ready",
                        decision_tree=default_decision_tree_arrays(),
                        tree_version="dt-still-ready",
                        ann=valid,
                        ann_version="ann-broken",
                    )
                    _rewrite_manifest_model_bytes(
                        bundle_dir,
                        "ann",
                        "ann.npz",
                        payload,
                        model_version="ann-broken",
                    )

                    with make_client(bundle_dir) as client:
                        models_res = client.get("/api/v1/models")
                        readiness_res = client.get("/api/v1/readiness")

                    self.assertEqual(models_res.status_code, 200)
                    models = models_res.json()["models"]
                    self.assertEqual(models[0]["status"], "ready")
                    self.assertEqual(models[0]["model_version"], "lr-still-ready")
                    self.assertEqual(models[0]["source"], "trained")

                    self.assertEqual(models[1]["status"], "ready")
                    self.assertEqual(models[1]["model_version"], "dt-still-ready")
                    self.assertEqual(models[1]["source"], "trained")

                    self.assertEqual(models[2]["status"], "unavailable")
                    self.assertIsNone(models[2]["model_version"])
                    self.assertIsNone(models[2]["source"])

                    readiness = readiness_res.json()
                    self.assertEqual(readiness["models"][0]["status"], "ready")
                    self.assertEqual(readiness["models"][1]["status"], "ready")
                    self.assertEqual(readiness["models"][2]["status"], "unavailable")
                    self.assertEqual(readiness["models"][2]["reason"]["code"], "MODEL_ARTIFACT_INVALID")
                    self.assertNotIn(str(tmp_path), readiness["models"][2]["reason"]["message"])
                    self.assertNotIn("Traceback", readiness["models"][2]["reason"]["message"])

    def test_missing_or_tampered_ann_keeps_logistic_regression_ready(self):
        # Missing ann.npz on disk
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_bundle(
                bundle_dir,
                model_version="lr-ready-1",
                ann=default_ann_arrays(),
                ann_version="ann-missing-file",
            )
            (bundle_dir / "ann.npz").unlink()
            with make_client(bundle_dir) as client:
                models_res = client.get("/api/v1/models")
                readiness_res = client.get("/api/v1/readiness")

            models = models_res.json()["models"]
            self.assertEqual(models[0]["status"], "ready")
            self.assertEqual(models[0]["model_version"], "lr-ready-1")
            self.assertEqual(models[2]["status"], "unavailable")
            self.assertIsNone(models[2]["model_version"])
            self.assertIsNone(models[2]["source"])
            readiness = readiness_res.json()
            self.assertEqual(readiness["models"][2]["reason"]["code"], "MODEL_ARTIFACT_MISSING")

        # Tampered ann.npz digest
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            build_valid_bundle(
                bundle_dir,
                model_version="lr-ready-2",
                ann=default_ann_arrays(),
                ann_version="ann-bad-digest",
            )
            (bundle_dir / "ann.npz").write_bytes(b"tampered bytes")
            with make_client(bundle_dir) as client:
                readiness = client.get("/api/v1/readiness").json()

            self.assertEqual(readiness["models"][0]["status"], "ready")
            self.assertEqual(readiness["models"][2]["status"], "unavailable")
            self.assertEqual(readiness["models"][2]["reason"]["code"], "COMPONENT_DIGEST_MISMATCH")


if __name__ == "__main__":
    unittest.main()
