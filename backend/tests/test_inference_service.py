from __future__ import annotations

import math
from pathlib import Path
import tempfile
import unittest

import numpy as np

from backend.config import Settings
from backend.services.inference import (
    InferenceResult,
    ModelUnavailableError,
    PredictionFailedError,
    run_inference,
)
from backend.services.registry import build_registry
from backend.tests.test_bundle_and_readiness import build_valid_bundle, default_ann_arrays, default_decision_tree_arrays
from core.features import FEATURE_NAMES


class TestInferenceService(unittest.TestCase):
    def test_only_ready_trained_revisions_are_eligible_for_trained_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundle_v1"
            settings = Settings(bundle_dir=bundle_dir, allow_mocks=True)
            self.assertEqual(build_registry(settings).trained_model_versions(), {})

            build_valid_bundle(bundle_dir, decision_tree=default_decision_tree_arrays(), ann=default_ann_arrays())
            all_trained = {"logistic_regression": "lr-fixture-1", "decision_tree": "dt-fixture-1", "ann": "ann-fixture-1"}
            self.assertEqual(build_registry(settings).trained_model_versions(), all_trained)

            (bundle_dir / "ann.npz").unlink()
            registry = build_registry(settings)
            self.assertEqual(registry.get_model("ann").source, "mock")
            self.assertEqual(
                registry.trained_model_versions(),
                {"logistic_regression": "lr-fixture-1", "decision_tree": "dt-fixture-1"},
            )
            trained = run_inference(registry.get_model("logistic_regression"), "GET /health HTTP/1.1\r\n\r\n")
            self.assertEqual((trained.source, trained.model_version), ("trained", "lr-fixture-1"))

    def test_mock_prediction_is_deterministic_and_uses_the_discovered_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(bundle_dir=Path(tmp) / "missing_bundle", allow_mocks=True)
            entry = build_registry(settings).get_model("ann")
            fixtures = (
                ("GET /health HTTP/1.1\r\n\r\n", "normal", "Normal", 0.88),
                ("GET /example HTTP/1.1\r\n\r\n", "malicious", "Malicious", 0.91),
            )
            for request_text, class_id, class_label, confidence in fixtures:
                with self.subTest(class_id=class_id):
                    results = []
                    for _ in range(2):
                        clock = iter((0.0, 0.00125))
                        results.append(run_inference(entry, request_text, clock=lambda: next(clock)))

                    self.assertEqual(results[0], results[1])
                    self.assertEqual(
                        results[0].to_prediction_dict(),
                        {
                            "model_id": "ann",
                            "model_version": entry.model_version,
                            "source": "mock",
                            "class_id": class_id,
                            "class_label": class_label,
                            "classification": class_id,
                            "confidence": confidence,
                            "inference_time_ms": 1.25,
                        },
                    )

    def test_logistic_regression_predicts_normal_and_malicious_with_exact_identity_and_clock(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            feature_count = len(FEATURE_NAMES)
            # Use feature index 19 (log_single_quote) to separate normal vs sql_injection
            quote_idx = FEATURE_NAMES.index("log_single_quote")
            weights = np.zeros((feature_count, 2), dtype=np.float64)
            weights[quote_idx, 0] = -1.5
            weights[quote_idx, 1] = 2.0
            bias = np.array([1.0, -1.0], dtype=np.float64)

            build_valid_bundle(
                bundle_dir,
                model_version="lr-smoke-42",
                weights=weights,
                bias=bias,
            )
            settings = Settings(
                db_path=tmp_path / "prism.sqlite3",
                bundle_dir=bundle_dir,
                samples_dir=tmp_path / "samples",
            )
            registry = build_registry(settings)
            entry = registry.get_model("logistic_regression")

            ticks = iter([100.0, 100.0025])
            normal_req = "GET /health HTTP/1.1\r\nHost: example.test\r\n\r\n"
            normal_result = run_inference(entry, normal_req, clock=lambda: next(ticks))

            self.assertIsInstance(normal_result, InferenceResult)
            self.assertEqual(normal_result.model_id, "logistic_regression")
            self.assertEqual(normal_result.model_version, "lr-smoke-42")
            self.assertEqual(normal_result.source, "trained")
            self.assertEqual(normal_result.class_id, "normal")
            self.assertEqual(normal_result.class_label, "Normal")
            self.assertEqual(normal_result.classification, "normal")
            self.assertAlmostEqual(normal_result.inference_time_ms, 2.5, places=9)

            # Verify confidence against independent hand calculation using standardized x[quote_idx]
            x_norm = entry.preprocessor.transform_one(normal_req)
            z0 = float(x_norm[quote_idx] * (-1.5) + 1.0)
            z1 = float(x_norm[quote_idx] * 2.0 - 1.0)
            expected_normal_conf = math.exp(z0 - max(z0, z1)) / (
                math.exp(z0 - max(z0, z1)) + math.exp(z1 - max(z0, z1))
            )
            self.assertAlmostEqual(normal_result.confidence, expected_normal_conf, places=6)

            malicious_req = "POST /login?user=admin' OR '1'='1 HTTP/1.1\r\nHost: example.test\r\n\r\na=1"
            mal_ticks = iter([200.0, 200.004])
            mal_result = run_inference(entry, malicious_req, clock=lambda: next(mal_ticks))

            self.assertEqual(mal_result.class_id, "sql_injection")
            self.assertEqual(mal_result.class_label, "SQL Injection")
            self.assertEqual(mal_result.classification, "malicious")
            self.assertEqual(mal_result.model_version, "lr-smoke-42")
            self.assertEqual(mal_result.source, "trained")
            self.assertAlmostEqual(mal_result.inference_time_ms, 4.0, places=9)
            self.assertGreaterEqual(mal_result.confidence, 0.0)
            self.assertLessEqual(mal_result.confidence, 1.0)

    def test_clock_measures_preprocessing_and_prediction_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            build_valid_bundle(bundle_dir)
            registry = build_registry(
                Settings(db_path=tmp_path / "prism.sqlite3", bundle_dir=bundle_dir, samples_dir=tmp_path / "samples")
            )
            entry = registry.get_model("logistic_regression")

            events: list[str] = []
            original_preprocessor = entry.preprocessor
            assert original_preprocessor is not None

            class SpyPreprocessor:
                def transform_one(self, text: str) -> np.ndarray:
                    events.append("preprocess")
                    return original_preprocessor.transform_one(text)

            class SpyLabelMap:
                def by_index(self, index: int):
                    events.append("label_lookup")
                    return entry.label_map.by_index(index)

                @staticmethod
                def classification_for(class_id: str):
                    return entry.label_map.classification_for(class_id)

            spied_entry = type(entry)(
                model_id=entry.model_id,
                status=entry.status,
                model_version=entry.model_version,
                source=entry.source,
                reason=entry.reason,
                preprocessor=SpyPreprocessor(),  # type: ignore[arg-type]
                label_map=SpyLabelMap(),  # type: ignore[arg-type]
                handle=entry.handle,
            )

            clock_calls = 0

            def controlled_clock() -> float:
                nonlocal clock_calls
                clock_calls += 1
                events.append(f"clock_{clock_calls}")
                return 10.0 if clock_calls == 1 else 10.00125

            result = run_inference(spied_entry, "GET / HTTP/1.1\r\n\r\n", clock=controlled_clock)
            self.assertEqual(clock_calls, 2)
            self.assertEqual(events, ["clock_1", "preprocess", "clock_2", "label_lookup"])
            self.assertAlmostEqual(result.inference_time_ms, 1.25, places=9)

    def test_unavailable_model_raises_distinct_error_without_touching_clock(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            registry = build_registry(
                Settings(
                    db_path=tmp_path / "prism.sqlite3",
                    bundle_dir=tmp_path / "missing_bundle",
                    samples_dir=tmp_path / "samples",
                )
            )
            unavailable_entry = registry.get_model("logistic_regression")
            clock_called = False

            def clock() -> float:
                nonlocal clock_called
                clock_called = True
                return 0.0

            with self.assertRaises(ModelUnavailableError):
                run_inference(unavailable_entry, "GET / HTTP/1.1\r\n\r\n", clock=clock)
            self.assertFalse(clock_called)

    def test_prediction_failure_is_distinct_and_omits_request_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            build_valid_bundle(bundle_dir)
            registry = build_registry(
                Settings(db_path=tmp_path / "prism.sqlite3", bundle_dir=bundle_dir, samples_dir=tmp_path / "samples")
            )
            entry = registry.get_model("logistic_regression")

            class FailingPreprocessor:
                def transform_one(self, _text: str) -> np.ndarray:
                    raise RuntimeError("RAW_REQUEST_SECRET C:\\secret\\path")

            broken_entry = type(entry)(
                model_id=entry.model_id,
                status=entry.status,
                model_version=entry.model_version,
                source=entry.source,
                reason=entry.reason,
                preprocessor=FailingPreprocessor(),  # type: ignore[arg-type]
                label_map=entry.label_map,
                handle=entry.handle,
            )

            with self.assertRaises(PredictionFailedError) as ctx:
                run_inference(broken_entry, "GET /?token=INERT_MARKER HTTP/1.1\r\n\r\n")
            self.assertNotIn("RAW_REQUEST_SECRET", str(ctx.exception))
            self.assertNotIn("INERT_MARKER", str(ctx.exception))
            self.assertNotIn("C:\\secret", str(ctx.exception))

    def test_blank_request_text_is_rejected_before_inference(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            build_valid_bundle(bundle_dir)
            registry = build_registry(
                Settings(db_path=tmp_path / "prism.sqlite3", bundle_dir=bundle_dir, samples_dir=tmp_path / "samples")
            )
            entry = registry.get_model("logistic_regression")
            with self.assertRaises(ValueError):
                run_inference(entry, "   \r\n  ")

    def test_decision_tree_predicts_branch_identity_verdict_and_confidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            quote_idx = FEATURE_NAMES.index("log_single_quote")
            length_idx = FEATURE_NAMES.index("log_request_length")

            # Use 3 classes so non-binary ordered class resolution is exercised too.
            classes = [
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
                {
                    "index": 2,
                    "class_id": "xss",
                    "display_label": "XSS",
                    "source_labels": ["XSS"],
                },
            ]
            # Normal request has count_single_quote == 0 (standardized < 0),
            # Malicious request has count_single_quote > 0 (standardized > 0).
            # Node 0 splits on count_single_quote <= 0.0 -> leaf 1 (normal: 7/8 = 0.875)
            # Right child node 2 splits on request_length <= 10.0 -> leaf 3 (sql_injection: 3/4 = 0.75) vs leaf 4 (xss: 9/10 = 0.9)
            tree_arrays = {
                "feature_index": np.array([quote_idx, -1, length_idx, -1, -1], dtype=np.int64),
                "threshold": np.array([0.0, 0.0, 10.0, 0.0, 0.0], dtype=np.float64),
                "left_child": np.array([1, -1, 3, -1, -1], dtype=np.int64),
                "right_child": np.array([2, -1, 4, -1, -1], dtype=np.int64),
                "class_counts": np.array(
                    [
                        [8, 6, 9],
                        [7, 1, 0],
                        [1, 5, 9],
                        [1, 3, 0],
                        [0, 1, 9],
                    ],
                    dtype=np.int64,
                ),
            }
            lr_weights = np.zeros((len(FEATURE_NAMES), len(classes)), dtype=np.float64)
            lr_bias = np.zeros((len(classes),), dtype=np.float64)
            build_valid_bundle(
                bundle_dir,
                weights=lr_weights,
                bias=lr_bias,
                decision_tree=tree_arrays,
                tree_version="dt-smoke-7",
                classes=classes,
            )

            registry = build_registry(
                Settings(
                    db_path=tmp_path / "prism.sqlite3",
                    bundle_dir=bundle_dir,
                    samples_dir=tmp_path / "samples",
                )
            )
            entry = registry.get_model("decision_tree")

            normal_req = "GET /health HTTP/1.1\r\nHost: example.test\r\n\r\n"
            normal_ticks = iter([50.0, 50.0015])
            normal_result = run_inference(entry, normal_req, clock=lambda: next(normal_ticks))

            self.assertEqual(normal_result.model_id, "decision_tree")
            self.assertEqual(normal_result.model_version, "dt-smoke-7")
            self.assertEqual(normal_result.source, "trained")
            self.assertEqual(normal_result.class_id, "normal")
            self.assertEqual(normal_result.class_label, "Normal")
            self.assertEqual(normal_result.classification, "normal")
            self.assertAlmostEqual(normal_result.confidence, 7.0 / 8.0, places=12)
            self.assertAlmostEqual(normal_result.inference_time_ms, 1.5, places=9)

            mal_req = "POST /login?user=admin' OR '1'='1 HTTP/1.1\r\nHost: example.test\r\n\r\na=1"
            mal_ticks = iter([60.0, 60.003])
            mal_result = run_inference(entry, mal_req, clock=lambda: next(mal_ticks))

            self.assertEqual(mal_result.model_id, "decision_tree")
            self.assertEqual(mal_result.model_version, "dt-smoke-7")
            self.assertEqual(mal_result.source, "trained")
            self.assertEqual(mal_result.class_id, "sql_injection")
            self.assertEqual(mal_result.class_label, "SQL Injection")
            self.assertEqual(mal_result.classification, "malicious")
            self.assertAlmostEqual(mal_result.confidence, 3.0 / 4.0, places=12)
            self.assertAlmostEqual(mal_result.inference_time_ms, 3.0, places=9)

            xss_req = "GET /search?q=''<script>alert('1')</script>&pad=" + ("a" * 20000) + " HTTP/1.1\r\nHost: example.test\r\n\r\n"
            xss_ticks = iter([70.0, 70.002])
            xss_result = run_inference(entry, xss_req, clock=lambda: next(xss_ticks))

            self.assertEqual(xss_result.class_id, "xss")
            self.assertEqual(xss_result.class_label, "XSS")
            self.assertEqual(xss_result.classification, "malicious")
            self.assertAlmostEqual(xss_result.confidence, 9.0 / 10.0, places=12)
            self.assertAlmostEqual(xss_result.inference_time_ms, 2.0, places=9)

            # Verify unavailable decision_tree raises ModelUnavailableError while logistic_regression stays usable
            (bundle_dir / "decision_tree.npz").unlink()
            degraded_registry = build_registry(
                Settings(
                    db_path=tmp_path / "prism.sqlite3",
                    bundle_dir=bundle_dir,
                    samples_dir=tmp_path / "samples",
                )
            )
            with self.assertRaises(ModelUnavailableError):
                run_inference(degraded_registry.get_model("decision_tree"), normal_req)
            lr_result = run_inference(degraded_registry.get_model("logistic_regression"), normal_req)
            self.assertEqual(lr_result.model_id, "logistic_regression")

    def test_ann_predicts_classes_with_exact_identity_verdict_and_confidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle_v1"
            feature_count = len(FEATURE_NAMES)
            quote_idx = FEATURE_NAMES.index("log_single_quote")
            length_idx = FEATURE_NAMES.index("log_request_length")

            classes = [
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
                {
                    "index": 2,
                    "class_id": "xss",
                    "display_label": "XSS",
                    "source_labels": ["XSS"],
                },
            ]

            # Hidden unit 0 activates on count_single_quote > 0; unit 1 activates on high request_length
            hidden_weights = np.zeros((feature_count, 2), dtype=np.float64)
            hidden_weights[quote_idx, 0] = 2.0
            hidden_weights[length_idx, 1] = 2.0
            hidden_bias = np.array([0.0, -2.0], dtype=np.float64)
            output_weights = np.array(
                [
                    [-2.0, 2.5, 0.5],
                    [-2.0, 0.0, 4.0],
                ],
                dtype=np.float64,
            )
            output_bias = np.array([1.5, -1.0, -1.5], dtype=np.float64)

            ann_arrays = {
                "hidden_weights": hidden_weights,
                "hidden_bias": hidden_bias,
                "output_weights": output_weights,
                "output_bias": output_bias,
            }
            tree_arrays = {
                "feature_index": np.array([quote_idx, -1, -1], dtype=np.int64),
                "threshold": np.array([0.0, 0.0, 0.0], dtype=np.float64),
                "left_child": np.array([1, -1, -1], dtype=np.int64),
                "right_child": np.array([2, -1, -1], dtype=np.int64),
                "class_counts": np.array([[6, 4, 0], [5, 1, 0], [1, 3, 0]], dtype=np.int64),
            }
            build_valid_bundle(
                bundle_dir,
                model_version="lr-three-1",
                weights=np.zeros((feature_count, len(classes)), dtype=np.float64),
                bias=np.array([1.0, 0.0, 0.0], dtype=np.float64),
                decision_tree=tree_arrays,
                tree_version="dt-three-1",
                ann=ann_arrays,
                ann_version="ann-smoke-11",
                classes=classes,
            )

            registry = build_registry(
                Settings(
                    db_path=tmp_path / "prism.sqlite3",
                    bundle_dir=bundle_dir,
                    samples_dir=tmp_path / "samples",
                )
            )
            entry = registry.get_model("ann")
            assert entry.preprocessor is not None

            def expected_ann_confidence(req: str, target_class: int) -> float:
                x_norm = entry.preprocessor.transform_one(req)
                h0 = max(0.0, float(x_norm[quote_idx] * 2.0 + hidden_bias[0]))
                h1 = max(0.0, float(x_norm[length_idx] * 2.0 + hidden_bias[1]))
                logits = [
                    float(h0 * output_weights[0, c] + h1 * output_weights[1, c] + output_bias[c])
                    for c in range(3)
                ]
                m = max(logits)
                exps = [math.exp(v - m) for v in logits]
                return exps[target_class] / sum(exps)

            normal_req = "GET /health HTTP/1.1\r\nHost: example.test\r\n\r\n"
            normal_ticks = iter([10.0, 10.002])
            normal_result = run_inference(entry, normal_req, clock=lambda: next(normal_ticks))
            self.assertEqual(normal_result.model_id, "ann")
            self.assertEqual(normal_result.model_version, "ann-smoke-11")
            self.assertEqual(normal_result.source, "trained")
            self.assertEqual(normal_result.class_id, "normal")
            self.assertEqual(normal_result.class_label, "Normal")
            self.assertEqual(normal_result.classification, "normal")
            self.assertAlmostEqual(normal_result.confidence, expected_ann_confidence(normal_req, 0), places=12)
            self.assertAlmostEqual(normal_result.inference_time_ms, 2.0, places=9)

            mal_req = "POST /login?user=admin' OR '1'='1 HTTP/1.1\r\nHost: example.test\r\n\r\na=1"
            mal_ticks = iter([20.0, 20.0035])
            mal_result = run_inference(entry, mal_req, clock=lambda: next(mal_ticks))
            self.assertEqual(mal_result.model_id, "ann")
            self.assertEqual(mal_result.model_version, "ann-smoke-11")
            self.assertEqual(mal_result.source, "trained")
            self.assertEqual(mal_result.class_id, "sql_injection")
            self.assertEqual(mal_result.class_label, "SQL Injection")
            self.assertEqual(mal_result.classification, "malicious")
            self.assertAlmostEqual(mal_result.confidence, expected_ann_confidence(mal_req, 1), places=12)
            self.assertAlmostEqual(mal_result.inference_time_ms, 3.5, places=9)

            xss_req = "GET /search?q=''<script>alert('1')</script>&pad=" + ("a" * 300) + " HTTP/1.1\r\nHost: example.test\r\n\r\n"
            xss_ticks = iter([30.0, 30.004])
            xss_result = run_inference(entry, xss_req, clock=lambda: next(xss_ticks))
            self.assertEqual(xss_result.class_id, "xss")
            self.assertEqual(xss_result.class_label, "XSS")
            self.assertEqual(xss_result.classification, "malicious")
            self.assertAlmostEqual(xss_result.confidence, expected_ann_confidence(xss_req, 2), places=12)
            self.assertAlmostEqual(xss_result.inference_time_ms, 4.0, places=9)

            # All three ready trained entries work through the shared inference service
            lr_result = run_inference(registry.get_model("logistic_regression"), normal_req)
            dt_result = run_inference(registry.get_model("decision_tree"), normal_req)
            self.assertEqual((lr_result.model_id, lr_result.model_version, lr_result.source), ("logistic_regression", "lr-three-1", "trained"))
            self.assertEqual((dt_result.model_id, dt_result.model_version, dt_result.source), ("decision_tree", "dt-three-1", "trained"))

            # Verify unavailable ann raises ModelUnavailableError while LR and DT stay usable
            (bundle_dir / "ann.npz").unlink()
            degraded_registry = build_registry(
                Settings(
                    db_path=tmp_path / "prism.sqlite3",
                    bundle_dir=bundle_dir,
                    samples_dir=tmp_path / "samples",
                )
            )
            with self.assertRaises(ModelUnavailableError):
                run_inference(degraded_registry.get_model("ann"), normal_req)
            self.assertEqual(run_inference(degraded_registry.get_model("logistic_regression"), normal_req).model_id, "logistic_regression")
            self.assertEqual(run_inference(degraded_registry.get_model("decision_tree"), normal_req).model_id, "decision_tree")


if __name__ == "__main__":
    unittest.main()
