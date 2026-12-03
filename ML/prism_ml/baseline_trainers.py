"""Synchronous training adapters for the isolated baseline workers."""

from .baseline_jobs import Baseline, FitInput
from .trainers.train_lr import LogisticRegressionSettings, fit


def fit_logistic_regression(inputs: FitInput, baseline: Baseline) -> None:
    """Run one unweighted fit on the worker's training rows."""
    if baseline.model_id != "logistic_regression" or baseline.imbalance_treatment != "unweighted":
        raise ValueError("Expected the unweighted Logistic Regression baseline.")
    settings = baseline.settings
    if settings.keys() != {"optimizer", "epochs", "learning_rate", "l2"} or settings["optimizer"] != "gradient_descent":
        raise ValueError("Expected Logistic Regression gradient descent settings.")
    epochs = settings["epochs"]
    learning_rate = settings["learning_rate"]
    l2 = settings["l2"]
    if type(epochs) is not int or not isinstance(learning_rate, (int, float)) or not isinstance(l2, (int, float)):
        raise ValueError("Invalid Logistic Regression baseline settings.")
    fit(
        inputs.features,
        inputs.label_indices,
        inputs.class_order,
        LogisticRegressionSettings(epochs=epochs, learning_rate=learning_rate, l2=l2, seed=baseline.seed),
    )
