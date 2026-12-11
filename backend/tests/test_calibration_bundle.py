"""Optional calibration component: argmax preserved, old bundles unchanged, untrusted components rejected."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from backend.tests.test_bundle_and_readiness import build_valid_bundle, default_ann_arrays, default_decision_tree_arrays
from core.bundle_loader import load_bundle
from core.calibration import BundleCalibration, ModelCalibration, smooth_leaf_counts, temper
from core.features import FEATURE_NAMES
from core.models.decision_tree import DecisionTreeParams, predict_proba as tree_proba

CALIBRATION = {
    "calibration_version": 1,
    "models": {
        "logistic_regression": {"temperature": 2.5},
        "decision_tree": {"smoothing": 3.0},
        "ann": {"temperature": 1.7},
    },
    "fit": {"cohort": "validation"},
}


def attach(bundle_dir: Path, payload: object, *, sha256: str | None = None) -> None:
    data = json.dumps(payload).encode("utf-8")
    (bundle_dir / "calibration.json").write_bytes(data)
    manifest_path = bundle_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["calibration"] = {"path": "calibration.json", "sha256": sha256 or hashlib.sha256(data).hexdigest()}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def vector(bias_toward_malicious: bool = False) -> np.ndarray:
    return np.zeros(len(FEATURE_NAMES))


class CalibrationMathTests(unittest.TestCase):
    def test_temperature_scaling_matches_scaling_the_logits(self) -> None:
        logits = np.array([2.0, 0.5, -1.0, 0.0])
        probabilities = np.exp(logits) / np.exp(logits).sum()
        expected = np.exp(logits / 2.5) / np.exp(logits / 2.5).sum()
        np.testing.assert_allclose(temper(probabilities, 2.5), expected, rtol=1e-12)

    def test_temperature_never_changes_the_predicted_class_or_ties(self) -> None:
        rng = np.random.default_rng(3)
        logits = rng.normal(0, 6, (500, 9))
        logits[::7, 1] = logits[::7, 0]  # exact ties
        probabilities = np.exp(logits - logits.max(axis=1, keepdims=True))
        probabilities /= probabilities.sum(axis=1, keepdims=True)
        for temperature in (0.4, 1.0, 3.0, 40.0):
            np.testing.assert_array_equal(temper(probabilities, temperature).argmax(axis=1), probabilities.argmax(axis=1))

    def test_saturated_probabilities_stay_finite_and_normalised(self) -> None:
        # Logit gaps of 45: the top probability rounds to exactly 1.0 but the others keep their information.
        logits = np.array([[45.0, 0.0, 0.0], [0.0, 45.0, 0.0]])
        saturated = np.exp(logits - logits.max(axis=1, keepdims=True))
        saturated /= saturated.sum(axis=1, keepdims=True)
        self.assertEqual(saturated.max(), 1.0)
        result = temper(saturated, 5.0)
        self.assertTrue(np.isfinite(result).all())
        np.testing.assert_allclose(result.sum(axis=1), 1.0)
        np.testing.assert_array_equal(result.argmax(axis=1), [0, 1])
        self.assertLess(result.max(), 1.0)

    def test_smoothing_softens_a_pure_leaf_without_changing_the_winner(self) -> None:
        counts = np.array([[5, 0, 0], [3, 3, 0], [1, 4, 2]])
        smoothed = smooth_leaf_counts(counts, 2.0)
        np.testing.assert_array_equal(smoothed.argmax(axis=1), counts.argmax(axis=1))
        self.assertLess(smoothed[0, 0], 1.0)
        np.testing.assert_allclose(smoothed.sum(axis=1), 1.0)

    def test_tree_probability_with_zero_smoothing_is_the_raw_frequency(self) -> None:
        arrays = default_decision_tree_arrays()
        params = DecisionTreeParams(feature_count=len(FEATURE_NAMES), **arrays)
        x = np.zeros(len(FEATURE_NAMES))
        np.testing.assert_array_equal(tree_proba(x, params), tree_proba(x, params, 0.0))
        np.testing.assert_allclose(tree_proba(x, params, 1.0), [(4 + 1) / 7, (1 + 1) / 7])


class CalibrationValidationTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        loaded = BundleCalibration.from_dict(CALIBRATION)
        self.assertEqual(BundleCalibration.from_dict(loaded.to_dict()).models, loaded.models)

    def test_rejects_bad_parameters(self) -> None:
        bad = [
            {**CALIBRATION, "calibration_version": 2},
            {**CALIBRATION, "models": {"ann": {"temperature": 1.0}}},
            {**CALIBRATION, "models": {**CALIBRATION["models"], "ann": {"temperature": 0.0}}},
            {**CALIBRATION, "models": {**CALIBRATION["models"], "ann": {"temperature": float("nan")}}},
            {**CALIBRATION, "models": {**CALIBRATION["models"], "ann": {"temperature": True}}},
            {**CALIBRATION, "models": {**CALIBRATION["models"], "decision_tree": {"smoothing": -1}}},
            {**CALIBRATION, "models": {**CALIBRATION["models"], "decision_tree": {"temperature": 2.0}}},
            {**CALIBRATION, "models": {**CALIBRATION["models"], "unknown": {"temperature": 2.0}}},
        ]
        for payload in bad:
            with self.assertRaises(Exception, msg=str(payload)[:80]):
                BundleCalibration.from_dict(payload)


class CalibratedBundleTests(unittest.TestCase):
    def make(self) -> Path:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        bundle = Path(scratch.name) / "bundle_v1"
        weights = np.zeros((len(FEATURE_NAMES), 2))
        weights[FEATURE_NAMES.index("method_get"), 0] = 3.0
        build_valid_bundle(
            bundle, weights=weights, bias=np.array([0.0, 1.0]),
            decision_tree=default_decision_tree_arrays(FEATURE_NAMES.index("method_get")),
            ann=default_ann_arrays(),
        )
        return bundle

    def handles(self, bundle: Path):
        loaded = load_bundle(bundle)
        self.assertIsNone(loaded.shared_reason)
        return loaded, {name: outcome.handle for name, outcome in loaded.models.items()}

    def test_a_bundle_without_calibration_is_unchanged(self) -> None:
        loaded, handles = self.handles(self.make())
        self.assertIsNone(loaded.calibration)
        self.assertTrue(all(handle.calibration is None for handle in handles.values()))

    def test_calibration_softens_scores_and_keeps_every_class(self) -> None:
        bundle = self.make()
        _, raw = self.handles(bundle)
        attach(bundle, CALIBRATION)
        loaded, calibrated = self.handles(bundle)
        self.assertIsNotNone(loaded.calibration)
        pre = loaded.preprocessor
        for text in ("GET /a HTTP/1.1\nHost: a.test\n\n", "POST /a?x=1 HTTP/1.1\nHost: a.test\n\nb=2"):
            x = pre.transform_one(text)
            for name in raw:
                raw_class, raw_confidence = raw[name].predict(x)
                class_index, confidence = calibrated[name].predict(x)
                self.assertEqual(class_index, raw_class, name)
                self.assertLess(confidence, raw_confidence + 1e-12, name)
                probabilities = calibrated[name].predict_proba(x)
                self.assertAlmostEqual(float(probabilities.sum()), 1.0, places=12)
                self.assertEqual(int(probabilities.argmax()), raw_class)
                self.assertEqual(confidence, float(probabilities[class_index]))

    def test_a_pure_tree_leaf_no_longer_reports_certainty(self) -> None:
        bundle = self.make()
        arrays = default_decision_tree_arrays(FEATURE_NAMES.index("method_get"))
        arrays["class_counts"] = np.array([[5, 5], [10, 0], [0, 10]], dtype=np.int64)
        np.savez(bundle / "decision_tree.npz", **arrays)
        manifest = json.loads((bundle / "manifest.json").read_text())
        manifest["models"]["decision_tree"]["sha256"] = hashlib.sha256((bundle / "decision_tree.npz").read_bytes()).hexdigest()
        (bundle / "manifest.json").write_text(json.dumps(manifest))
        _, raw = self.handles(bundle)
        x = load_bundle(bundle).preprocessor.transform_one("GET /a HTTP/1.1\nHost: a.test\n\n")
        self.assertEqual(raw["decision_tree"].predict(x)[1], 1.0)
        attach(bundle, CALIBRATION)
        _, calibrated = self.handles(bundle)
        self.assertEqual(calibrated["decision_tree"].predict(x)[0], raw["decision_tree"].predict(x)[0])
        self.assertLess(calibrated["decision_tree"].predict(x)[1], 0.9)

    def test_a_tampered_calibration_is_rejected_not_ignored(self) -> None:
        bundle = self.make()
        attach(bundle, CALIBRATION, sha256="0" * 64)
        loaded = load_bundle(bundle)
        self.assertIsNotNone(loaded.shared_reason)
        self.assertTrue(all(outcome.status == "unavailable" for outcome in loaded.models.values()))

    def test_an_invalid_calibration_is_rejected(self) -> None:
        bundle = self.make()
        attach(bundle, {**CALIBRATION, "models": {"ann": {"temperature": 1.0}}})
        self.assertIsNotNone(load_bundle(bundle).shared_reason)

    def test_a_malformed_manifest_reference_is_rejected(self) -> None:
        bundle = self.make()
        manifest = json.loads((bundle / "manifest.json").read_text())
        manifest["calibration"] = {"path": "calibration.json"}
        (bundle / "manifest.json").write_text(json.dumps(manifest))
        self.assertIsNotNone(load_bundle(bundle).shared_reason)

    def test_a_missing_calibration_file_is_rejected(self) -> None:
        bundle = self.make()
        attach(bundle, CALIBRATION)
        (bundle / "calibration.json").unlink()
        self.assertIsNotNone(load_bundle(bundle).shared_reason)


if __name__ == "__main__":
    unittest.main()
