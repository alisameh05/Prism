"""Exercise installed benchmark identity and validation through the FastAPI lifespan."""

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
        self.write_evidence_text(json.dumps(payload))

    def write_evidence_text(self, serialized):
        self.evidence.write_text(serialized, encoding="utf-8")
        update_benchmark_digest(self.bundle)

    def validation_artifact(self):
        artifact = json.loads(self.evidence.read_bytes())
        artifact["validation"] = {
            model_id: {
                "dataset_revision": artifact["dataset_revision"],
                "split_id": "split-val-1",
                "sample_count": 32,
                "model_version": artifact["models"][model_id]["model_version"],
                "protocol": {
                    "class_ids": [entry["class_id"] for entry in artifact["classes"]],
                    "averaging": "macro",
                    "undefined_class": "zero",
                },
                "measurement_conditions": {
                    "hardware": "Fixture CPU",
                    "software_versions": {"python": "3.13", "numpy": "2.4.4"},
                    "timing_protocol": "Mean elapsed time for preprocessing and prediction",
                    "timing_sample_count": 32,
                },
                "macro_f1": score,
                "false_positive_rate": 0,
                "attack_recall": None,
                "inference_latency_ms": 0.125,
                "metric_reasons": {"attack_recall": "NO_ATTACK_SAMPLES"},
            }
            for model_id, score in zip(MODEL_IDS, (0.75, 0.875, 0.625), strict=True)
        }
        return artifact

    def test_validation_recommends_unique_leader_with_measurements_and_provenance(self):
        artifact = self.validation_artifact()
        artifact["validation"]["logistic_regression"]["attack_recall"] = 0.625
        del artifact["validation"]["logistic_regression"]["metric_reasons"]
        self.write_evidence(artifact)
        body = self.read_benchmark()
        self.assertTrue(body["current_recommendation_available"])
        self.assertEqual(body["recommendation"], {"recommended_model_ids": ["decision_tree"], "reason": None})
        readings = body["measurements"]["validation"]
        self.assertEqual(set(readings), set(MODEL_IDS))
        self.assertEqual(readings["logistic_regression"]["attack_recall"], 0.625)
        self.assertEqual(readings["decision_tree"], {
            **artifact["validation"]["decision_tree"],
            "metric_reasons": {"attack_recall": {
                "code": "NO_ATTACK_SAMPLES", "message": "No malicious reference samples were measured.",
            }},
        })

    def read_benchmark(self):
        with make_client(self.bundle) as client:
            response = client.get(BENCHMARK)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        published_api_validator("BenchmarkResponse").validate(body)
        return body

    def assert_recommendation_unavailable(self, body, code):
        self.assertFalse(body["current_recommendation_available"])
        self.assertEqual(body["recommendation"]["recommended_model_ids"], [])
        self.assertEqual(body["recommendation"]["reason"]["code"], code)
        published_api_validator("ReadinessReason").validate(body["recommendation"]["reason"])

    def test_tied_validation_leaders_use_model_id_order(self):
        artifact = self.validation_artifact()
        for scores, leaders in (
            ((0.875, 0.625, 0.875), ["logistic_regression", "ann"]),
            ((0, 0, 0), list(MODEL_IDS)),
        ):
            with self.subTest(scores=scores):
                for model_id, score in zip(MODEL_IDS, scores, strict=True):
                    artifact["validation"][model_id]["macro_f1"] = score
                artifact["validation"] = dict(reversed(list(artifact["validation"].items())))
                self.write_evidence(artifact)
                body = self.read_benchmark()
                self.assertTrue(body["current_recommendation_available"])
                self.assertEqual(body["recommendation"]["recommended_model_ids"], leaders)

    def test_validation_rank_uses_stored_precision_even_when_display_values_tie(self):
        artifact = self.validation_artifact()
        for case, stored_score in (("display rounding", "0.750001"), ("binary64 rounding", "0.75000000000000000001")):
            with self.subTest(case=case):
                serialized = json.dumps(artifact).replace('"macro_f1": 0.875', f'"macro_f1": {stored_score}')
                self.write_evidence_text(serialized)
                body = self.read_benchmark()
                readings = body["measurements"]["validation"]
                self.assertEqual(round(readings["logistic_regression"]["macro_f1"], 3), 0.750)
                self.assertEqual(round(readings["decision_tree"]["macro_f1"], 3), 0.750)
                self.assertEqual(body["recommendation"]["recommended_model_ids"], ["decision_tree"])

    def test_held_out_leader_does_not_determine_validation_recommendation(self):
        artifact = self.validation_artifact()
        artifact["held_out"] = {
            "split_id": "split-test-1",
            "models": {"logistic_regression": {"macro_f1": 0.94}, "decision_tree": {"macro_f1": 0.68}, "ann": {"macro_f1": 0.59}},
        }
        self.write_evidence(artifact)
        body = self.read_benchmark()
        self.assertTrue(body["current_recommendation_available"])
        self.assertEqual(body["recommendation"]["recommended_model_ids"], ["decision_tree"])

    def test_invalid_optional_metrics_are_null_and_only_safe_reasons_are_exposed(self):
        artifact = self.validation_artifact()
        artifact["validation"]["ann"].update(
            false_positive_rate=float("inf"), attack_recall=float("nan"), inference_latency_ms=0,
            metric_reasons={"false_positive_rate": "NO_NORMAL_SAMPLES", "attack_recall": "private artifact detail",
                            "inference_latency_ms": "NO_TIMING_SAMPLES"},
        )
        del artifact["validation"]["decision_tree"]["inference_latency_ms"]
        self.write_evidence(artifact)
        body = self.read_benchmark()
        self.assertTrue(body["current_recommendation_available"])
        readings = body["measurements"]["validation"]
        ann = readings["ann"]
        self.assertIsNone(ann["false_positive_rate"])
        self.assertIsNone(ann["attack_recall"])
        self.assertEqual(ann["inference_latency_ms"], 0)
        self.assertEqual(ann["metric_reasons"], {"false_positive_rate": {
            "code": "NO_NORMAL_SAMPLES", "message": "No legitimate reference samples were measured.",
        }})
        self.assertIsNone(readings["decision_tree"]["inference_latency_ms"])

    def test_out_of_range_numeric_literals_do_not_hide_neighboring_measurements(self):
        artifact = self.validation_artifact()
        artifact["held_out"] = {"sample_count": "held-out-placeholder"}
        serialized = json.dumps(artifact).replace('"held-out-placeholder"', "9" * 5000)
        self.write_evidence_text(serialized)
        self.assertTrue(self.read_benchmark()["current_recommendation_available"])

        self.write_evidence_text(serialized.replace('"macro_f1": 0.625', '"macro_f1": 1e99999999999999999999999'))
        body = self.read_benchmark()
        self.assert_recommendation_unavailable(body, "VALIDATION_UNAVAILABLE")
        readings = body["measurements"]["validation"]
        self.assertIsNone(readings["ann"]["macro_f1"])
        self.assertEqual(readings["decision_tree"]["macro_f1"], 0.875)

    def test_missing_or_incomparable_validation_withholds_recommendation_and_keeps_readable_rows(self):
        for case, field, value in (
            ("no model result", None, None),
            ("missing split", "split_id", None),
            ("malformed split", "split_id", 18),
            ("different split", "split_id", "split-val-previous"),
            ("different sample count", "sample_count", 31),
            ("missing protocol", "protocol", None),
            ("incomplete protocol", "protocol", {"averaging": "macro"}),
            ("class selection", "protocol", {"class_ids": ["normal"]}),
            ("class order", "protocol", {"class_ids": ["sql_injection", "normal"]}),
            ("averaging", "protocol", {"averaging": "weighted"}),
            ("undefined-class policy", "protocol", {"undefined_class": "exclude"}),
            ("missing macro F1", "macro_f1", None),
            ("NaN macro F1", "macro_f1", float("nan")),
            ("infinite macro F1", "macro_f1", float("inf")),
            ("invalid macro F1", "macro_f1", "0.84"),
        ):
            with self.subTest(case=case):
                artifact = self.validation_artifact()
                ann = artifact["validation"]["ann"]
                if field is None:
                    del artifact["validation"]["ann"]
                elif value is None:
                    del ann[field]
                elif field == "protocol" and case != "incomplete protocol":
                    ann[field].update(value)
                else:
                    ann[field] = value
                self.write_evidence(artifact)
                body = self.read_benchmark()
                self.assertTrue(body["evidence_is_current"])
                self.assert_recommendation_unavailable(body, "VALIDATION_UNAVAILABLE")
                readings = body["measurements"]["validation"]
                self.assertEqual(readings["logistic_regression"]["macro_f1"], 0.75)
                self.assertEqual(readings["decision_tree"]["macro_f1"], 0.875)
                if field is None:
                    self.assertNotIn("ann", readings)
                else:
                    self.assertEqual(readings["ann"]["model_version"], "ann-fixture-1")
                    if field == "macro_f1":
                        self.assertIsNone(readings["ann"]["macro_f1"])
                    if case in {"missing split", "malformed split", "missing protocol", "incomplete protocol"}:
                        self.assertIsNone(readings["ann"][field])
                    if case == "different split":
                        self.assertEqual(readings["ann"]["split_id"], "split-val-previous")
                    if case == "averaging":
                        self.assertEqual(readings["ann"]["protocol"]["averaging"], "weighted")

    def test_validation_revision_and_dataset_mismatches_keep_historical_measurements(self):
        for field, value in (("model_version", "ann-previous"), ("model_version", None), ("dataset_revision", "dataset-previous")):
            with self.subTest(field=field, value=value):
                artifact = self.validation_artifact()
                if value is None:
                    del artifact["validation"]["ann"][field]
                else:
                    artifact["validation"]["ann"][field] = value
                self.write_evidence(artifact)
                body = self.read_benchmark()
                self.assertTrue(body["evidence_is_current"])
                self.assert_recommendation_unavailable(body, "BENCHMARK_IDENTITY_MISMATCH")
                readings = body["measurements"]["validation"]
                self.assertEqual(readings["ann"][field], value)
                self.assertEqual(readings["decision_tree"]["macro_f1"], 0.875)

    def test_validation_split_cannot_share_an_id_with_training_or_held_out(self):
        artifact = self.validation_artifact()
        manifest = json.loads(self.manifest.read_bytes())
        for partition in ("train", "test"):
            with self.subTest(partition=partition):
                split_id = manifest["split_ids"][partition]
                manifest["split_ids"]["validation"] = split_id
                self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
                for row in artifact["validation"].values():
                    row["split_id"] = split_id
                self.write_evidence(artifact)
                body = self.read_benchmark()
                self.assert_recommendation_unavailable(body, "VALIDATION_UNAVAILABLE")
                self.assertEqual(body["measurements"]["validation"]["decision_tree"]["split_id"], split_id)

    def assert_stale_models(self, body, *current_model_ids):
        published_api_validator("BenchmarkResponse").validate(body)
        self.assertFalse(body["evidence_is_current"])
        self.assert_recommendation_unavailable(body, "BENCHMARK_IDENTITY_MISMATCH")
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
        self.assert_recommendation_unavailable(body, "VALIDATION_UNAVAILABLE")
        self.assertIsNone(body["measurements"])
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
        self.write_evidence(self.validation_artifact())
        original_manifest = json.loads(self.manifest.read_bytes())
        with make_client(self.bundle) as client:
            original = client.get(BENCHMARK).json()
            self.assertTrue(original["evidence_is_current"])
            self.assertTrue(original["current_recommendation_available"])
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
            self.assertEqual(body["measurements"]["validation"]["logistic_regression"]["model_version"], "lr-fixture-1")
            self.assertEqual(body["measurements"]["validation"]["decision_tree"]["macro_f1"], 0.875)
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
        artifact = self.validation_artifact()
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
        self.assertEqual(body["measurements"]["validation"]["ann"]["model_version"], "ann-fixture-1")
        self.assertEqual(body["measurements"]["validation"]["decision_tree"]["macro_f1"], 0.875)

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
        artifact = self.validation_artifact()
        mock_revision = "mock-ann-v1"
        artifact["models"]["ann"]["model_version"] = mock_revision
        artifact["validation"]["ann"]["model_version"] = mock_revision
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
                self.assertEqual(body["measurements"]["validation"]["decision_tree"]["macro_f1"], 0.875)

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
