"""Calibration fitting: recovers known miscalibration, keeps every predicted class, reads validation data only."""

import unittest

import numpy as np

from core.models.decision_tree import DecisionTreeParams, predict_proba
from prism_ml.calibration import (
    expected_calibration_error, fit_smoothing, fit_temperature, leaf_class_counts, negative_log_likelihood,
)


def softmax(logits: np.ndarray) -> np.ndarray:
    exponentials = np.exp(logits - logits.max(axis=1, keepdims=True))
    return exponentials / exponentials.sum(axis=1, keepdims=True)


def overconfident_sample(rows: int = 20000, classes: int = 5, scale: float = 3.0, seed: int = 0):
    """True class probabilities come from ``logits``. The model reports ``scale`` times those logits."""

    rng = np.random.default_rng(seed)
    logits = rng.normal(0, 2.0, (rows, classes))
    true = softmax(logits)
    labels = np.array([rng.choice(classes, p=row) for row in true])
    return softmax(logits * scale), labels


class TemperatureTests(unittest.TestCase):
    def test_recovers_the_temperature_that_undoes_overconfidence(self) -> None:
        probabilities, labels = overconfident_sample(scale=3.0)
        self.assertAlmostEqual(fit_temperature(probabilities, labels), 3.0, delta=0.35)

    def test_a_calibrated_model_keeps_a_temperature_near_one(self) -> None:
        probabilities, labels = overconfident_sample(scale=1.0, seed=1)
        self.assertAlmostEqual(fit_temperature(probabilities, labels), 1.0, delta=0.15)

    def test_fitting_lowers_nll_and_ece(self) -> None:
        probabilities, labels = overconfident_sample(scale=3.0, seed=2)
        temperature = fit_temperature(probabilities, labels)
        scaled = softmax(np.log(np.maximum(probabilities, 1e-300)) / temperature)
        self.assertLess(negative_log_likelihood(scaled, labels), negative_log_likelihood(probabilities, labels))
        self.assertLess(expected_calibration_error(scaled, labels), expected_calibration_error(probabilities, labels))
        np.testing.assert_array_equal(scaled.argmax(axis=1), probabilities.argmax(axis=1))

    def test_ece_is_zero_for_perfectly_matched_confidence_and_accuracy(self) -> None:
        probabilities = np.tile([0.8, 0.2], (10, 1))
        labels = np.array([0] * 8 + [1] * 2)
        self.assertAlmostEqual(expected_calibration_error(probabilities, labels), 0.0, places=12)

    def test_ece_measures_the_gap_for_a_confidently_wrong_model(self) -> None:
        probabilities = np.tile([1.0, 0.0], (10, 1))
        labels = np.array([0] * 5 + [1] * 5)
        self.assertAlmostEqual(expected_calibration_error(probabilities, labels), 0.5, places=12)


class TreeTests(unittest.TestCase):
    def setUp(self) -> None:
        # Root splits feature 0 at 0.0. Both leaves are pure on training counts.
        self.params = DecisionTreeParams(
            feature_index=np.array([0, -1, -1]), threshold=np.array([0.0, 0.0, 0.0]),
            left_child=np.array([1, -1, -1]), right_child=np.array([2, -1, -1]),
            class_counts=np.array([[6, 6, 0], [6, 0, 0], [0, 6, 0]], dtype=np.int64), feature_count=2,
        )

    def test_vectorised_leaf_counts_match_the_runtime_leaf(self) -> None:
        x = np.array([[-1.0, 0.0], [1.0, 0.0], [0.0, 3.0], [0.5, -2.0]])
        counts = leaf_class_counts(x, self.params)
        np.testing.assert_allclose(counts / counts.sum(axis=1, keepdims=True), predict_proba(x, self.params))
        np.testing.assert_array_equal(counts[:, 0] > 0, [True, False, True, False])

    def test_smoothing_is_chosen_when_pure_leaves_are_sometimes_wrong(self) -> None:
        counts = np.tile([6.0, 0.0, 0.0], (100, 1))
        labels = np.array([0] * 80 + [1] * 20)
        alpha = fit_smoothing(counts, labels)
        self.assertGreater(alpha, 0.0)
        smoothed = (counts[:1] + alpha) / (counts[:1].sum() + 3 * alpha)
        self.assertLess(smoothed[0, 0], 0.95)
        self.assertGreater(smoothed[0, 0], 0.6)

    def test_no_smoothing_when_pure_leaves_are_always_right(self) -> None:
        counts = np.tile([6.0, 0.0, 0.0], (50, 1))
        self.assertLess(fit_smoothing(counts, np.zeros(50, dtype=np.int64)), 0.01)


if __name__ == "__main__":
    unittest.main()
