from __future__ import annotations

import math
import unittest

import numpy as np

from core.contracts import ArtifactValidationError
from core.features import FEATURE_NAMES, Preprocessor
from core.models.decision_tree import (
    DecisionTreeParams,
    predict_one as predict_tree_one,
    predict_proba as predict_tree_proba,
    validate_decision_tree_arrays,
)
from core.models.logistic_regression import LogisticRegressionParams, predict_one
from core.request_parser import parse_http_request


class TestCoreFeaturesAndLogisticRegression(unittest.TestCase):
    def test_request_parser_handles_valid_and_malformed_requests_without_raising(self):
        parsed = parse_http_request(
            "POST /login?next=/home HTTP/1.1\r\nHost: example.test\r\nContent-Length: 5\r\n\r\na=1&b=2"
        )
        self.assertEqual(parsed.method, "POST")
        self.assertEqual(parsed.endpoint, "/login?next=/home")
        self.assertEqual(parsed.http_version, "HTTP/1.1")
        self.assertEqual(len(parsed.headers), 2)
        self.assertEqual(parsed.body, "a=1&b=2")

        malformed = parse_http_request("not an http request line\r\njust text")
        self.assertEqual(malformed.method, "UNKNOWN")
        self.assertIsNone(malformed.endpoint)
        self.assertIsNone(malformed.http_version)

    def test_preprocessor_fit_roundtrip_and_zero_variance_guard(self):
        samples = [
            "GET /index.html HTTP/1.1\r\nHost: example.test\r\n\r\n",
            "GET /search?q=1' OR '1'='1 HTTP/1.1\r\nHost: example.test\r\n\r\n",
        ]
        fitted = Preprocessor.fit(samples)
        roundtripped = Preprocessor.from_dict(fitted.to_dict())

        self.assertEqual(roundtripped.feature_names, FEATURE_NAMES)
        self.assertEqual(roundtripped.mean.dtype, np.float64)
        self.assertEqual(roundtripped.std.dtype, np.float64)
        self.assertTrue(np.all(roundtripped.std > 0))

        # Both samples use GET, so method_get has zero variance and must guard std=1.0
        get_idx = FEATURE_NAMES.index("method_get")
        self.assertEqual(roundtripped.std[get_idx], 1.0)

        vec = roundtripped.transform_one(samples[0])
        self.assertEqual(vec.dtype, np.float64)
        self.assertEqual(vec.shape, (len(FEATURE_NAMES),))
        self.assertEqual(vec[get_idx], 0.0)

    def test_logistic_regression_forward_pass_matches_exact_softmax(self):
        # Hand-computed 2-class example with F = len(FEATURE_NAMES)
        feature_count = len(FEATURE_NAMES)
        weights = np.zeros((feature_count, 2), dtype=np.float64)
        weights[0, 0] = 0.0
        weights[0, 1] = 1.0
        bias = np.array([0.0, 0.0], dtype=np.float64)
        params = LogisticRegressionParams(weights=weights, bias=bias)

        x = np.zeros(feature_count, dtype=np.float64)
        x[0] = 2.0

        # logits = [0.0, 2.0] -> softmax[1] = exp(2) / (1 + exp(2))
        expected_confidence = math.exp(2.0) / (1.0 + math.exp(2.0))
        class_idx, confidence = predict_one(x, params)

        self.assertEqual(class_idx, 1)
        self.assertAlmostEqual(confidence, expected_confidence, places=12)


