"""Numerical checks for the multiclass Logistic Regression trainer."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from core.bundle_loader import LoadedLogisticRegressionHandle, load_bundle
from core.contracts import SUPPORTED_FEATURE_SCHEMA_VERSION, ClassDefinition, LabelMap
from core.features import Preprocessor
from core.models.logistic_regression import LogisticRegressionParams, predict_proba
from prism_ml.trainers.train_lr import LogisticRegressionSettings, fit, loss_and_gradients


class LogisticRegressionMathTests(unittest.TestCase):
    def test_analytical_gradients_match_centered_finite_differences(self):
        features = np.array([[1.0, -2.0], [-0.5, 3.0], [2.0, 0.5], [0.0, -1.0]])
        labels = np.array([2, 0, 2, 1], dtype=np.int64)
        params = LogisticRegressionParams(
            weights=np.array([[0.3, -0.4, 0.2], [0.05, 0.8, -0.6]]),
            bias=np.array([0.1, 0.7, -0.2]),
        )
        l2 = 0.7
        loss, weight_gradient, bias_gradient = loss_and_gradients(features, labels, params, l2=l2)
        unregularized_loss, unregularized_weights, unregularized_bias = loss_and_gradients(
            features, labels, params, l2=0.0,
        )
        # The squared weights sum to 1.2925. Bias is excluded from the penalty.
        self.assertAlmostEqual(loss - unregularized_loss, 0.7 * 1.2925 / 8.0)
        np.testing.assert_allclose(weight_gradient - unregularized_weights, 0.7 / 4.0 * params.weights)
        np.testing.assert_array_equal(bias_gradient, unregularized_bias)

        epsilon = 1e-6
        for values, analytical in ((params.weights, weight_gradient), (params.bias, bias_gradient)):
            numerical = np.empty_like(values)
            for index in np.ndindex(values.shape):
                original = values[index]
                values[index] = original + epsilon
                above, _, _ = loss_and_gradients(features, labels, params, l2=l2)
                values[index] = original - epsilon
                below, _, _ = loss_and_gradients(features, labels, params, l2=l2)
                values[index] = original
                numerical[index] = (above - below) / (2 * epsilon)
            np.testing.assert_allclose(analytical, numerical, rtol=0, atol=1e-7)

    def test_one_epoch_matches_a_worked_full_batch_update(self):
        # For x=1,2 and labels 0,2, the initial weight row at seed 116 is
        # (-0.0064797658, 0.0003234495, 0.0096508614), and initial bias is zero.
        # Subtract 0.1 times the mean error gradients, with 0.2 W / 2 added to dW.
        result = fit(
            np.array([[1.0], [2.0]]), np.array([0, 2], dtype=np.int64),
            ("normal", "unused", "other"), LogisticRegressionSettings(epochs=1, learning_rate=0.1, l2=0.2, seed=116),
        )
        np.testing.assert_allclose(
            result.params.weights, [[-0.005779044610555, -0.049606445345244, 0.058845089574281]],
            rtol=0, atol=1e-14,
        )
        np.testing.assert_allclose(
            result.params.bias, [0.017048271530384, -0.033289472694073, 0.016241201163689],
            rtol=0, atol=1e-14,
        )
        self.assertEqual(result.class_order, ("normal", "unused", "other"))
        self.assertEqual(result.validation_loss, ())

    def test_loss_stays_finite_for_a_target_with_underflowed_probability(self):
        params = LogisticRegressionParams(np.array([[1000.0, 0.0, -1000.0]]), np.zeros(3))
        loss, weight_gradient, bias_gradient = loss_and_gradients(
            np.ones((1, 1)), np.array([2], dtype=np.int64), params, l2=0.0,
        )
        self.assertEqual(loss, 2000.0)
        np.testing.assert_array_equal(weight_gradient, [[1.0, 0.0, -1.0]])
        np.testing.assert_array_equal(bias_gradient, [1.0, 0.0, -1.0])


class LogisticRegressionBundleTests(unittest.TestCase):
    def test_fit_records_learning_and_exports_all_ordered_score_columns(self):
        class_order = ("normal", "zebra_fixture", "alpha_fixture")
        requests = ["GET /a HTTP/1.1", "POST /aaaa HTTP/1.1", "PUT /aaaaaa HTTP/1.1"]
        preprocessor = Preprocessor.fit(requests)
        features = preprocessor.transform(requests)
        labels = np.arange(3, dtype=np.int64)
        settings = LogisticRegressionSettings(epochs=100, learning_rate=0.1, l2=0.01, seed=116)
        features.setflags(write=False)
        labels.setflags(write=False)
        validation = (features[[2, 0]], labels[[2, 0]])
        model = fit(features, labels, class_order, settings, validation=validation)
        repeat = fit(features, labels, class_order, settings, validation=validation)
        train_only = fit(features, labels, class_order, settings)

        self.assertEqual(model.settings, settings)
        self.assertEqual(len(model.training_loss), settings.epochs)
        self.assertEqual(len(model.validation_loss), settings.epochs)
        self.assertTrue(np.all(np.isfinite(model.training_loss)))
        self.assertTrue(np.all(np.isfinite(model.validation_loss)))
        self.assertLess(model.training_loss[-1], model.training_loss[0])
        self.assertLess(model.validation_loss[-1], model.validation_loss[0])
        self.assertEqual(model.training_loss, repeat.training_loss)
        self.assertEqual(model.validation_loss, repeat.validation_loss)
        validation_loss, _, _ = loss_and_gradients(
            *validation, model.params, l2=settings.l2 * len(validation[1]) / len(labels),
        )
        self.assertAlmostEqual(model.validation_loss[-1], validation_loss)
        for other in (repeat, train_only):
            np.testing.assert_array_equal(model.params.weights, other.params.weights)
            np.testing.assert_array_equal(model.params.bias, other.params.bias)

        label_map = LabelMap(1, tuple(
            ClassDefinition(index, class_id, class_id, (class_id,))
            for index, class_id in enumerate(class_order)
        ))
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            for name, payload in (("preprocessor", preprocessor.to_dict()), ("labels", label_map.to_dict())):
                (root / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")
            model.export(root / "logistic_regression.npz")

            def component(name):
                return {"path": name, "sha256": hashlib.sha256((root / name).read_bytes()).hexdigest()}

            manifest = {
                "bundle_schema_version": 1,
                "bundle_id": "lr-fixture",
                "feature_schema_version": SUPPORTED_FEATURE_SCHEMA_VERSION,
                "label_schema_version": 1,
                "dataset_revision": "fixture",
                "split_ids": {"train": "train", "validation": "validation", "test": "test"},
                "shared": {"preprocessor": component("preprocessor.json"), "labels": component("labels.json")},
                "models": {"logistic_regression": {
                    **component("logistic_regression.npz"), "model_version": "lr-fixture-1",
                }},
            }
            (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            bundle = load_bundle(root)

        outcome = bundle.models["logistic_regression"]
        self.assertIsInstance(outcome.handle, LoadedLogisticRegressionHandle, outcome)
        self.assertEqual(tuple(entry.class_id for entry in bundle.label_map.classes), model.class_order)
        scores = model.predict_proba(features)
        runtime_scores = predict_proba(bundle.preprocessor.transform(requests), outcome.handle.params)
        self.assertEqual(scores.shape, (3, 3))
        self.assertEqual(scores.tobytes(), runtime_scores.tobytes())
        np.testing.assert_array_equal(scores.argmax(axis=1), labels)
        for request, expected_class in zip(requests, class_order):
            row = bundle.preprocessor.transform_one(request)
            training_scores = model.predict_proba(row)
            runtime_index, runtime_score = outcome.handle.predict(row)
            self.assertEqual(bundle.label_map.by_index(runtime_index).class_id, expected_class)
            self.assertEqual(float(training_scores[runtime_index]), runtime_score)
