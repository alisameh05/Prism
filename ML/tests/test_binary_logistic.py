"""Worked examples for the M3 single-logit trainer."""

import unittest

import numpy as np

from prism_ml.binary_metrics import binary_validation_metrics
from prism_ml.trainers.train_binary_lr import (
    BinaryLogisticSettings,
    binary_logistic_objective,
    check_binary_logistic_gradient,
    fit_binary_logistic,
    gradient_descent_step,
    sigmoid,
)


class BinaryLogisticTests(unittest.TestCase):
    def test_worked_objective_and_step(self):
        features = np.array([[1.0, 0.0], [0.0, 2.0]])
        targets = np.array([0, 1])
        weights = np.array([0.5, -0.25])
        bias = 0.5
        np.testing.assert_allclose(sigmoid(features @ weights + bias), [0.7310585786300049, 0.5])

        objective = binary_logistic_objective(features, targets, weights, bias, l2=0.4)
        self.assertAlmostEqual(objective.loss, 1.034454434039084)
        np.testing.assert_allclose(objective.weight_gradient, [0.46552928931500245, -0.55])
        self.assertAlmostEqual(objective.bias_gradient, 0.11552928931500245)
        unregularized = binary_logistic_objective(features, targets, weights, bias, l2=0.0)
        self.assertEqual(objective.bias_gradient, unregularized.bias_gradient)

        next_weights, next_bias = gradient_descent_step(weights, bias, objective, learning_rate=0.2)
        np.testing.assert_allclose(next_weights, [0.4068941421369995, -0.14])
        self.assertAlmostEqual(next_bias, 0.4768941421369995)

    def test_extreme_finite_logits_and_probability_boundary(self):
        largest = np.finfo(np.float64).max
        logits = np.array([-largest, -1000.0, 0.0, 1000.0, largest])
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            np.testing.assert_array_equal(sigmoid(logits), [0.0, 0.0, 0.5, 1.0, 1.0])
            objective = binary_logistic_objective(
                np.array([[-1.0], [-1.0], [1.0]]), np.array([1, 1, 0]),
                np.array([largest]), 0.0, l2=0.0,
            )
        self.assertEqual(objective.loss, largest)
        self.assertEqual(objective.weight_gradient[0], 1.0)

        features = np.array([[-2.0], [-1.0], [1.0], [2.0]])
        targets = np.array([0, 0, 1, 1])
        settings = BinaryLogisticSettings(seed=23)
        fit = fit_binary_logistic(features, targets, settings)
        replay = fit_binary_logistic(features, targets, settings)
        np.testing.assert_array_equal(fit.predict(features), targets)
        np.testing.assert_array_equal(fit.loss_history, replay.loss_history)
        self.assertEqual(len(fit.loss_history), settings.epochs + 1)
        self.assertLess(fit.loss_history[-1], fit.loss_history[0])
        self.assertFalse(fit.weights.flags.writeable)
        at_boundary = np.array([[-fit.bias / fit.weights[0]]])
        np.testing.assert_array_equal(fit.predict_proba(at_boundary), [0.5])
        np.testing.assert_array_equal(fit.predict(at_boundary), [1])

    def test_central_differences_are_checked_including_bias(self):
        check = check_binary_logistic_gradient()
        self.assertEqual(check.perturbation, 1e-6)
        self.assertEqual(check.threshold, 1e-5)
        self.assertEqual(check.components_checked, 4)
        self.assertLess(check.maximum_absolute_error, check.threshold)
        self.assertTrue(check.passed)

    def test_invalid_training_settings_are_rejected(self):
        for settings in ({"epochs": 1.5}, {"seed": -1}, {"learning_rate": True}, {"l2": True}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                BinaryLogisticSettings(**settings)

    def test_validation_counts_and_undefined_malicious_ratios(self):
        scores = binary_validation_metrics(np.array([0, 0, 0, 1, 1, 1, 1]), np.array([0, 0, 1, 0, 1, 1, 1]))
        self.assertEqual(scores["confusion_matrix"]["counts"], [[2, 1], [1, 3]])
        self.assertEqual(scores["support"], {"normal": 3, "malicious": 4})
        self.assertEqual(scores["accuracy"], 5 / 7)
        self.assertEqual(scores["malicious_precision"], 3 / 4)
        self.assertEqual(scores["malicious_recall"], 3 / 4)
        self.assertEqual(scores["malicious_f1"], 3 / 4)

        normals = np.array([0, 0])
        no_malicious = binary_validation_metrics(normals, normals)
        self.assertIsNone(no_malicious["malicious_precision"])
        self.assertIsNone(no_malicious["malicious_recall"])
        self.assertIsNone(no_malicious["malicious_f1"])
        missed = binary_validation_metrics(np.array([0, 1]), normals)
        self.assertIsNone(missed["malicious_precision"])
        self.assertEqual(missed["malicious_recall"], 0.0)
        self.assertEqual(missed["malicious_f1"], 0.0)
