"""Exercise installed benchmark evidence through the FastAPI lifespan."""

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

    def held_out_artifact(self):
        artifact = self.validation_artifact()
        class_ids = [entry["class_id"] for entry in artifact["classes"]]
        artifact["held_out"] = {
            model_id: {
                "dataset_revision": artifact["dataset_revision"],
                "split_id": artifact["split_id"],
                "sample_count": 4,
                "model_version": artifact["models"][model_id]["model_version"],
                "protocol": {
                    "id": "fixture-test-v1",
                    "class_ids": class_ids,
                    "averaging": {
                        "precision": "macro", "recall": "macro", "f1": "macro",
                        "macro_f1": "macro", "weighted_f1": "weighted",
                    },
                    "undefined_class": "zero",
                },
                "metrics": {
                    "accuracy": 0.75, "precision": 5 / 6, "recall": 0.75, "f1": 11 / 15,
                    "macro_f1": 11 / 15, "weighted_f1": 11 / 15,
                    "attack_false_positive_rate": 0, "attack_false_negative_rate": 0.5,
                },
                "per_class": [
                    {"class_id": class_ids[0], "support": 2, "metrics": {"precision": 2 / 3, "recall": 1, "f1": 0.8}},
                    {"class_id": class_ids[1], "support": 2, "metrics": {"precision": 1, "recall": 0.5, "f1": 2 / 3}},
                ],
                "confusion_matrix": {
                    "class_ids": class_ids,
                    "counts": [[2, 0], [1, 1]],
                    "row_shares": [[1, 0], [0.5, 0.5]],
                },
            }
            for model_id in MODEL_IDS
        }
        return artifact

    def test_current_held_out_comparison_preserves_measurements_and_class_order(self):
        self.write_evidence(self.held_out_artifact())
        body = self.read_benchmark()
        self.assertEqual(body["held_out_comparison"], {"status": "current", "reason": None})
        self.assertEqual(body["recommendation"]["recommended_model_ids"], ["decision_tree"])
        held_out = body["measurements"]["held_out"]
        self.assertEqual(set(held_out), set(MODEL_IDS))
        for model_id, revision in zip(MODEL_IDS, ("lr-fixture-1", "dt-fixture-1", "ann-fixture-1"), strict=True):
            with self.subTest(model=model_id):
                reading = held_out[model_id]
                self.assertEqual(reading["status"], "current")
                self.assertIsNone(reading["reason"])
                result = reading["result"]
                self.assertEqual(result["dataset_revision"], "fixture-ds-1")
                self.assertEqual(result["split_id"], "split-test-1")
                self.assertEqual(result["sample_count"], 4)
                self.assertEqual(result["model_version"], revision)
                self.assertEqual(result["protocol"]["id"], "fixture-test-v1")
                self.assertEqual(result["protocol"]["averaging"]["weighted_f1"], "weighted")
                self.assertEqual(result["metrics"]["attack_false_positive_rate"], 0)
                self.assertEqual(result["metrics"]["attack_false_negative_rate"], 0.5)
                self.assertEqual(result["metrics"]["accuracy"], 0.75)
                self.assertEqual(result["metric_reasons"], {})
                self.assertEqual([row["class_id"] for row in result["per_class"]], ["normal", "sql_injection"])
                self.assertEqual([row["support"] for row in result["per_class"]], [2, 2])
                self.assertEqual(result["per_class"][1]["metrics"], {"precision": 1, "recall": 0.5, "f1": 2 / 3})
                self.assertEqual(result["confusion_matrix"], {
                    "class_ids": ["normal", "sql_injection"],
                    "counts": [[2, 0], [1, 1]],
                    "row_shares": [[1, 0], [0.5, 0.5]],
                    "row_share_reasons": {},
                })

    def test_partial_held_out_comparison_keeps_independent_current_summary(self):
        artifact = self.held_out_artifact()
        del artifact["validation"]
        del artifact["held_out"]["ann"]
        self.write_evidence(artifact)
        body = self.read_benchmark()
        self.assert_held_out_status(body["held_out_comparison"], "unavailable", "HELD_OUT_UNAVAILABLE")
        self.assert_recommendation_unavailable(body, "VALIDATION_UNAVAILABLE")
        rows = body["measurements"]["held_out"]
        self.assertEqual(rows["logistic_regression"]["status"], "current")
        self.assertEqual(rows["ann"]["result"], None)
        self.assert_held_out_status(rows["ann"], "unavailable", "HELD_OUT_UNAVAILABLE")
        with make_client(self.bundle) as client:
            snapshot = client.app.state.registry.benchmark
            summary = snapshot.current_held_out_summary("logistic_regression")
            self.assertEqual(summary["model_version"], "lr-fixture-1")
            self.assertEqual(summary["split_id"], "split-test-1")
            self.assertEqual(summary["metrics"]["macro_f1"], 11 / 15)
            self.assertIsNone(snapshot.current_held_out_summary("ann"))

    def test_a_stale_held_out_revision_retains_its_original_provenance(self):
        for change_installed in (False, True):
            with self.subTest(change_installed=change_installed):
                artifact = self.held_out_artifact()
                if change_installed:
                    manifest = json.loads(self.manifest.read_bytes())
                    manifest["models"]["ann"]["model_version"] = "ann-fixture-2"
                    self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
                    historical_revision = "ann-fixture-1"
                else:
                    historical_revision = "ann-fixture-0"
                    artifact["held_out"]["ann"]["model_version"] = historical_revision
                self.write_evidence(artifact)
                body = self.read_benchmark()
                self.assert_held_out_status(body["held_out_comparison"], "historical", "HELD_OUT_IDENTITY_MISMATCH")
                rows = body["measurements"]["held_out"]
                self.assert_held_out_status(rows["ann"], "historical", "HELD_OUT_IDENTITY_MISMATCH")
                self.assertEqual(rows["ann"]["result"]["model_version"], historical_revision)
                self.assertEqual(rows["ann"]["result"]["dataset_revision"], "fixture-ds-1")
                self.assertEqual(rows["ann"]["result"]["metrics"]["accuracy"], 0.75)
                self.assertEqual(rows["decision_tree"]["status"], "current")
                with make_client(self.bundle) as client:
                    self.assertIsNone(client.app.state.registry.benchmark.current_held_out_summary("ann"))

    def test_different_split_or_protocol_leaves_other_held_out_rows_readable(self):
        for field, value, row_status in (
            ("split_id", "split-test-earlier", "historical"),
            ("protocol", {"id": "fixture-test-v2"}, "current"),
            ("protocol", {"undefined_class": "exclude"}, "current"),
        ):
            with self.subTest(field=field, value=value):
                artifact = self.held_out_artifact()
                row = artifact["held_out"]["ann"]
                if field == "protocol":
                    row[field].update(value)
                else:
                    row[field] = value
                self.write_evidence(artifact)
                body = self.read_benchmark()
                self.assert_held_out_status(body["held_out_comparison"], "unavailable", "HELD_OUT_INCOMPARABLE")
                rows = body["measurements"]["held_out"]
                self.assertEqual(rows["ann"]["status"], row_status)
                self.assertEqual(rows["ann"]["result"][field], row[field])
                self.assertEqual(rows["ann"]["result"]["sample_count"], 4)
                self.assertEqual(rows["decision_tree"]["status"], "current")

    def test_partial_held_out_provenance_preserves_readable_fields_and_measurements(self):
        artifact = self.held_out_artifact()
        row = artifact["held_out"]["ann"]
        del row["split_id"]
        row["protocol"]["averaging"]["recall"] = []
        self.write_evidence(artifact)
        body = self.read_benchmark()
        self.assert_held_out_status(body["held_out_comparison"], "unavailable", "HELD_OUT_UNAVAILABLE")
        reading = body["measurements"]["held_out"]["ann"]
        self.assert_held_out_status(reading, "unavailable", "HELD_OUT_UNAVAILABLE")
        protocol = reading["result"]["protocol"]
        self.assertEqual(protocol["id"], "fixture-test-v1")
        self.assertEqual(protocol["class_ids"], ["normal", "sql_injection"])
        self.assertEqual(protocol["averaging"]["precision"], "macro")
        self.assertIsNone(protocol["averaging"]["recall"])
        self.assertIsNone(reading["result"]["split_id"])
        self.assertEqual(reading["result"]["model_version"], "ann-fixture-1")
        self.assertEqual(reading["result"]["metrics"]["accuracy"], 0.75)

    def test_unknown_held_out_fields_leave_known_evidence_readable(self):
        for section in ("result", "protocol", "averaging"):
            with self.subTest(section=section):
                artifact = self.held_out_artifact()
                row = artifact["held_out"]["ann"]
                containers = {"result": row, "protocol": row["protocol"], "averaging": row["protocol"]["averaging"]}
                containers[section]["unknown_field"] = "private artifact detail"
                self.write_evidence(artifact)
                body = self.read_benchmark()
                self.assert_held_out_status(body["held_out_comparison"], "unavailable", "HELD_OUT_UNAVAILABLE")
                reading = body["measurements"]["held_out"]["ann"]
                self.assert_held_out_status(reading, "unavailable", "HELD_OUT_UNAVAILABLE")
                self.assertEqual(reading["result"]["protocol"]["id"], "fixture-test-v1")
                self.assertEqual(reading["result"]["metrics"]["accuracy"], 0.75)
                self.assertNotIn("private artifact detail", json.dumps(body))

    def test_held_out_order_or_dimensions_never_produce_a_current_comparison(self):
        for case, detail, code in (
            ("protocol order", None, "HELD_OUT_CLASS_ORDER_MISMATCH"),
            ("per-class order", "per_class", "HELD_OUT_DETAIL_UNAVAILABLE"),
            ("per-class dimension", "per_class", "HELD_OUT_DETAIL_UNAVAILABLE"),
            ("matrix order", "confusion_matrix", "HELD_OUT_DETAIL_UNAVAILABLE"),
            ("matrix dimension", "confusion_matrix", "HELD_OUT_DETAIL_UNAVAILABLE"),
            ("share dimension", "confusion_matrix", "HELD_OUT_DETAIL_UNAVAILABLE"),
            ("share value", "confusion_matrix", "HELD_OUT_DETAIL_UNAVAILABLE"),
            ("reference support", "reference_support", "HELD_OUT_DETAIL_UNAVAILABLE"),
        ):
            with self.subTest(case=case):
                artifact = self.held_out_artifact()
                row = artifact["held_out"]["ann"]
                matrix = row["confusion_matrix"]
                if case == "protocol order":
                    row["protocol"]["class_ids"] = ["sql_injection", "normal"]
                elif case == "per-class order":
                    row["per_class"].reverse()
                elif case == "per-class dimension":
                    row["per_class"].pop()
                elif case == "matrix order":
                    matrix["class_ids"] = ["sql_injection", "normal"]
                elif case == "matrix dimension":
                    matrix["counts"][1].pop()
                elif case == "share dimension":
                    matrix["row_shares"].pop()
                elif case == "share value":
                    matrix["row_shares"][0] = [0.5, 0.5]
                else:
                    row["per_class"][0]["support"] = 3
                    row["per_class"][1]["support"] = 1
                self.write_evidence(artifact)
                body = self.read_benchmark()
                self.assert_held_out_status(body["held_out_comparison"], "unavailable", code)
                rows = body["measurements"]["held_out"]
                result = rows["ann"]["result"]
                self.assertEqual(result["metrics"]["accuracy"], 0.75)
                self.assertEqual(result["protocol"], row["protocol"])
                self.assertEqual(rows["decision_tree"]["status"], "current")
                if detail is not None:
                    self.assertEqual(result["detail_reasons"][detail]["code"], code)
                if detail == "confusion_matrix":
                    self.assertIsNone(result["confusion_matrix"])
                    self.assertEqual([entry["class_id"] for entry in result["per_class"]], ["normal", "sql_injection"])

    def test_held_out_zero_support_rows_and_undefined_rates_have_reasons(self):
        artifact = self.held_out_artifact()
        for model_id, row in artifact["held_out"].items():
            row["per_class"][0].update(support=4, metrics={"precision": 1, "recall": 1, "f1": 1})
            row["per_class"][1].update(support=0, metrics={"precision": None, "recall": None, "f1": None})
            row["confusion_matrix"].update(counts=[[4, 0], [0, 0]], row_shares=[[1, 0], [None, None]])
            row["metrics"].update(
                accuracy=1, precision=0.5, recall=0.5, f1=0.5, macro_f1=0.5, weighted_f1=1,
                attack_false_negative_rate=0 if model_id == "ann" else None,
            )
            row["metric_reasons"] = {"attack_false_negative_rate": "NO_ATTACK_SAMPLES"}
        self.write_evidence(artifact)
        body = self.read_benchmark()
        self.assertEqual(body["held_out_comparison"]["status"], "current")
        row = body["measurements"]["held_out"]["ann"]["result"]
        self.assertEqual(row["metrics"]["attack_false_positive_rate"], 0)
        self.assertIsNone(row["metrics"]["attack_false_negative_rate"])
        self.assertEqual(row["metric_reasons"]["attack_false_negative_rate"]["code"], "NO_ATTACK_SAMPLES")
        self.assertEqual(row["per_class"][1]["support"], 0)
        self.assertIsNone(row["per_class"][1]["metrics"]["recall"])
        self.assertEqual(row["per_class"][1]["metric_reasons"]["recall"]["code"], "UNDEFINED_METRIC")
        self.assertEqual(row["confusion_matrix"]["row_shares"], [[1, 0], [None, None]])
        self.assertEqual(row["confusion_matrix"]["row_share_reasons"]["sql_injection"]["code"], "ZERO_REFERENCE_SUPPORT")
        lr = body["measurements"]["held_out"]["logistic_regression"]["result"]
        self.assertIsNone(lr["metrics"]["attack_false_negative_rate"])
        self.assertEqual(lr["metric_reasons"]["attack_false_negative_rate"]["code"], "NO_ATTACK_SAMPLES")

    def test_held_out_rejects_nonfinite_measurements_without_hiding_valid_values(self):
        artifact = self.held_out_artifact()
        row = artifact["held_out"]["ann"]
        row["metrics"].update(accuracy=float("nan"), recall=float("inf"), macro_f1="overflow")
        del row["metrics"]["weighted_f1"]
        row["metric_reasons"] = {"accuracy": "private artifact detail"}
        row["per_class"][1]["metrics"]["recall"] = float("-inf")
        row["confusion_matrix"]["row_shares"][0][1] = float("inf")
        self.write_evidence_text(json.dumps(artifact).replace('"overflow"', "1e99999999999999999999999"))
        body = self.read_benchmark()
        self.assert_held_out_status(body["held_out_comparison"], "unavailable", "HELD_OUT_UNAVAILABLE")
        rows = body["measurements"]["held_out"]
        self.assert_held_out_status(rows["ann"], "unavailable", "HELD_OUT_UNAVAILABLE")
        result = rows["ann"]["result"]
        for name in ("accuracy", "recall", "macro_f1"):
            self.assertIsNone(result["metrics"][name])
            self.assertEqual(result["metric_reasons"][name]["code"], "INVALID_METRIC")
        self.assertEqual(result["metric_reasons"]["weighted_f1"]["code"], "METRIC_UNAVAILABLE")
        self.assertEqual(result["metrics"]["attack_false_positive_rate"], 0)
        self.assertEqual(result["per_class"][1]["metric_reasons"]["recall"]["code"], "INVALID_METRIC")
        self.assertIsNone(result["confusion_matrix"])
        self.assertEqual(rows["decision_tree"]["status"], "current")
        self.assertNotIn("private artifact detail", json.dumps(body))

    def assert_held_out_status(self, value, status, reason_code):
        self.assertEqual(value["status"], status)
        self.assertEqual(value["reason"]["code"], reason_code)
        published_api_validator("ReadinessReason").validate(value["reason"])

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
        artifact = self.held_out_artifact()
        for model_id in ("decision_tree", "ann"):
            row = artifact["held_out"][model_id]
            row["metrics"].update(
                accuracy=0, precision=0, recall=0, f1=0, macro_f1=0, weighted_f1=0,
                attack_false_positive_rate=1, attack_false_negative_rate=1,
            )
            row["confusion_matrix"].update(counts=[[0, 2], [2, 0]], row_shares=[[0, 1], [1, 0]])
            for class_result in row["per_class"]:
                class_result["metrics"].update(precision=0, recall=0, f1=0)
        self.write_evidence(artifact)
        body = self.read_benchmark()
        self.assertEqual(body["held_out_comparison"]["status"], "current")
        held_out = body["measurements"]["held_out"]
        self.assertEqual(held_out["logistic_regression"]["result"]["metrics"]["macro_f1"], 11 / 15)
        self.assertEqual(held_out["decision_tree"]["result"]["metrics"]["macro_f1"], 0)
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
        self.assert_held_out_status(body["held_out_comparison"], "unavailable", "HELD_OUT_UNAVAILABLE")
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
