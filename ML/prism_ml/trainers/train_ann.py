"""Fit a multiclass ReLU network with NumPy and manual backpropagation."""

from collections.abc import Callable
from dataclasses import dataclass
import math
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
from numpy.typing import NDArray

from .class_weights import balanced_loss_weights, check_imbalance_treatment
from core.models.ann import ANNForwardPass, ANNParams, forward_pass, predict_proba, validate_ann_arrays

FloatArray = NDArray[np.float64]
TrainingData = tuple[FloatArray, NDArray[np.int64]]
ADAM_BETA1, ADAM_BETA2, ADAM_EPSILON = 0.9, 0.999, 1e-8


def optimizer_settings(optimizer: str) -> dict[str, float | bool]:
    """Describe the optimizer-specific settings used by the trainer."""
    if optimizer == "adam":
        return {"beta1": ADAM_BETA1, "beta2": ADAM_BETA2, "epsilon": ADAM_EPSILON, "bias_correction": True}
    return {}


@dataclass(frozen=True, kw_only=True)
class ANNSettings:
    hidden_width: int
    epochs: int
    learning_rate: float
    l2: float
    seed: int
    batch_size: int | None = None
    optimizer: str = "gradient_descent"
    imbalance_treatment: str = "unweighted"

    def __post_init__(self) -> None:
        check_imbalance_treatment(self.imbalance_treatment, "ANN")
        for name, value in (("hidden width", self.hidden_width), ("epochs", self.epochs)):
            if type(value) is not int or value < 1:
                raise ValueError(f"ANN {name} must be a positive integer.")
        if self.batch_size is not None and (type(self.batch_size) is not int or self.batch_size < 1):
            raise ValueError("ANN batch size must be a positive integer or None for a full batch.")
        if type(self.seed) is not int or self.seed < 0:
            raise ValueError("ANN seed must be a nonnegative integer.")
        if self.optimizer not in ("gradient_descent", "adam"):
            raise ValueError("ANN optimizer must be gradient_descent or adam.")
        if isinstance(self.learning_rate, bool) or not math.isfinite(self.learning_rate) or self.learning_rate <= 0:
            raise ValueError("ANN learning rate must be finite and positive.")
        _check_l2(self.l2)


@dataclass(frozen=True)
class ANNFit:
    params: ANNParams
    class_order: tuple[str, ...]
    settings: ANNSettings
    training_loss: tuple[float, ...]
    validation_loss: tuple[float, ...]

    def predict_proba(self, features: FloatArray) -> FloatArray:
        """Return scores in class_order using the shared NumPy forward pass."""
        return predict_proba(features, self.params)

    def export(self, path: Path) -> None:
        """Write the ANN parameter archive expected by bundle v1."""
        with NamedTemporaryFile(dir=path.parent, suffix=".npz", delete=False) as stream:
            temporary = Path(stream.name)
        try:
            np.savez(temporary, allow_pickle=False, **_parameter_arrays(self.params))
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _parameter_arrays(params: ANNParams) -> dict[str, FloatArray]:
    return {
        "hidden_weights": params.hidden_weights,
        "hidden_bias": params.hidden_bias,
        "output_weights": params.output_weights,
        "output_bias": params.output_bias,
    }


class _Adam:
    """Keep zero-initialized moments across all mini-batches in one fit."""

    def __init__(self, params: ANNParams) -> None:
        arrays = _parameter_arrays(params)
        self.first_moments = {name: np.zeros_like(array) for name, array in arrays.items()}
        self.second_moments = {name: np.zeros_like(array) for name, array in arrays.items()}
        self.step = 0

    def update(self, params: ANNParams, gradients: ANNParams, rate: float) -> ANNParams:
        beta1, beta2, epsilon = ADAM_BETA1, ADAM_BETA2, ADAM_EPSILON
        self.step += 1
        first_correction = 1 - beta1**self.step
        second_correction = 1 - beta2**self.step
        gradient_arrays = _parameter_arrays(gradients)
        updated: dict[str, FloatArray] = {}
        for name, parameter in _parameter_arrays(params).items():
            gradient = gradient_arrays[name]
            first = self.first_moments[name]
            second = self.second_moments[name]
            first *= beta1
            first += (1 - beta1) * gradient
            second *= beta2
            second += (1 - beta2) * np.square(gradient)
            corrected_first = first / first_correction
            corrected_second = second / second_correction
            updated[name] = parameter - rate * corrected_first / (np.sqrt(corrected_second) + epsilon)
        return ANNParams(**updated)


def _check_l2(l2: float) -> None:
    if isinstance(l2, bool) or not math.isfinite(l2) or l2 < 0:
        raise ValueError("ANN L2 must be finite and nonnegative.")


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
    data: TrainingData, params: ANNParams, l2_per_training_row: float, row_weights: FloatArray | None = None,
) -> tuple[float, ANNForwardPass]:
    features, labels = data
    forward = forward_pass(features, params)
    # Log-space cross-entropy stays finite when the target probability underflows.
    target_logits = forward.shifted_logits[np.arange(len(labels)), labels]
    row_loss = np.log(forward.normalizer[:, 0]) - target_logits
    cross_entropy = np.mean(row_loss if row_weights is None else row_weights * row_loss)
    penalty = 0.0
    if l2_per_training_row:
        squared_weights = np.vdot(params.hidden_weights, params.hidden_weights) + np.vdot(
            params.output_weights, params.output_weights,
        )
        penalty = float(l2_per_training_row / 2 * squared_weights)
    loss = float(cross_entropy + penalty)
    if not math.isfinite(loss):
        raise ValueError("ANN loss is not finite.")
    return loss, forward


