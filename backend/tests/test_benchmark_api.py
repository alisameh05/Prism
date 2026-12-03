"""Exercise the installed benchmark identity through the FastAPI lifespan."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.tests.api_contract import published_api_validator
from backend.tests.test_bundle_and_readiness import (
    build_valid_bundle,
    default_ann_arrays,
    default_decision_tree_arrays,
    make_client,
    update_benchmark_digest,
    write_valid_benchmark_evidence,
)


BENCHMARK = "/api/v1/benchmark"
READINESS = "/api/v1/readiness"
MODELS = "/api/v1/models"
MODEL_IDS = ("logistic_regression", "decision_tree", "ann")


class BenchmarkApiTests(unittest.TestCase):
    def setUp(self):
        self.bundle = Path(self.enterContext(TemporaryDirectory())) / "bundle"
        manifest = build_valid_bundle(
            self.bundle, decision_tree=default_decision_tree_arrays(), ann=default_ann_arrays()
        )
        self.evidence = write_valid_benchmark_evidence(self.bundle, manifest)
        self.manifest = self.bundle / "manifest.json"

    def write_evidence(self, payload):
        self.evidence.write_text(json.dumps(payload), encoding="utf-8")
        update_benchmark_digest(self.bundle)

    def assert_stale_models(self, body, *current_model_ids):
        published_api_validator("BenchmarkResponse").validate(body)
        self.assertFalse(body["evidence_is_current"])
        self.assertFalse(body["current_recommendation_available"])
        self.assertEqual(
            {model_id: entry["evidence_is_current"] for model_id, entry in body["models"].items()},
            {model_id: model_id in current_model_ids for model_id in MODEL_IDS},
        )

    def assert_unavailable_readiness(self, client):
        state = client.get(READINESS).json()["benchmark_evidence"]
        self.assertEqual(state["status"], "unavailable")
        self.assertEqual(state["reason"]["code"], "EVIDENCE_UNAVAILABLE")
        return state["reason"]

    def test_current_identity_only_evidence(self):
        with make_client(self.bundle) as client:
            response = client.get(BENCHMARK)
            readiness = client.get(READINESS).json()

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        body = response.json()
        published_api_validator("BenchmarkResponse").validate(body)
        artifact = json.loads(self.evidence.read_bytes())
        self.assertEqual({key: body[key] for key in artifact if key != "models"}, {
            key: value for key, value in artifact.items() if key != "models"
        })
        self.assertTrue(body["evidence_is_current"])
        self.assertFalse(body["current_recommendation_available"])
        self.assertIsNone(body["measurements"])
        self.assertIsNone(body["recommendation"])
        self.assertEqual(readiness["benchmark_evidence"], {"status": "ready", "reason": None})
        for model_id, revision in (
            ("logistic_regression", "lr-fixture-1"), ("decision_tree", "dt-fixture-1"), ("ann", "ann-fixture-1")
        ):
            with self.subTest(model=model_id):
                model = body["models"][model_id]
                self.assertEqual(model["source"], "trained")
                self.assertEqual(model["model_version"], revision)
                self.assertEqual(model["installed_revision"], revision)
                self.assertEqual(model["evidence_revision"], revision)
                self.assertTrue(model["evidence_is_current"])

    def test_benchmark_reads_manifest_relative_path(self):
        nested = self.bundle / "evidence" / "identity.json"
        nested.parent.mkdir()
        self.evidence.rename(nested)
        manifest = json.loads(self.manifest.read_bytes())
        manifest["benchmark"]["path"] = "evidence/identity.json"
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        with make_client(self.bundle) as client:
            response = client.get(BENCHMARK)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["evidence_is_current"])

    def test_replacement_revision_is_installed_only_after_restart(self):
        original_manifest = json.loads(self.manifest.read_bytes())
        with make_client(self.bundle) as client:
            original = client.get(BENCHMARK).json()
            self.assertTrue(original["evidence_is_current"])
            original_manifest["models"]["logistic_regression"]["model_version"] = "lr-fixture-2"
            self.manifest.write_text(json.dumps(original_manifest), encoding="utf-8")
            self.assertEqual(client.get(BENCHMARK).json(), original)

        with make_client(self.bundle) as restarted:
            response = restarted.get(BENCHMARK)
            self.assertEqual(response.status_code, 200, response.text)
            body = response.json()
            self.assertEqual(body["split_id"], "split-test-1")
            self.assertEqual(body["models"]["logistic_regression"]["installed_revision"], "lr-fixture-2")
            self.assertEqual(body["models"]["logistic_regression"]["evidence_revision"], "lr-fixture-1")
            self.assert_stale_models(body, "decision_tree", "ann")
            self.assert_unavailable_readiness(restarted)

            # An artifact changed in place cannot replace the verified startup evidence.
            self.evidence.write_bytes(b"bad evidence")
            self.assertEqual(restarted.get(BENCHMARK).json(), body)

        with make_client(self.bundle) as restarted:
            self.assertEqual(restarted.get(BENCHMARK).status_code, 503)

    def test_shared_identity_mismatches_preserve_order_and_provenance(self):
        artifact = json.loads(self.evidence.read_bytes())
        class_definitions = [dict(entry) for entry in artifact["classes"]]
        class_definitions[1]["display_label"] = "Historical display label"
        for field, historical in (
            ("bundle_id", "bundle-previous"),
            ("dataset_revision", "fixture-ds-previous"),
            ("feature_schema_version", 2),
            ("feature_names", artifact["feature_names"][::-1]),
            ("label_schema_version", 2),
            ("classes", artifact["classes"][::-1]),
            ("classes", class_definitions),
            ("split_id", "split-test-previous"),
        ):
            with self.subTest(field=field):
                self.write_evidence({**artifact, field: historical})
                with make_client(self.bundle) as client:
                    response = client.get(BENCHMARK)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()[field], historical)
                    self.assert_stale_models(response.json())
                    self.assert_unavailable_readiness(client)

    def test_missing_evidence_revision_is_null_and_other_models_stay_current(self):
        artifact = json.loads(self.evidence.read_bytes())
        del artifact["models"]["ann"]
        self.write_evidence(artifact)
        with make_client(self.bundle) as client:
            response = client.get(BENCHMARK)
            self.assertEqual(response.status_code, 200, response.text)
            self.assert_unavailable_readiness(client)
        body = response.json()
        self.assertEqual(body["models"]["ann"]["installed_revision"], "ann-fixture-1")
        self.assertIsNone(body["models"]["ann"]["evidence_revision"])
        self.assert_stale_models(body, "logistic_regression", "decision_tree")

    def test_verified_evidence_remains_readable_when_shared_artifacts_are_unavailable(self):
        (self.bundle / "preprocessor.json").unlink()
        with make_client(self.bundle) as client:
            response = client.get(BENCHMARK)
            self.assertEqual(response.status_code, 200, response.text)
            self.assert_unavailable_readiness(client)
            self.assertTrue(all(model["status"] == "unavailable" for model in client.get(MODELS).json()["models"]))
        body = response.json()
        self.assertEqual(body["bundle_id"], "bundle-fixture-1")
        self.assertIsNone(body["models"]["ann"]["installed_revision"])
        self.assertEqual(body["models"]["ann"]["evidence_revision"], "ann-fixture-1")
        self.assert_stale_models(body)

    def test_unavailable_and_mock_models_cannot_satisfy_trained_evidence(self):
        artifact = json.loads(self.evidence.read_bytes())
        mock_revision = "mock-ann-v1"
        artifact["models"]["ann"]["model_version"] = mock_revision
        self.write_evidence(artifact)
        (self.bundle / "ann.npz").unlink()
        for allow_mocks, installed_revision in ((None, None), ("true", mock_revision)):
            with self.subTest(allow_mocks=allow_mocks), make_client(self.bundle, allow_mocks=allow_mocks) as client:
                response = client.get(BENCHMARK)
                self.assertEqual(response.status_code, 200, response.text)
                self.assert_unavailable_readiness(client)
                body = response.json()
                self.assertEqual(body["models"]["ann"]["installed_revision"], installed_revision)
                self.assertEqual(body["models"]["ann"]["evidence_revision"], mock_revision)
                self.assert_stale_models(body, "logistic_regression", "decision_tree")

    def test_unreadable_evidence_is_independent_of_inference_storage_and_saved_reads(self):
        manifest = json.loads(self.manifest.read_bytes())
        evidence_bytes = self.evidence.read_bytes()
        (self.bundle.parent / "outside-benchmark.json").write_bytes(evidence_bytes)
        artifact = json.loads(evidence_bytes)
        duplicate_classes = [artifact["classes"][0], artifact["classes"][0]]
        invalid_cases = {
            "missing file": None,
            "bad digest": evidence_bytes + b"\n",
            "malformed JSON": b"{ private artifact detail",
            "invalid UTF-8": b"\xff",
            "nonobject JSON": b"[]",
            "wrong identity type": json.dumps({**artifact, "dataset_revision": 1}).encode(),
            "missing field": json.dumps({key: value for key, value in artifact.items() if key != "models"}).encode(),
            "unsupported schema": json.dumps({**artifact, "benchmark_schema_version": 2}).encode(),
            "duplicate class": json.dumps({**artifact, "classes": duplicate_classes}).encode(),
            "null model identity": json.dumps({**artifact, "models": {**artifact["models"], "ann": None}}).encode(),
            "unknown section": json.dumps({**artifact, "unknown": {}}).encode(),
            "wrong split kind": json.dumps({**artifact, "evaluation_split": "validation"}).encode(),
        }
        for case, content in (
            ("missing manifest reference", evidence_bytes),
            ("out-of-root path", evidence_bytes),
            *invalid_cases.items(),
        ):
            with self.subTest(case=case):
                current_manifest = {**manifest, "benchmark": dict(manifest["benchmark"])}
                if case == "missing manifest reference":
                    del current_manifest["benchmark"]
                if case == "out-of-root path":
                    current_manifest["benchmark"]["path"] = "../outside-benchmark.json"
                self.manifest.write_text(json.dumps(current_manifest), encoding="utf-8")
                if content is None:
                    self.evidence.unlink()
                else:
                    self.evidence.write_bytes(content)
                    if case in invalid_cases and case != "bad digest":
                        update_benchmark_digest(self.bundle)

                with make_client(self.bundle) as client:
                    response = client.get(BENCHMARK)
                    self.assertEqual(response.status_code, 503, response.text)
                    self.assertEqual(response.headers["cache-control"], "no-store")
                    reason = self.assert_unavailable_readiness(client)
                    published_api_validator("ApiError").validate(response.json())
                    self.assertEqual(response.json(), {"error": reason})
                    self.assertEqual(reason["message"], "Benchmark evidence is not verified for the installed trained bundle.")
                    self.assertTrue(all(model["status"] == "ready" for model in client.get(MODELS).json()["models"]))
                    self.assertEqual(client.get(READINESS).json()["storage"]["status"], "ready")
                    prediction = client.post("/api/v1/predictions", json={
                        "model_id": "logistic_regression",
                        "request_text": "GET /health HTTP/1.1\r\nHost: example.test\r\n\r\n",
                    })
                    self.assertEqual(prediction.status_code, 200, prediction.text)
                    receipt = prediction.json()["save_receipt"]
                    self.assertEqual(receipt["save_status"], "saved")
                    request_id = receipt["request_id"]
                    self.assertEqual(client.get(f"/api/v1/requests/{request_id}").status_code, 200)

    def test_nonloopback_host_is_rejected(self):
        with make_client(self.bundle) as client:
            response = client.get(BENCHMARK, headers={"Host": "example.test:8000"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "INVALID_HOST")
        self.assertEqual(response.headers["cache-control"], "no-store")
