"""Fit probability calibration on the validation cohort only, then report it on held-out data after the freeze.

Logistic Regression and the ANN get one temperature, the Decision Tree a leaf pseudo-count. Neither changes any
predicted class (see ``core.calibration``). The held-out cohort is never read by ``fit_calibration``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Sequence

import numpy as np

from core.calibration import BundleCalibration, ModelCalibration, temper
from core.contracts import ArtifactValidationError, MODEL_IDS
from core.models import decision_tree

from .data_prep.prepare import _publish
from .data_prep.wamm import PreparationError
from .experiment_inputs import open_experiment_inputs
from .held_out import _load_preprocessor, _load_winner, _read_freeze, _verify_evaluation_split
from .measure_baselines import save_evidence

STAGE = "calibration"
CALIBRATION_FILE = "calibration.json"
REPORT_FILE = "calibration_report.json"
HELD_OUT_REPORT_FILE = "calibration_held_out.json"
ECE_BINS = 15
TEMPERATURE_RANGE = (0.05, 100.0)
SMOOTHING_GRID = np.concatenate(([0.0], np.logspace(-3, 2.5, 60)))


def expected_calibration_error(probabilities: np.ndarray, labels: np.ndarray, bins: int = ECE_BINS) -> float:
    """Weighted gap between top-class confidence and accuracy over equal-width confidence bins."""

    confidence = probabilities.max(axis=1)
    correct = probabilities.argmax(axis=1) == labels
    edges = np.linspace(0.0, 1.0, bins + 1)
    index = np.clip(np.digitize(confidence, edges[1:-1], right=True), 0, bins - 1)
    total = 0.0
    for bin_index in range(bins):
        mask = index == bin_index
        if mask.any():
            total += mask.mean() * abs(float(correct[mask].mean()) - float(confidence[mask].mean()))
    return total


def negative_log_likelihood(probabilities: np.ndarray, labels: np.ndarray) -> float:
    true = probabilities[np.arange(len(labels)), labels]
    return float(-np.mean(np.log(np.maximum(true, 1e-300))))


def brier_score(probabilities: np.ndarray, labels: np.ndarray) -> float:
    target = np.zeros_like(probabilities)
    target[np.arange(len(labels)), labels] = 1.0
    return float(np.mean(np.sum((probabilities - target) ** 2, axis=1)))


def _summary(probabilities: np.ndarray, labels: np.ndarray) -> dict[str, float]:
    confidence = probabilities.max(axis=1)
    return {
        "ece": expected_calibration_error(probabilities, labels),
        "nll": negative_log_likelihood(probabilities, labels),
        "brier": brier_score(probabilities, labels),
        "accuracy": float(np.mean(probabilities.argmax(axis=1) == labels)),
        "mean_confidence": float(confidence.mean()),
        "share_confidence_at_least_0_99": float(np.mean(confidence >= 0.99)),
        "share_confidence_exactly_1": float(np.mean(confidence >= 1.0)),
    }


def fit_temperature(probabilities: np.ndarray, labels: np.ndarray) -> float:
    """Minimise validation NLL over log-temperature by golden-section search inside TEMPERATURE_RANGE."""

    log_p = np.log(np.maximum(probabilities, 1e-300))
    rows = np.arange(len(labels))

    def loss(log_t: float) -> float:
        scaled = log_p / np.exp(log_t)
        scaled -= scaled.max(axis=1, keepdims=True)
        log_norm = np.log(np.exp(scaled).sum(axis=1))
        return float(np.mean(log_norm - scaled[rows, labels]))

    low, high = np.log(TEMPERATURE_RANGE[0]), np.log(TEMPERATURE_RANGE[1])
    ratio = (np.sqrt(5.0) - 1.0) / 2.0
    left, right = high - ratio * (high - low), low + ratio * (high - low)
    loss_left, loss_right = loss(left), loss(right)
    for _ in range(80):
        if loss_left < loss_right:
            high, right, loss_right = right, left, loss_left
            left = high - ratio * (high - low)
            loss_left = loss(left)
        else:
            low, left, loss_left = left, right, loss_right
            right = low + ratio * (high - low)
            loss_right = loss(right)
    return float(np.exp((low + high) / 2.0))


def leaf_class_counts(features: np.ndarray, params: decision_tree.DecisionTreeParams) -> np.ndarray:
    """Class counts of the leaf each row reaches, by vectorised traversal. Matches ``predict_proba`` leaves."""

    x = np.asarray(features, dtype=np.float64)
    node = np.zeros(len(x), dtype=np.int64)
    rows = np.arange(len(x))
    for _ in range(int(params.feature_index.shape[0])):
        active = params.left_child[node] != -1
        if not active.any():
            break
        current = node[active]
        goes_left = x[rows[active], params.feature_index[current]] <= params.threshold[current]
        node[active] = np.where(goes_left, params.left_child[current], params.right_child[current])
    return params.class_counts[node].astype(np.float64)


def fit_smoothing(counts: np.ndarray, labels: np.ndarray) -> float:
    """Pick the leaf pseudo-count with the lowest validation NLL from a fixed log-spaced grid."""

    rows = np.arange(len(labels))
    totals = counts.sum(axis=1)
    classes = counts.shape[1]
    best_alpha, best_loss = 0.0, np.inf
    for alpha in SMOOTHING_GRID:
        true = (counts[rows, labels] + alpha) / (totals + alpha * classes)
        loss = float(-np.mean(np.log(np.maximum(true, 1e-300))))
        if loss < best_loss - 1e-12:
            best_alpha, best_loss = float(alpha), loss
    return best_alpha


def _winner_params(loaded: Any) -> Any:
    return loaded.predict.keywords["params"]


def _frozen_models(freeze_dir: Path, freeze: dict[str, Any], features: int, classes: int) -> dict[str, Any]:
    return {
        winner["family"]: _load_winner(freeze_dir, winner, features, classes, stage=STAGE)
        for winner in freeze["winners"]
    }


def _calibrated_probabilities(
    model_id: str, loaded: Any, calibration: ModelCalibration | None, features: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    raw = loaded.predict(features)
    if calibration is None:
        return raw, raw
    if model_id == "decision_tree":
        return raw, loaded.predict(features, smoothing=float(calibration.smoothing or 0.0))
    return raw, calibration.apply_to_probabilities(raw)


def fit_calibration(
    inputs_dir: Path, inputs_id: str, freeze_dir: Path, freeze_id: str, output: Path,
) -> str:
    """Fit all three calibrations on the frozen validation cohort and publish calibration.json with its evidence."""

    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise PreparationError(STAGE, "output_dir_exists", "Supply a fresh calibration output directory.")
    try:
        if any(output.resolve().is_relative_to(path.resolve()) for path in (inputs_dir, freeze_dir)):
            raise PreparationError(STAGE, "output_inside_input", "Keep calibration evidence outside the frozen inputs.")
        freeze_dir = freeze_dir.resolve(strict=True)
        freeze = _read_freeze(freeze_dir, freeze_id, stage=STAGE)
        inputs = open_experiment_inputs(inputs_dir.resolve(), inputs_id)
        if freeze["inputs_id"] != inputs.identity:
            raise PreparationError(STAGE, "freeze_mismatch", "The validation inputs differ from the frozen selection.")
        order = list(inputs.manifest["class_order"])
        features, labels = inputs.load_cohort("validation")
        models = _frozen_models(freeze_dir, freeze, features.shape[1], len(order))

        parameters: dict[str, ModelCalibration] = {}
        report: dict[str, Any] = {}
        for model_id, loaded in models.items():
            raw = loaded.predict(features)
            if model_id == "decision_tree":
                counts = leaf_class_counts(features, _winner_params(loaded))
                smoothing = fit_smoothing(counts, labels)
                calibration = ModelCalibration(smoothing=smoothing)
                calibrated = loaded.predict(features, smoothing=smoothing)
                fitted: dict[str, Any] = {"smoothing": smoothing}
            else:
                temperature = fit_temperature(raw, labels)
                calibration = ModelCalibration(temperature=temperature)
                calibrated = calibration.apply_to_probabilities(raw)
                fitted = {"temperature": temperature}
            if not np.array_equal(raw.argmax(axis=1), calibrated.argmax(axis=1)):
                raise PreparationError(STAGE, "class_changed", "Calibration changed a predicted class.")
            parameters[model_id] = calibration
            report[model_id] = {
                "parameters": fitted,
                "validation_before": _summary(raw, labels),
                "validation_after": _summary(calibrated, labels),
            }

        evidence = {
            "cohort": "validation", "rows": int(len(labels)), "freeze_sha256": freeze_id, "inputs_id": inputs.identity,
            "objective": "negative log-likelihood", "ece_bins": ECE_BINS,
            "held_out_used": False,
        }
        document = BundleCalibration(models=parameters, fit=evidence)
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".calibration-", dir=output.parent) as scratch:
            staged = Path(scratch) / "publish"
            staged.mkdir()
            save_evidence(staged / CALIBRATION_FILE, document.to_dict())
            save_evidence(staged / REPORT_FILE, {"report_version": 1, "fit": evidence, "models": report})
            digest = hashlib.sha256((staged / CALIBRATION_FILE).read_bytes()).hexdigest()
            _publish(staged, output, stage=STAGE)
        return digest
    except OSError:
        raise PreparationError(STAGE, "filesystem_error", "Could not read inputs or publish calibration evidence.") from None
    except (KeyError, TypeError, ValueError, FloatingPointError, OverflowError, ArtifactValidationError):
        raise PreparationError(STAGE, "invalid_calibration_input", "Could not fit calibration on the verified validation cohort.") from None


def read_calibration(directory: Path, calibration_id: str) -> BundleCalibration:
    """Read calibration.json only if its bytes match the recorded digest."""

    try:
        payload = (directory.resolve(strict=True) / CALIBRATION_FILE).read_bytes()
        if hashlib.sha256(payload).hexdigest() != calibration_id:
            raise ValueError
        return BundleCalibration.from_dict(json.loads(payload))
    except (OSError, ValueError, ArtifactValidationError):
        raise PreparationError(STAGE, "calibration_mismatch", "Cannot verify the calibration file.") from None


def report_held_out_calibration(
    freeze_dir: Path, freeze_id: str, handoff_dir: Path, split_dir: Path, selected_dir: Path,
    calibration_dir: Path, calibration_id: str, output: Path, *, source: Any,
) -> None:
    """Report calibration quality on the held-out cohort. For reporting only: nothing here selects or tunes."""

    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise PreparationError(STAGE, "output_dir_exists", "Supply a fresh held-out calibration directory.")
    try:
        freeze_dir = freeze_dir.resolve(strict=True)
        freeze = _read_freeze(freeze_dir, freeze_id, stage=STAGE)
        calibration = read_calibration(calibration_dir, calibration_id)
        if calibration.fit.get("freeze_sha256") != freeze_id:
            raise PreparationError(STAGE, "freeze_mismatch", "The calibration was not fitted on this freeze.")
        inputs = freeze["inputs"]
        class_ids = inputs["class_order"]
        preprocessor = _load_preprocessor(selected_dir.resolve(strict=True), inputs, stage=STAGE)
        models = _frozen_models(freeze_dir, freeze, len(preprocessor.feature_names), len(class_ids))
        split = _verify_evaluation_split(split_dir, handoff_dir, inputs, source, stage=STAGE)
        rows = split.read_test_rows()
        features = preprocessor.transform(rows.request_texts)
        labels = np.asarray(rows.label_indices, dtype=np.int64)
        report: dict[str, Any] = {}
        for model_id in MODEL_IDS:
            raw, calibrated = _calibrated_probabilities(model_id, models[model_id], calibration.for_model(model_id), features)
            if not np.array_equal(raw.argmax(axis=1), calibrated.argmax(axis=1)):
                raise PreparationError(STAGE, "class_changed", "Calibration changed a predicted class.")
            report[model_id] = {"held_out_before": _summary(raw, labels), "held_out_after": _summary(calibrated, labels)}
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".calibration-held-out-", dir=output.parent) as scratch:
            staged = Path(scratch) / "publish"
            staged.mkdir()
            save_evidence(staged / HELD_OUT_REPORT_FILE, {
                "report_version": 1, "scope": "reporting_only", "calibration_sha256": calibration_id,
                "freeze_sha256": freeze_id, "rows": int(len(labels)), "models": report,
            })
            _publish(staged, output, stage=STAGE)
    except OSError:
        raise PreparationError(STAGE, "filesystem_error", "Could not read inputs or publish held-out calibration evidence.") from None
    except (KeyError, TypeError, ValueError, FloatingPointError, OverflowError, ArtifactValidationError):
        raise PreparationError(STAGE, "invalid_calibration_input", "Could not report calibration on the held-out cohort.") from None


__all__: Sequence[str] = (
    "CALIBRATION_FILE", "expected_calibration_error", "fit_calibration", "fit_smoothing", "fit_temperature",
    "leaf_class_counts", "read_calibration", "report_held_out_calibration", "temper",
)
