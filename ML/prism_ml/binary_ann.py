"""Fit and evaluate the binary ReLU ANN on prepared M3 cohorts."""

from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from .binary_milestone import BINARY_CLASS_ORDER, BinaryInputs
from .data_prep.wamm import PreparationError
from .trainers.train_ann import ANNFit, ANNSettings, fit

BINARY_ANN_SETTINGS = ANNSettings(
    hidden_width=32, epochs=30, learning_rate=0.001, l2=0.0, seed=116,
    batch_size=256, optimizer="adam",
)


@dataclass(frozen=True)
class BinaryANNResult:
    model: ANNFit
    evidence: dict[str, Any]


def evaluate_binary_ann(
    inputs: BinaryInputs, *, settings: ANNSettings = BINARY_ANN_SETTINGS,
) -> BinaryANNResult:
    """Fit with binary pilot labels and score the separate validation cohort."""
    train, validation = inputs.train, inputs.validation
    try:
        if not np.array_equal(np.unique(train.targets), (0, 1)):
            raise ValueError("Binary training requires both classes.")
        model = fit(train.features, train.targets, BINARY_CLASS_ORDER, settings)
    except (ValueError, FloatingPointError, OverflowError):
        raise PreparationError(
            "binary_ann", "fit_failed", "Expected both binary pilot classes and a finite ANN fit.",
        ) from None

    try:
        if validation.features.ndim != 2:
            raise ValueError("Validation requires a feature matrix.")
        with np.errstate(over="raise", invalid="raise", divide="raise", under="ignore"):
            scores = model.predict_proba(validation.features)
            predictions = scores.argmax(axis=1)
        metrics = _validation_metrics(validation.targets, predictions)
    except (ValueError, FloatingPointError, OverflowError):
        raise PreparationError(
            "binary_ann", "evaluation_failed", "Could not score finite ANN predictions against binary validation targets.",
        ) from None

    evidence = {
        "class_order": list(BINARY_CLASS_ORDER),
        "decision_rule": "Choose the largest softmax score. Equal scores select normal (index 0).",
        "confusion_axes": {"rows": "actual", "columns": "predicted", "class_order": list(BINARY_CLASS_ORDER)},
        "settings": {
            **asdict(settings),
            "effective_batch_size": min(settings.batch_size or len(train.targets), len(train.targets)),
        },
        "regularization": "L2 on hidden and output weights, scaled by 1 / (2 * train rows) in the loss.",
        "training_loss": list(model.training_loss),
        "train_support": train.class_rows(),
        **metrics,
    }
    return BinaryANNResult(model, evidence)


def _validation_metrics(targets: NDArray[np.int64], predictions: NDArray[np.int64]) -> dict[str, Any]:
    if (
        targets.shape != predictions.shape or not targets.size
        or not np.issubdtype(targets.dtype, np.integer)
        or np.any((targets != 0) & (targets != 1))
    ):
        raise ValueError("Validation requires one binary reference label per prediction.")

    # Actual-major order maps the four (target, prediction) pairs to TN, FP, FN, TP.
    cells = 2 * targets.astype(np.int64, copy=False) + predictions
    tn, fp, fn, tp = map(int, np.bincount(cells, minlength=4))
    metrics = {
        "confusion": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
        "validation_support": {"normal": tn + fp, "malicious": fn + tp},
        "accuracy": (tn + tp) / len(targets),
        "malicious_precision": tp / (tp + fp) if tp + fp else None,
        "malicious_recall": tp / (tp + fn) if tp + fn else None,
        "malicious_f1": 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None,
    }
    reasons = {
        "malicious_precision": "No predicted malicious rows.",
        "malicious_recall": "No reference malicious rows.",
        "malicious_f1": "No reference or predicted malicious rows.",
    }
    metrics["undefined_metrics"] = {name: reason for name, reason in reasons.items() if metrics[name] is None}
    return metrics
