"""Numerical and bundle checks for the multiclass ANN trainer."""

from dataclasses import replace
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from core.bundle_loader import LoadedANNHandle, load_bundle
from core.contracts import SUPPORTED_FEATURE_SCHEMA_VERSION, ClassDefinition, LabelMap
from core.features import Preprocessor
from core.models.ann import ANNParams, forward_pass, predict_proba
from prism_ml.trainers.train_ann import ANNSettings, fit, loss_and_gradients


class ANNMathTests(unittest.TestCase):
    def test_regularized_gradients_match_centered_finite_differences(self):
        features = np.array([[2.0, -1.0], [-1.0, 2.0], [1.0, 1.0]])
        labels = np.array([2, 0, 2], dtype=np.int64)
        params = ANNParams(
            hidden_weights=np.array([[0.6, -0.3], [-0.4, 0.8]]),
            hidden_bias=np.array([0.3, -0.2]),
            output_weights=np.array([[0.4, -0.2, 0.5], [-0.7, 0.2, 0.1]]),
            output_bias=np.array([0.1, 0.4, -0.2]),
        )
        self.assertGreater(float(np.min(np.abs(features @ params.hidden_weights + params.hidden_bias))), 0.1)
        l2 = 0.6
        loss, gradients = loss_and_gradients(features, labels, params, l2=l2)
        unregularized_loss, unregularized = loss_and_gradients(features, labels, params, l2=0.0)
        self.assertAlmostEqual(loss - unregularized_loss, 0.224)

        epsilon = 1e-6
        for name, values in vars(params).items():
            with self.subTest(parameter=name):
                analytical = getattr(gradients, name)
                regularization = 0.2 * values if name.endswith("weights") else np.zeros_like(values)
                np.testing.assert_allclose(analytical - getattr(unregularized, name), regularization, atol=1e-15)
                numerical = np.empty_like(values)
                for index in np.ndindex(values.shape):
                    original = values[index]
                    values[index] = original + epsilon
                    above, _ = loss_and_gradients(features, labels, params, l2=l2)
                    values[index] = original - epsilon
                    below, _ = loss_and_gradients(features, labels, params, l2=l2)
                    values[index] = original
                    numerical[index] = (above - below) / (2 * epsilon)
                np.testing.assert_allclose(analytical, numerical, rtol=0, atol=1e-7)

    def test_loss_stays_finite_when_the_target_probability_underflows(self):
        params = ANNParams(np.ones((1, 1)), np.zeros(1), np.array([[1000.0, 0.0, -1000.0]]), np.zeros(3))
        loss, gradients = loss_and_gradients(np.ones((1, 1)), np.array([2], dtype=np.int64), params, l2=0.0)
        self.assertEqual(loss, 2000.0)
        np.testing.assert_array_equal(gradients.output_bias, [1.0, 0.0, -1.0])

    def test_one_epoch_matches_a_worked_gradient_descent_update(self):
        # Seed 116 starts at W1=-0.9163772700401775 and
        # W2=(0.03234494616244185, 0.9650861425254499, -1.6755003497827419).
        # Only the first row activates ReLU. Its hidden delta is 0.25781704848906257.
        # Subtract 0.1 times each gradient, including 0.2 / 2 times each weight.
        model = fit(
            np.array([[-1.0], [1.0]]), np.array([0, 2], dtype=np.int64), ("normal", "missing", "other"),
            ANNSettings(hidden_width=1, epochs=1, learning_rate=0.1, l2=0.2, seed=116),
        )
        np.testing.assert_allclose(model.params.hidden_weights, [[-0.8814317924908696]], rtol=0, atol=1e-14)
        np.testing.assert_allclose(model.params.hidden_bias, [-0.025781704848906257], rtol=0, atol=1e-14)
        np.testing.assert_allclose(
            model.params.output_weights, [[0.06496935556701885, 0.9251785126454375, -1.661436436696358]],
            rtol=0, atol=1e-14,
        )
        np.testing.assert_allclose(
            model.params.output_bias, [0.019287803117112295, -0.04968447433602461, 0.030396671218912326],
            rtol=0, atol=1e-14,
        )
        self.assertEqual(len(model.training_loss), 1)
        self.assertEqual(model.validation_loss, ())

    def test_first_two_adam_updates_match_worked_values(self):
        features = np.array([[-1.0], [1.0]])
        labels = np.array([0, 2], dtype=np.int64)
        class_order = ("normal", "missing", "other")
        # Use the same initialization and L2 as the gradient-descent example.
        # For W1, g1=-0.34945477549308035 and g2=-0.17715015783629667.
        # After step 2, its bias-corrected moments are -0.25876813462108894
        # and 0.07672771380501706. Apply the update to each weight and bias.
        expected = (
            ANNParams(
                np.array([[-0.8163772729017781]]), np.array([-0.0999999961212807]),
                np.array([[0.13234494309725237, 0.8650861450312364, -1.575500356893138]]),
                np.array([0.09999999481537662, -0.09999999798729886, 0.09999999671016618]),
            ),
            ANNParams(
                np.array([[-0.7229583941475622]]), np.array([-0.18869104717888915]),
                np.array([[0.22903844849995192, 0.767818758248477, -1.4763242878786755]]),
                np.array([0.19764216019310715, -0.19893113169112367, 0.1994690031801336]),
            ),
        )
        for step, params in enumerate(expected, start=1):
            with self.subTest(step=step):
                model = fit(features, labels, class_order, ANNSettings(
                    hidden_width=1, epochs=step, learning_rate=0.1, l2=0.2, seed=116, optimizer="adam",
                ))
                for name, values in vars(params).items():
                    np.testing.assert_allclose(getattr(model.params, name), values, rtol=0, atol=1e-14)


