from __future__ import annotations

import math
import unittest

import numpy as np

from core.features import FEATURE_NAMES, Preprocessor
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


if __name__ == "__main__":
    unittest.main()