class TestCoreDecisionTree(unittest.TestCase):
    @staticmethod
    def _valid_arrays(feature_count: int, class_count: int) -> dict[str, np.ndarray]:
        counts = np.zeros((3, class_count), dtype=np.int64)
        counts[0, 0] = 2
        counts[0, 1] = 2
        counts[1, 0] = 2
        counts[2, 1] = 2
        return {
            "feature_index": np.array([0, -1, -1], dtype=np.int64),
            "threshold": np.array([0.5, 0.0, 0.0], dtype=np.float64),
            "left_child": np.array([1, -1, -1], dtype=np.int64),
            "right_child": np.array([2, -1, -1], dtype=np.int64),
            "class_counts": counts,
        }

    def test_decision_tree_forward_pass_routes_threshold_and_computes_leaf_probabilities(self):
        # 5-node tree with 3 classes:
        #   node 0: x[0] <= 0.5 -> left=1, right=2
        #   node 1 (leaf): counts [9, 1, 0] -> class 0 (Normal), conf = 0.9
        #   node 2: x[1] <= 1.5 -> left=3, right=4
        #   node 3 (leaf): counts [1, 3, 0] -> class 1 (SQLi), conf = 0.75
        #   node 4 (leaf): counts [0, 2, 8] -> class 2 (XSS), conf = 0.8
        params = DecisionTreeParams(
            feature_index=np.array([0, -1, 1, -1, -1], dtype=np.int64),
            threshold=np.array([0.5, 0.0, 1.5, 0.0, 0.0], dtype=np.float64),
            left_child=np.array([1, -1, 3, -1, -1], dtype=np.int64),
            right_child=np.array([2, -1, 4, -1, -1], dtype=np.int64),
            class_counts=np.array(
                [
                    [10, 6, 8],
                    [9, 1, 0],
                    [1, 5, 8],
                    [1, 3, 0],
                    [0, 2, 8],
                ],
                dtype=np.int64,
            ),
            feature_count=len(FEATURE_NAMES),
        )

        # Boundary x[0] == 0.5 must go left to node 1
        x_left = np.zeros(len(FEATURE_NAMES), dtype=np.float64)
        x_left[0] = 0.5
        cls_left, conf_left = predict_tree_one(x_left, params)
        self.assertEqual(cls_left, 0)
        self.assertAlmostEqual(conf_left, 0.9, places=12)

        # x[0] > 0.5 and x[1] == 1.5 must go right -> node 2 -> left -> node 3
        x_mid = np.zeros(len(FEATURE_NAMES), dtype=np.float64)
        x_mid[0] = 0.51
        x_mid[1] = 1.5
        cls_mid, conf_mid = predict_tree_one(x_mid, params)
        self.assertEqual(cls_mid, 1)
        self.assertAlmostEqual(conf_mid, 0.75, places=12)

        # x[0] > 0.5 and x[1] > 1.5 must go right -> node 2 -> right -> node 4
        x_right = np.zeros(len(FEATURE_NAMES), dtype=np.float64)
        x_right[0] = 1.0
        x_right[1] = 2.0
        cls_right, conf_right = predict_tree_one(x_right, params)
        self.assertEqual(cls_right, 2)
        self.assertAlmostEqual(conf_right, 0.8, places=12)

        # 2D batch check
        batch = np.stack([x_left, x_mid, x_right], axis=0)
        probs = predict_tree_proba(batch, params)
        self.assertEqual(probs.shape, (3, 3))
        np.testing.assert_allclose(
            probs,
            np.array([[0.9, 0.1, 0.0], [0.25, 0.75, 0.0], [0.0, 0.2, 0.8]], dtype=np.float64),
        )

        empty_probs = predict_tree_proba(np.empty((0, len(FEATURE_NAMES)), dtype=np.float64), params)
        self.assertEqual(empty_probs.shape, (0, 3))
        self.assertEqual(empty_probs.dtype, np.float64)

    def test_validate_decision_tree_arrays_accepts_single_leaf_and_rejects_malformed_cases(self):
        f_count = len(FEATURE_NAMES)
        c_count = 2

        single_leaf = {
            "feature_index": np.array([-1], dtype=np.int64),
            "threshold": np.array([0.0], dtype=np.float64),
            "left_child": np.array([-1], dtype=np.int64),
            "right_child": np.array([-1], dtype=np.int64),
            "class_counts": np.array([[3, 1]], dtype=np.int64),
        }
        validated = validate_decision_tree_arrays(single_leaf, feature_count=f_count, class_count=c_count)
        cls_idx, conf = predict_tree_one(np.zeros(f_count, dtype=np.float64), validated)
        self.assertEqual(cls_idx, 0)
        self.assertAlmostEqual(conf, 0.75, places=12)

        # Build malformed variations from a clean 3-node tree
        def mutated(**overrides):
            base = self._valid_arrays(f_count, c_count)
            base.update(overrides)
            return base

        # Cycle 0 -> (1, 2), 1 -> (0, 2)
        cycle = mutated(
            feature_index=np.array([0, 0, -1], dtype=np.int64),
            left_child=np.array([1, 0, -1], dtype=np.int64),
            right_child=np.array([2, 2, -1], dtype=np.int64),
        )
        # Shared child (DAG: 0 -> (1, 1))
        dag = mutated(
            right_child=np.array([1, -1, -1], dtype=np.int64),
        )
        # Unreachable node 3
        unreachable = {
            "feature_index": np.array([0, -1, -1, -1], dtype=np.int64),
            "threshold": np.array([0.5, 0.0, 0.0, 0.0], dtype=np.float64),
            "left_child": np.array([1, -1, -1, -1], dtype=np.int64),
            "right_child": np.array([2, -1, -1, -1], dtype=np.int64),
            "class_counts": np.array([[2, 2], [2, 0], [0, 2], [1, 1]], dtype=np.int64),
        }
        # Unpaired leaf sentinel
        unpaired = mutated(right_child=np.array([2, 0, -1], dtype=np.int64))
        # Negative internal feature index
        bad_internal_feat = mutated(feature_index=np.array([-1, -1, -1], dtype=np.int64))
        # Out-of-bounds internal feature index
        oob_feat = mutated(feature_index=np.array([f_count, -1, -1], dtype=np.int64))
        # Out-of-bounds leaf feature index (other than -1)
        oob_leaf_feat = mutated(feature_index=np.array([0, -2, -1], dtype=np.int64))
        # Zero leaf class counts
        zero_leaf = mutated(class_counts=np.array([[2, 2], [0, 0], [0, 2]], dtype=np.int64))
        # Negative class counts
        neg_counts = mutated(class_counts=np.array([[2, 2], [-1, 3], [0, 2]], dtype=np.int64))
        # Non-finite threshold
        nan_thresh = mutated(threshold=np.array([np.nan, 0.0, 0.0], dtype=np.float64))
        # Wrong dtype
        wrong_dtype = mutated(threshold=np.array([0.5, 0.0, 0.0], dtype=np.float32))
        # Missing array
        missing_key = self._valid_arrays(f_count, c_count)
        del missing_key["threshold"]
        # Empty tree
        empty_tree = {
            "feature_index": np.array([], dtype=np.int64),
            "threshold": np.array([], dtype=np.float64),
            "left_child": np.array([], dtype=np.int64),
            "right_child": np.array([], dtype=np.int64),
            "class_counts": np.zeros((0, c_count), dtype=np.int64),
        }

        for name, bad_arrays in (
            ("cycle", cycle),
            ("dag_shared_child", dag),
            ("unreachable_node", unreachable),
            ("unpaired_sentinel", unpaired),
            ("bad_internal_feature", bad_internal_feat),
            ("oob_feature", oob_feat),
            ("oob_leaf_feature", oob_leaf_feat),
            ("zero_leaf_counts", zero_leaf),
            ("negative_counts", neg_counts),
            ("nan_threshold", nan_thresh),
            ("wrong_dtype", wrong_dtype),
            ("missing_key", missing_key),
            ("empty_tree", empty_tree),
        ):
            with self.subTest(case=name):
                with self.assertRaises(ArtifactValidationError) as ctx:
                    validate_decision_tree_arrays(bad_arrays, feature_count=f_count, class_count=c_count)
                self.assertEqual(ctx.exception.code, "MODEL_ARTIFACT_INVALID")


if __name__ == "__main__":
    unittest.main()
