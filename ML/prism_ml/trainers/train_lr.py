"""Fit multiclass Logistic Regression with full-batch gradient descent."""

from collections.abc import Callable
from dataclasses import dataclass, field
import math
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
from numpy.typing import NDArray

from core.models.logistic_regression import (
    LogisticRegressionParams,
    predict_proba,
    validate_logistic_regression_arrays,
)

from .class_weights import balanced_loss_weights, check_imbalance_treatment

FloatArray = NDArray[np.float64]
TrainingData = tuple[FloatArray, NDArray[np.int64]]


@dataclass(frozen=True, kw_only=True)
class LogisticRegressionSettings:
    epochs: int
    learning_rate: float
    l2: float
    seed: int
    optimizer: str = field(default="gradient_descent", init=False)
    imbalance_treatment: str = "unweighted"

    def __post_init__(self) -> None:
        check_imbalance_treatment(self.imbalance_treatment, "Logistic Regression")
        if type(self.epochs) is not int or self.epochs < 1:
            raise ValueError("Logistic Regression epochs must be a positive integer.")
        if type(self.seed) is not int or self.seed < 0:
            raise ValueError("Logistic Regression seed must be a nonnegative integer.")
        if isinstance(self.learning_rate, bool) or not math.isfinite(self.learning_rate) or self.learning_rate <= 0:
            raise ValueError("Logistic Regression learning rate must be finite and positive.")
        _check_l2(self.l2)


@dataclass(frozen=True)
class LogisticRegressionFit:
    params: LogisticRegressionParams
    class_order: tuple[str, ...]
    settings: LogisticRegressionSettings
    training_loss: tuple[float, ...]
    validation_loss: tuple[float, ...]

    def predict_proba(self, features: FloatArray) -> FloatArray:
        """Return scores in class_order using the shared NumPy forward pass."""
        return predict_proba(features, self.params)

    def export(self, path: Path) -> None:
        """Write the two numeric arrays of a bundle-v1 model component."""
        with NamedTemporaryFile(dir=path.parent, suffix=".npz", delete=False) as stream:
            temporary = Path(stream.name)
        try:
            np.savez(temporary, weights=self.params.weights, bias=self.params.bias)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _check_l2(l2: float) -> None:
    if isinstance(l2, bool) or not math.isfinite(l2) or l2 < 0:
        raise ValueError("Logistic Regression L2 must be finite and nonnegative.")


def _checked_data(features: FloatArray, labels: NDArray[np.int64], class_count: int) -> TrainingData:
    x = np.asarray(features, dtype=np.float64)
    y = np.asarray(labels)
    if x.ndim != 2 or not x.size or not np.all(np.isfinite(x)):
        raise ValueError("Features must be a nonempty 2D matrix of finite values.")
    if y.shape != (len(x),) or not np.issubdtype(y.dtype, np.integer):
        raise ValueError("Labels must supply one integer class index per row.")
    if np.any(y < 0) or np.any(y >= class_count):
        raise ValueError("A class index is outside the ordered label map.")
    return x, y.astype(np.int64, copy=False)


def _objective(
    data: TrainingData, params: LogisticRegressionParams, l2_per_row: float, row_weights: FloatArray | None = None,
) -> tuple[float, FloatArray, FloatArray]:
    features, labels = data
    logits = features @ params.weights + params.bias
    shifted = logits - logits.max(axis=1, keepdims=True)
    exponentials = np.exp(shifted)
    totals = exponentials.sum(axis=1, keepdims=True)
    # Work in log space so a true class with an underflowed score still has finite loss.
    row_loss = np.log(totals[:, 0]) - shifted[np.arange(len(labels)), labels]
    cross_entropy = np.mean(row_loss if row_weights is None else row_weights * row_loss)
    penalty = l2_per_row / 2 * np.vdot(params.weights, params.weights) if l2_per_row else 0.0
    loss = float(cross_entropy + penalty)
    if not math.isfinite(loss):
        raise ValueError("Logistic Regression loss is not finite.")
    return loss, exponentials, totals


