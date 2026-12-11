"""Balanced class weighting for the three trainers keeps the unweighted path unchanged."""

from dataclasses import asdict
import unittest

import numpy as np

from prism_ml.trainers import train_ann, train_lr, train_tree
from prism_ml.trainers.train_ann import ANNSettings
from prism_ml.trainers.train_lr import LogisticRegressionSettings
from prism_ml.trainers.train_tree import DecisionTreeSettings

ORDER = ("normal", "attack")


def _overlapping_data(majority: int = 380, minority: int = 20, seed: int = 7):
    rng = np.random.default_rng(seed)
    features = np.vstack([rng.normal(0.0, 1.0, (majority, 2)), rng.normal(1.0, 1.0, (minority, 2))])
    labels = np.array([0] * majority + [1] * minority, dtype=np.int64)
    return features, labels


def _balanced_data():
    features, labels = _overlapping_data(majority=60, minority=60)
    return features, labels


def _lr(treatment: str) -> LogisticRegressionSettings:
    return LogisticRegressionSettings(epochs=150, learning_rate=0.5, l2=0.0, seed=3, imbalance_treatment=treatment)


def _ann(treatment: str) -> ANNSettings:
    return ANNSettings(
        hidden_width=6, epochs=120, learning_rate=0.05, l2=0.0, seed=3, batch_size=64,
        optimizer="adam", imbalance_treatment=treatment,
    )


def _tree(treatment: str) -> DecisionTreeSettings:
    return DecisionTreeSettings(
        max_depth=3, min_samples_split=4, min_samples_leaf=2, seed=3, imbalance_treatment=treatment,
    )


class SettingsTests(unittest.TestCase):
    def test_every_trainer_defaults_to_unweighted(self):
        self.assertEqual(_lr("unweighted").imbalance_treatment, "unweighted")
        self.assertEqual(
            LogisticRegressionSettings(epochs=1, learning_rate=0.1, l2=0.0, seed=0).imbalance_treatment, "unweighted",
        )
        self.assertEqual(
            DecisionTreeSettings(max_depth=1, min_samples_split=2, min_samples_leaf=1, seed=0).imbalance_treatment,
            "unweighted",
        )
        self.assertEqual(
            ANNSettings(hidden_width=1, epochs=1, learning_rate=0.1, l2=0.0, seed=0).imbalance_treatment, "unweighted",
        )

    def test_balanced_is_recorded_in_the_settings_record(self):
        for settings in (_lr("balanced"), _ann("balanced"), _tree("balanced")):
            self.assertEqual(asdict(settings)["imbalance_treatment"], "balanced")

    def test_unknown_treatment_is_rejected(self):
        for build in (_lr, _ann, _tree):
            with self.assertRaises(ValueError):
                build("oversampled")


class BalancedEqualsUnweightedWhenClassesAreEqual(unittest.TestCase):
    def test_logistic_regression(self):
        features, labels = _balanced_data()
        plain = train_lr.fit(features, labels, ORDER, _lr("unweighted"))
        weighted = train_lr.fit(features, labels, ORDER, _lr("balanced"))
        np.testing.assert_allclose(weighted.params.weights, plain.params.weights, rtol=0, atol=1e-12)
        np.testing.assert_allclose(weighted.params.bias, plain.params.bias, rtol=0, atol=1e-12)

    def test_ann(self):
        features, labels = _balanced_data()
        plain = train_ann.fit(features, labels, ORDER, _ann("unweighted"), batch_order_seed=3)
        weighted = train_ann.fit(features, labels, ORDER, _ann("balanced"), batch_order_seed=3)
        np.testing.assert_allclose(weighted.params.hidden_weights, plain.params.hidden_weights, rtol=0, atol=1e-12)

    def test_tree(self):
        features, labels = _balanced_data()
        plain = train_tree.fit(features, labels, ORDER, _tree("unweighted"))
        weighted = train_tree.fit(features, labels, ORDER, _tree("balanced"))
        np.testing.assert_array_equal(weighted.params.class_counts, plain.params.class_counts)
        np.testing.assert_array_equal(weighted.params.feature_index, plain.params.feature_index)


class BalancedRaisesMinorityScores(unittest.TestCase):
    def _minority_score(self, fitted, features, labels) -> float:
        return float(fitted.predict_proba(features[labels == 1])[:, 1].mean())

    def test_logistic_regression_gives_the_minority_class_more_probability(self):
        features, labels = _overlapping_data()
        plain = train_lr.fit(features, labels, ORDER, _lr("unweighted"))
        weighted = train_lr.fit(features, labels, ORDER, _lr("balanced"))
        self.assertGreater(
            self._minority_score(weighted, features, labels), self._minority_score(plain, features, labels) + 0.2,
        )

    def test_ann_gives_the_minority_class_more_probability(self):
        features, labels = _overlapping_data()
        plain = train_ann.fit(features, labels, ORDER, _ann("unweighted"), batch_order_seed=3)
        weighted = train_ann.fit(features, labels, ORDER, _ann("balanced"), batch_order_seed=3)
        self.assertGreater(
            self._minority_score(weighted, features, labels), self._minority_score(plain, features, labels) + 0.1,
        )

    def test_tree_leaf_counts_are_integer_class_weighted(self):
        features, labels = _overlapping_data()
        weighted = train_tree.fit(features, labels, ORDER, _tree("balanced"))
        counts = weighted.params.class_counts
        self.assertEqual(counts.dtype, np.int64)
        root = counts[0]
        # 380 normal rows keep weight 1 and 20 attack rows weigh round(380 / 20) = 19.
        np.testing.assert_array_equal(root, [380, 20 * 19])
        plain = train_tree.fit(features, labels, ORDER, _tree("unweighted"))
        self.assertGreater(
            self._minority_score(weighted, features, labels), self._minority_score(plain, features, labels),
        )

    def test_tree_balanced_root_prior_is_even(self):
        features, labels = _overlapping_data()
        weighted = train_tree.fit(features, labels, ORDER, _tree("balanced"))
        probabilities = weighted.params.class_counts[0] / weighted.params.class_counts[0].sum()
        np.testing.assert_allclose(probabilities, [0.5, 0.5])


if __name__ == "__main__":
    unittest.main()