def _gradients(
    data: TrainingData, params: ANNParams, l2_per_training_row: float, forward: ANNForwardPass,
    row_weights: FloatArray | None = None,
) -> ANNParams:
    features, labels = data
    # Each row has every output column even when the batch omits some classes.
    output_delta = forward.scores.copy()
    output_delta[np.arange(len(labels)), labels] -= 1
    if row_weights is not None:
        output_delta *= row_weights[:, None]
    output_delta /= len(labels)
    hidden_delta = (output_delta @ params.output_weights.T) * (forward.hidden > 0)
    return ANNParams(
        hidden_weights=features.T @ hidden_delta + l2_per_training_row * params.hidden_weights,
        hidden_bias=hidden_delta.sum(axis=0),
        output_weights=forward.hidden.T @ output_delta + l2_per_training_row * params.output_weights,
        output_bias=output_delta.sum(axis=0),
    )


def loss_and_gradients(
    features: FloatArray, label_indices: NDArray[np.int64], params: ANNParams, *, l2: float,
) -> tuple[float, ANNParams]:
    """Return mean cross-entropy plus weight-only L2 and all four derivatives.

    The weight penalty is scaled by the number of supplied training rows.
    Gradient arrays follow the shapes of their corresponding parameters.
    """
    _check_l2(l2)
    data = _checked_data(features, label_indices, params.output_bias.size)
    params = validate_ann_arrays(_parameter_arrays(params), data[0].shape[1], params.output_bias.size)
    l2_per_training_row = l2 / len(data[1])
    with np.errstate(over="raise", invalid="raise", under="ignore"):
        loss, forward = _objective(data, params, l2_per_training_row)
        return loss, _gradients(data, params, l2_per_training_row, forward)


def fit(
    features: FloatArray,
    label_indices: NDArray[np.int64],
    class_order: tuple[str, ...],
    settings: ANNSettings,
    *,
    validation: TrainingData | None = None,
    on_epoch: Callable[[int, float, float | None], None] | None = None,
    batch_order_seed: int | None = None,
) -> ANNFit:
    """Fit with seeded initialization and record losses after each epoch.

    Full-batch training uses the input order. Mini-batches are reshuffled each
    epoch. A batch-order seed gives shuffling its own child random stream so
    changes to the initializer's draw count cannot change the permutations.
    Batch and validation cross-entropy are means over their own rows.
    The weight penalty always uses the number of training rows.
    """
    class_order = tuple(class_order)
    if len(class_order) < 2 or len(set(class_order)) != len(class_order):
        raise ValueError("The ordered label map must contain at least two distinct classes.")
    training = _checked_data(features, label_indices, len(class_order))
    x, y = training
    row_count, feature_count = x.shape
    if validation is not None:
        validation = _checked_data(*validation, len(class_order))
        if validation[0].shape[1] != feature_count:
            raise ValueError("Validation and training feature widths must match.")

    rng = np.random.default_rng(settings.seed)
    shuffle_rng = rng if batch_order_seed is None else np.random.default_rng(
        np.random.SeedSequence(batch_order_seed, spawn_key=(0,))
    )
    hidden_width = settings.hidden_width
    class_count = len(class_order)
    params = ANNParams(
        hidden_weights=rng.normal(0.0, math.sqrt(2 / feature_count), (feature_count, hidden_width)),
        hidden_bias=np.zeros(hidden_width),
        output_weights=rng.normal(0.0, math.sqrt(1 / hidden_width), (hidden_width, class_count)),
        output_bias=np.zeros(class_count),
    )
    class_weights = (
        balanced_loss_weights(y, class_count) if settings.imbalance_treatment == "balanced" else None
    )
    row_weights = None if class_weights is None else class_weights[y]
    validation_weights = None if class_weights is None or validation is None else class_weights[validation[1]]
    adam = _Adam(params) if settings.optimizer == "adam" else None
    batch_size = min(settings.batch_size or row_count, row_count)
    rate = settings.learning_rate
    l2_per_training_row = settings.l2 / row_count
    training_loss: list[float] = []
    validation_loss: list[float] = []
    with np.errstate(over="raise", invalid="raise", under="ignore"):
        for epoch in range(1, settings.epochs + 1):
            order = shuffle_rng.permutation(row_count) if batch_size < row_count else None
            for start in range(0, row_count, batch_size):
                batch = training
                batch_weights = row_weights
                if order is not None:
                    indices = order[start:start + batch_size]
                    batch = x[indices], y[indices]
                    batch_weights = None if row_weights is None else row_weights[indices]
                _, forward = _objective(batch, params, l2_per_training_row, batch_weights)
                gradients = _gradients(batch, params, l2_per_training_row, forward, batch_weights)
                if adam is None:
                    params = ANNParams(
                        hidden_weights=params.hidden_weights - rate * gradients.hidden_weights,
                        hidden_bias=params.hidden_bias - rate * gradients.hidden_bias,
                        output_weights=params.output_weights - rate * gradients.output_weights,
                        output_bias=params.output_bias - rate * gradients.output_bias,
                    )
                else:
                    params = adam.update(params, gradients, rate)
            training_loss.append(_objective(training, params, l2_per_training_row, row_weights)[0])
            if validation is not None:
                validation_loss.append(_objective(validation, params, l2_per_training_row, validation_weights)[0])
            if on_epoch is not None:
                on_epoch(epoch, training_loss[-1], validation_loss[-1] if validation is not None else None)

    for array in _parameter_arrays(params).values():
        array.setflags(write=False)
    return ANNFit(params, class_order, settings, tuple(training_loss), tuple(validation_loss))