class ANNFitTests(unittest.TestCase):
    def test_optimizers_start_with_identical_seeded_parameters(self):
        # Zero features and balanced binary labels give exactly zero gradients
        # at initialization, so the fitted arrays still hold the initial values.
        features = np.zeros((2, 3))
        labels = np.array([0, 1], dtype=np.int64)
        class_order = ("normal", "fixture")
        settings = ANNSettings(hidden_width=6, epochs=1, learning_rate=0.1, l2=0.0, seed=116)
        descent = fit(features, labels, class_order, settings)
        adam = fit(features, labels, class_order, replace(settings, optimizer="adam"))
        self.assertEqual(descent.settings.optimizer, "gradient_descent")
        self.assertEqual(adam.settings.optimizer, "adam")
        for name, initial in vars(descent.params).items():
            self.assertEqual(initial.tobytes(), getattr(adam.params, name).tobytes())

    def test_seeded_minibatches_learn_and_record_full_epoch_losses(self):
        settings = ANNSettings(hidden_width=6, epochs=60, batch_size=2, learning_rate=0.1, l2=0.02, seed=116)
        for run in (settings, replace(settings, optimizer="adam")):
            with self.subTest(optimizer=run.optimizer):
                self._check_seeded_minibatch_fit(run)

    def _check_seeded_minibatch_fit(self, settings: ANNSettings):
        features = np.array([[-2.0, -2.0], [-1.8, -2.2], [2.0, -2.0], [2.1, -1.8], [0.0, 2.0]])
        labels = np.array([0, 0, 1, 1, 2], dtype=np.int64)
        validation = (np.array([[0.1, 1.8], [-2.1, -1.9], [2.2, -2.1]]), np.array([2, 0, 1], dtype=np.int64))
        features.setflags(write=False)
        labels.setflags(write=False)
        class_order = ("normal", "zebra_fixture", "alpha_fixture")
        model = fit(features, labels, class_order, settings, validation=validation)
        repeat = fit(features, labels, class_order, settings, validation=validation)
        train_only = fit(features, labels, class_order, settings)

        self.assertEqual(model.settings, settings)
        self.assertEqual(model.class_order, class_order)
        self.assertEqual(model.params.hidden_weights.shape, (2, 6))
        self.assertEqual(model.params.output_weights.shape, (6, 3))
        for history in (model.training_loss, model.validation_loss):
            self.assertEqual(len(history), settings.epochs)
            self.assertTrue(np.all(np.isfinite(history)))
            self.assertLess(history[-1], history[0])
        self.assertEqual(model.training_loss, repeat.training_loss)
        self.assertEqual(model.validation_loss, repeat.validation_loss)
        self.assertEqual(model.training_loss, train_only.training_loss)
        self.assertEqual(train_only.validation_loss, ())
        for name, values in vars(model.params).items():
            self.assertEqual(values.tobytes(), getattr(repeat.params, name).tobytes())
            self.assertEqual(values.tobytes(), getattr(train_only.params, name).tobytes())

        training_loss, _ = loss_and_gradients(features, labels, model.params, l2=settings.l2)
        validation_loss, _ = loss_and_gradients(
            *validation, model.params, l2=settings.l2 * len(validation[1]) / len(labels),
        )
        self.assertAlmostEqual(model.training_loss[-1], training_loss)
        self.assertAlmostEqual(model.validation_loss[-1], validation_loss)

    def test_bundle_v1_reload_preserves_score_bits_and_class_order(self):
        settings = ANNSettings(hidden_width=6, epochs=100, batch_size=2, learning_rate=0.1, l2=0.01, seed=116)
        for run in (settings, replace(settings, optimizer="adam")):
            with self.subTest(optimizer=run.optimizer):
                self._check_bundle_v1_reload(run)

    def _check_bundle_v1_reload(self, settings: ANNSettings):
        class_order = ("normal", "zebra_fixture", "alpha_fixture")
        requests = ["GET /a HTTP/1.1", "POST /aaaa HTTP/1.1", "PUT /aaaaaa HTTP/1.1"]
        preprocessor = Preprocessor.fit(requests)
        features = preprocessor.transform(requests)
        labels = np.arange(len(class_order), dtype=np.int64)
        model = fit(features, labels, class_order, settings)
        label_map = LabelMap(1, tuple(
            ClassDefinition(index, class_id, class_id, (class_id,))
            for index, class_id in enumerate(class_order)
        ))

        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "preprocessor.json").write_text(json.dumps(preprocessor.to_dict()), encoding="utf-8")
            (root / "labels.json").write_text(json.dumps(label_map.to_dict()), encoding="utf-8")
            model.export(root / "ann.npz")

            def component(name):
                return {"path": name, "sha256": hashlib.sha256((root / name).read_bytes()).hexdigest()}

            manifest = {
                "bundle_schema_version": 1,
                "bundle_id": "ann-fixture",
                "feature_schema_version": SUPPORTED_FEATURE_SCHEMA_VERSION,
                "label_schema_version": 1,
                "dataset_revision": "fixture",
                "split_ids": {"train": "train", "validation": "validation", "test": "test"},
                "shared": {"preprocessor": component("preprocessor.json"), "labels": component("labels.json")},
                "models": {"ann": {**component("ann.npz"), "model_version": "ann-fixture-1"}},
            }
            (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            bundle = load_bundle(root)

        outcome = bundle.models["ann"]
        self.assertIsInstance(outcome.handle, LoadedANNHandle, outcome)
        self.assertEqual(tuple(entry.class_id for entry in bundle.label_map.classes), model.class_order)
        scores = forward_pass(features, model.params).scores
        runtime_scores = predict_proba(bundle.preprocessor.transform(requests), outcome.handle.params)
        self.assertEqual(scores.shape, (3, 3))
        self.assertEqual(scores.tobytes(), runtime_scores.tobytes())
        self.assertEqual(scores.tobytes(), model.predict_proba(features).tobytes())
        np.testing.assert_allclose(scores.sum(axis=1), 1.0, rtol=0, atol=1e-15)
        np.testing.assert_array_equal(scores.argmax(axis=1), labels)
        for index, request in enumerate(requests):
            row = bundle.preprocessor.transform_one(request)
            training_scores = model.predict_proba(row)
            runtime_index, runtime_score = outcome.handle.predict(row)
            self.assertEqual(runtime_index, index)
            self.assertEqual(bundle.label_map.by_index(runtime_index).class_id, class_order[index])
            self.assertEqual(float(training_scores[runtime_index]), runtime_score)
