"""Binary ANN fits, decisions, and validation evidence."""

from dataclasses import replace
import unittest

import numpy as np

from prism_ml.binary_ann import evaluate_binary_ann
from prism_ml.binary_milestone import BinaryCohort, BinaryInputs
from prism_ml.data_prep.wamm import PreparationError
from prism_ml.trainers.train_ann import ANNSettings


class BinaryANNTests(unittest.TestCase):
    settings = ANNSettings(hidden_width=1, epochs=100, learning_rate=0.2, l2=0.2, seed=116)

    def test_learns_two_ordered_outputs_and_repeats_known_validation_counts(self):
        train = BinaryCohort(np.array([[-2.0], [-1.0], [1.0], [2.0]]), np.array([0, 0, 1, 1], dtype=np.int64))
        validation = BinaryCohort(
            np.array([[-4.0], [-3.0], [-2.0], [-1.0], [1.0], [2.0], [3.0], [4.0]]),
            np.array([0, 0, 0, 1, 0, 0, 1, 1], dtype=np.int64),
        )
        inputs = BinaryInputs(train, validation, {})
        result = evaluate_binary_ann(inputs, settings=self.settings)
        repeat = evaluate_binary_ann(inputs, settings=self.settings)
        scores = result.model.predict_proba(validation.features)
        repeat_scores = repeat.model.predict_proba(validation.features)
        expected = [0, 0, 0, 0, 1, 1, 1, 1]

        self.assertEqual(result.model.class_order, ("normal", "malicious"))
        self.assertEqual(scores.shape, (8, 2))
        np.testing.assert_array_equal(scores.argmax(axis=1), expected)
        np.testing.assert_array_equal(repeat_scores.argmax(axis=1), expected)
        np.testing.assert_allclose(scores, repeat_scores, rtol=1e-12, atol=1e-12)
        np.testing.assert_allclose(result.model.training_loss, repeat.model.training_loss, rtol=1e-12, atol=1e-12)
        self.assertLess(result.model.training_loss[-1], result.model.training_loss[0])
        for evidence in (result.evidence, repeat.evidence):
            self.assertEqual(evidence["train_support"], {"normal": 2, "malicious": 2})
            self.assertEqual(evidence["validation_support"], {"normal": 5, "malicious": 3})
            self.assertEqual(evidence["confusion"], {"tn": 3, "fp": 2, "fn": 1, "tp": 2})
            self.assertAlmostEqual(evidence["accuracy"], 5 / 8)
            self.assertAlmostEqual(evidence["malicious_precision"], 1 / 2)
            self.assertAlmostEqual(evidence["malicious_recall"], 2 / 3)
            self.assertAlmostEqual(evidence["malicious_f1"], 4 / 7)
            self.assertEqual(evidence["settings"]["effective_batch_size"], 4)

    def test_equal_scores_choose_normal_and_undefined_precision_has_a_reason(self):
        cohort = BinaryCohort(np.zeros((2, 1)), np.array([0, 1], dtype=np.int64))
        one_step = replace(self.settings, epochs=1, l2=0.0)
        result = evaluate_binary_ann(BinaryInputs(cohort, cohort, {}), settings=one_step)

        np.testing.assert_array_equal(result.model.predict_proba(cohort.features), np.full((2, 2), 0.5))
        self.assertEqual(result.evidence["confusion"], {"tn": 1, "fp": 0, "fn": 1, "tp": 0})
        self.assertIsNone(result.evidence["malicious_precision"])
        self.assertIn("malicious_precision", result.evidence["undefined_metrics"])
        self.assertEqual(result.evidence["malicious_f1"], 0.0)

    def test_failed_fit_and_nonfinite_evaluation_produce_no_result(self):
        labels = np.array([0, 1], dtype=np.int64)
        train = BinaryCohort(np.array([[-1.0], [1.0]]), labels)
        one_class = BinaryCohort(train.features, np.zeros_like(labels))
        overflowing = BinaryCohort(np.array([[-1.7e308], [1.7e308]]), labels)
        wide = replace(self.settings, hidden_width=4, epochs=1)
        for inputs, reason in (
            (BinaryInputs(one_class, train, {}), "fit_failed"),
            (BinaryInputs(overflowing, train, {}), "fit_failed"),
            (BinaryInputs(train, overflowing, {}), "evaluation_failed"),
        ):
            with self.subTest(reason=reason), self.assertRaises(PreparationError) as raised:
                evaluate_binary_ann(inputs, settings=wide)
            self.assertEqual(raised.exception.reason, reason)
