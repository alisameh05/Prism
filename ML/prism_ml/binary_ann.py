"""Fit and evaluate the binary ReLU ANN on prepared M3 cohorts."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, TYPE_CHECKING

import numpy as np

from .binary_metrics import BINARY_CLASS_ORDER, binary_validation_metrics
from .data_prep.wamm import PreparationError
from .trainers.train_ann import ANNFit, ANNSettings, fit

if TYPE_CHECKING:
    from .binary_milestone import BinaryInputs

BINARY_ANN_SETTINGS = ANNSettings(
    hidden_width=32, epochs=30, learning_rate=0.001, l2=0.0, seed=116,
    batch_size=256, optimizer="adam",
)


@dataclass(frozen=True)
class BinaryANNResult:
    model: ANNFit
    evidence: dict[str, Any]
    validation_metrics: dict[str, Any]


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
        if validation.features.ndim != 2 or not validation.targets.size:
            raise ValueError("Validation requires a feature matrix and targets.")
        with np.errstate(over="raise", invalid="raise", divide="raise", under="ignore"):
            scores = model.predict_proba(validation.features)
            predictions = scores.argmax(axis=1)
        metrics = binary_validation_metrics(validation.targets, predictions)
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
        "confusion": metrics["confusion_counts"],
        "validation_support": metrics["support"],
        "accuracy": metrics["accuracy"],
        "malicious_precision": metrics["malicious_precision"],
        "malicious_recall": metrics["malicious_recall"],
        "malicious_f1": metrics["malicious_f1"],
        "undefined_metrics": metrics["undefined_metrics"],
    }
    return BinaryANNResult(model, evidence, metrics)