def _gradients(
    data: TrainingData, params: LogisticRegressionParams, l2_per_row: float,
    exponentials: FloatArray, totals: FloatArray, row_weights: FloatArray | None = None,
) -> tuple[FloatArray, FloatArray]:
    features, labels = data
    residual = exponentials / totals
    residual[np.arange(len(labels)), labels] -= 1
    if row_weights is not None:
        residual *= row_weights[:, None]
    residual /= len(labels)
    return features.T @ residual + l2_per_row * params.weights, residual.sum(axis=0)


def loss_and_gradients(
    features: FloatArray, label_indices: NDArray[np.int64], params: LogisticRegressionParams, *, l2: float,
) -> tuple[float, FloatArray, FloatArray]:
    """Return the regularized mean loss, weight gradient, and bias gradient for a training matrix."""
    _check_l2(l2)
    data = _checked_data(features, label_indices, params.bias.size)
    params = validate_logistic_regression_arrays(
        {"weights": params.weights, "bias": params.bias}, data[0].shape[1], params.bias.size,
    )
    l2_per_row = l2 / len(data[1])
    with np.errstate(over="raise", invalid="raise", under="ignore"):
        loss, exponentials, totals = _objective(data, params, l2_per_row)
        d_weights, d_bias = _gradients(data, params, l2_per_row, exponentials, totals)
    return loss, d_weights, d_bias


def fit(
    features: FloatArray,
    label_indices: NDArray[np.int64],
    class_order: tuple[str, ...],
    settings: LogisticRegressionSettings,
    *,
    validation: TrainingData | None = None,
    on_epoch: Callable[[int, float, float | None], None] | None = None,
) -> LogisticRegressionFit:
    """Fit with a seeded weight initialization and record post-update losses.

    Training and validation use their own mean cross-entropy and the same
    weight penalty scaled by the number of training rows.
    """
    class_order = tuple(class_order)
    if len(class_order) < 2 or len(set(class_order)) != len(class_order):
        raise ValueError("The ordered label map must contain at least two distinct classes.")
    training = _checked_data(features, label_indices, len(class_order))
    width = training[0].shape[1]
    if validation is not None:
        validation = _checked_data(*validation, len(class_order))
        if validation[0].shape[1] != width:
            raise ValueError("Validation and training feature widths must match.")

    class_weights = (
        balanced_loss_weights(training[1], len(class_order)) if settings.imbalance_treatment == "balanced" else None
    )
    training_weights = None if class_weights is None else class_weights[training[1]]
    validation_weights = None if class_weights is None or validation is None else class_weights[validation[1]]

    rng = np.random.default_rng(settings.seed)
    params = LogisticRegressionParams(rng.normal(0.0, 0.01, (width, len(class_order))), np.zeros(len(class_order)))
    l2_per_row = settings.l2 / len(training[1])
    training_loss: list[float] = []
    validation_loss: list[float] = []
    with np.errstate(over="raise", invalid="raise", under="ignore"):
        _, exponentials, totals = _objective(training, params, l2_per_row, training_weights)
        for epoch in range(1, settings.epochs + 1):
            d_weights, d_bias = _gradients(training, params, l2_per_row, exponentials, totals, training_weights)
            params = LogisticRegressionParams(
                params.weights - settings.learning_rate * d_weights,
                params.bias - settings.learning_rate * d_bias,
            )
            loss, exponentials, totals = _objective(training, params, l2_per_row, training_weights)
            training_loss.append(loss)
            if validation is not None:
                validation_loss.append(_objective(validation, params, l2_per_row, validation_weights)[0])
            if on_epoch is not None:
                on_epoch(epoch, loss, validation_loss[-1] if validation is not None else None)
    params.weights.setflags(write=False)
    params.bias.setflags(write=False)
    return LogisticRegressionFit(params, class_order, settings, tuple(training_loss), tuple(validation_loss))
