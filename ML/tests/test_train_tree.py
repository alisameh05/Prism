"""Verify the multiclass Decision Tree through training and bundle inference."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from core.bundle_loader import LoadedDecisionTreeHandle, load_bundle
from core.contracts import SUPPORTED_FEATURE_SCHEMA_VERSION, ClassDefinition, LabelMap
from core.features import Preprocessor
from core.models.decision_tree import predict_proba
from prism_ml.trainers.train_tree import DecisionTreeSettings, fit


class DecisionTreeMathTests(unittest.TestCase):
    def test_weighted_entropy_selects_the_hand_computed_split(self):
        # The parent distribution [2, 2, 2, 0] gives H = log2(3).
        # Splitting after x=1 gives children of sizes 2 and 4 with H = 0 and 1.
        # Splitting after x=3 gives the same gain. Prefer the lower threshold,
        # and prefer feature 0 over the identical feature 1.
        features = np.repeat(np.arange(6, dtype=np.float64)[:, None], 2, axis=1)
        labels = np.array([0, 0, 1, 1, 2, 2], dtype=np.int64)
        class_order = ("normal", "zebra_fixture", "alpha_fixture", "unused")
        settings = DecisionTreeSettings(max_depth=1, min_samples_split=2, min_samples_leaf=1, seed=116)
        features.setflags(write=False)
        labels.setflags(write=False)

        model = fit(features, labels, class_order, settings)

        self.assertEqual(model.settings, settings)
        self.assertEqual(model.class_order, class_order)
        self.assertEqual((model.depth, model.node_count), (1, 3))
        self.assertEqual(model.params.feature_index[0], 0)
        self.assertEqual(model.params.threshold[0], 1.5)
        self.assertAlmostEqual(model.information_gain[0], 0.9182958340544896)
        left, right = model.params.left_child[0], model.params.right_child[0]
        np.testing.assert_array_equal(model.params.class_counts[[left, right]], [[2, 0, 0, 0], [0, 2, 2, 0]])
        np.testing.assert_array_equal(model.predict_proba([[1.5, 1.5], [2.0, 2.0]]), [[1, 0, 0, 0], [0, 0.5, 0.5, 0]])

    def test_equal_entropies_from_different_distributions_use_first_feature(self):
        # Both split candidates have weighted child entropy 3 log2(3) / 5,
        # even though the class distributions of their children differ.
        features = np.array([[1, 1], [0, 1], [0, 0], [1, 0], [1, 1]], dtype=np.float64)
        labels = np.array([0, 1, 2, 2, 2], dtype=np.int64)
        settings = DecisionTreeSettings(max_depth=1, min_samples_split=2, min_samples_leaf=1, seed=116)

        model = fit(features, labels, ("normal", "zebra_fixture", "alpha_fixture"), settings)

        self.assertEqual(model.params.feature_index[0], 0)

    def test_equal_entropies_from_different_distributions_use_lower_threshold(self):
        # Both weighted child entropies equal log2(823543 / 6912) / 10.
        features = np.repeat([0.0, 1.0, 2.0], [3, 4, 3])[:, None]
        labels = np.array([0, 0, 1, 0, 1, 1, 1, 1, 1, 1], dtype=np.int64)
        settings = DecisionTreeSettings(max_depth=1, min_samples_split=2, min_samples_leaf=1, seed=116)

        model = fit(features, labels, ("normal", "fixture"), settings)

        self.assertEqual(model.params.threshold[0], 0.5)

    def test_nearly_identical_child_distributions_still_split_on_positive_gain(self):
        # The two class proportions differ by 1 / (8329 * 16660).
        features = np.repeat([0.0, 1.0], [8329, 16660])[:, None]
        labels = np.repeat(np.array([0, 1, 0, 1], dtype=np.int64), [4164, 4165, 8329, 8331])
        settings = DecisionTreeSettings(max_depth=8, min_samples_split=10, min_samples_leaf=5, seed=116)

        model = fit(features, labels, ("normal", "fixture", "unused"), settings)

        self.assertEqual((model.depth, model.node_count), (1, 3))
        self.assertGreater(model.information_gain[0], 0.0)
        np.testing.assert_allclose(model.information_gain[0], 3.32995931684e-17, rtol=1e-10, atol=0)

    def test_distinct_gains_are_ranked_before_rounding_the_reported_score(self):
        # Moving one class-2 row from the left to the right increases gain by
        # about 1.06e-16 bits, although both gains round to the same float64.
        counts = [7205, 7207, 3602, 1, 3603]
        labels = np.repeat(np.array([0, 1, 2, 2, 2], dtype=np.int64), counts)
        features = np.repeat([[0.0, 0.0], [1.0, 1.0], [0.0, 0.0], [0.0, 1.0], [1.0, 1.0]], counts, axis=0)
        settings = DecisionTreeSettings(max_depth=1, min_samples_split=10, min_samples_leaf=5, seed=116)

        model = fit(features, labels, ("normal", "zebra_fixture", "alpha_fixture"), settings)

        self.assertEqual(model.params.feature_index[0], 1)

    def test_split_stopping_rules_keep_the_full_leaf_distribution(self):
        cases = (
            ("max depth", [0, 1, 2, 3], [0, 0, 1, 1], 0, 2, 1, [2, 2, 0]),
            ("minimum split size", [0, 1, 2, 3], [0, 0, 1, 1], 2, 5, 1, [2, 2, 0]),
            ("minimum leaf size", [0, 1, 1, 1], [0, 1, 1, 1], 2, 2, 2, [1, 3, 0]),
            ("pure node", [0, 1, 2, 3], [2, 2, 2, 2], 2, 2, 1, [0, 0, 4]),
            ("constant feature", [0, 0, 0, 0], [0, 0, 1, 2], 2, 2, 1, [2, 1, 1]),
            ("zero gain", [0] * 3 + [1] * 6, [0, 1, 2] * 3, 2, 2, 1, [3, 3, 3]),
        )
        for name, values, labels, depth, min_split, min_leaf, counts in cases:
            with self.subTest(name=name):
                settings = DecisionTreeSettings(
                    max_depth=depth, min_samples_split=min_split, min_samples_leaf=min_leaf, seed=116,
                )
                model = fit(np.array(values, dtype=np.float64)[:, None], np.array(labels, dtype=np.int64),
                            ("normal", "zebra_fixture", "alpha_fixture"), settings)
                self.assertEqual((model.depth, model.node_count), (0, 1))
                np.testing.assert_array_equal(model.params.class_counts[0], counts)
                self.assertEqual(model.information_gain[0], 0.0)

    def test_baseline_limits_allow_splits_at_exact_minimum_sizes_and_repeat(self):
        features = np.arange(15, dtype=np.float64).reshape(-1, 1)
        labels = np.repeat(np.array([0, 1, 2], dtype=np.int64), 5)
        order = ("normal", "zebra_fixture", "alpha_fixture")
        settings = DecisionTreeSettings(max_depth=8, min_samples_split=10, min_samples_leaf=5, seed=116)

        model = fit(features, labels, order, settings)
        repeat = fit(features[::-1], labels[::-1], order, settings)

        self.assertEqual(model.settings, settings)
        self.assertEqual((model.depth, model.node_count), (2, 5))
        np.testing.assert_array_equal(model.params.class_counts[model.params.left_child == -1], np.eye(3) * 5)
        np.testing.assert_array_equal(model.predict_proba(features).argmax(axis=1), labels)
        for field in ("feature_index", "threshold", "left_child", "right_child", "class_counts"):
            np.testing.assert_array_equal(getattr(model.params, field), getattr(repeat.params, field))

    def test_adjacent_values_keep_the_split_when_the_midpoint_rounds_up(self):
        low = np.nextafter(1.0, 2.0)
        high = np.nextafter(low, 2.0)
        features = np.array([[low], [high]])
        labels = np.array([0, 1], dtype=np.int64)
        settings = DecisionTreeSettings(max_depth=1, min_samples_split=2, min_samples_leaf=1, seed=116)

        model = fit(features, labels, ("normal", "fixture"), settings)

        self.assertEqual(model.params.threshold[0], low)
        np.testing.assert_array_equal(model.predict_proba(features), np.eye(2))


class DecisionTreeBundleTests(unittest.TestCase):
    def test_export_preserves_bitwise_scores_and_class_order_at_the_exact_threshold(self):
        order = ("normal", "zebra_fixture", "alpha_fixture", "unused")
        preprocessor = Preprocessor.fit(["GET /fixture HTTP/1.1"])
        features = np.zeros((6, len(preprocessor.feature_names)))
        features[:, 3] = np.arange(6)
        labels = np.array([0, 0, 1, 1, 2, 2], dtype=np.int64)
        settings = DecisionTreeSettings(max_depth=1, min_samples_split=2, min_samples_leaf=1, seed=116)
        model = fit(features, labels, order, settings)
        label_map = LabelMap(1, tuple(
            ClassDefinition(index, class_id, class_id, (class_id,)) for index, class_id in enumerate(order)
        ))

        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            for name, payload in (("preprocessor", preprocessor.to_dict()), ("labels", label_map.to_dict())):
                (root / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")
            model.export(root / "decision_tree.npz")

            def component(name):
                return {"path": name, "sha256": hashlib.sha256((root / name).read_bytes()).hexdigest()}

            manifest = {
                "bundle_schema_version": 1,
                "bundle_id": "tree-fixture",
                "feature_schema_version": SUPPORTED_FEATURE_SCHEMA_VERSION,
                "label_schema_version": 1,
                "dataset_revision": "fixture",
                "split_ids": {"train": "train", "validation": "validation", "test": "test"},
                "shared": {"preprocessor": component("preprocessor.json"), "labels": component("labels.json")},
                "models": {"decision_tree": {
                    **component("decision_tree.npz"), "model_version": "tree-fixture-1",
                }},
            }
            (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            bundle = load_bundle(root)

        outcome = bundle.models["decision_tree"]
        self.assertIsInstance(outcome.handle, LoadedDecisionTreeHandle, outcome)
        handle = outcome.handle
        self.assertEqual(tuple(entry.class_id for entry in bundle.label_map.classes), order)
        self.assertEqual(handle.params.feature_index[0], 3)
        self.assertEqual(handle.params.threshold[0], 1.5)
        for arr in (handle.params.feature_index, handle.params.left_child, handle.params.right_child):
            np.testing.assert_array_equal(arr[1:], [-1, -1])
        probes = np.zeros((3, features.shape[1]))
        probes[:, 3] = [1.0, 1.5, np.nextafter(1.5, 2.0)]
        training_scores = model.predict_proba(probes)
        runtime_scores = predict_proba(probes, handle.params)
        np.testing.assert_array_equal(training_scores, [[1, 0, 0, 0], [1, 0, 0, 0], [0, 0.5, 0.5, 0]])
        self.assertEqual(training_scores.tobytes(), runtime_scores.tobytes())
        for row, scores, expected in zip(probes, training_scores, ("normal", "normal", "zebra_fixture")):
            index, confidence = handle.predict(row)
            self.assertEqual(index, scores.argmax())
            self.assertEqual(bundle.label_map.by_index(index).class_id, expected)
            self.assertEqual(confidence, scores[index])
