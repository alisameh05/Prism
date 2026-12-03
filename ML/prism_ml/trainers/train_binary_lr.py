"""Single-logit Logistic Regression for the M3 learning milestone."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True)
class BinaryLogisticSettings:
    epochs: int = 100
    learning_rate: float = 0.1
    l2: float = 0.01
    seed: int = 116
    initial_weight_std: float = 0.01

    def __post_init__(self) -> None:
        if type(self.epochs) is not int or self.epochs < 1:
            raise ValueError("Binary Logistic Regression epochs must be a positive integer.")
        if type(self.seed) is not int or self.seed < 0:
            raise ValueError("Binary Logistic Regression seed must be a nonnegative integer.")
        for name, value in (("learning rate", self.learning_rate), ("initial weight scale", self.initial_weight_std)):
            if isinstance(value, bool) or not np.isfinite(value) or value <= 0:
                raise ValueError(f"Binary Logistic Regression {name} must be finite and positive.")
        if isinstance(self.l2, bool) or not np.isfinite(self.l2) or self.l2 < 0:
            raise ValueError("Binary Logistic Regression L2 must be finite and nonnegative.")


@dataclass(frozen=True)
class BinaryLogisticObjective:
    loss: float
    weight_gradient: NDArray[np.float64]
    bias_gradient: float


@dataclass(frozen=True)
class BinaryLogisticFit:
    weights: NDArray[np.float64]
    bias: float
    loss_history: tuple[float, ...]

    def predict_proba(self, features: NDArray[np.float64]) -> NDArray[np.float64]:
        """Return one malicious probability per example."""
        with np.errstate(over="raise", invalid="raise"):
            logits = features @ self.weights + self.bias
        if not np.isfinite(logits).all():
            raise FloatingPointError("Binary prediction produced nonfinite logits.")
        return sigmoid(logits)

    def predict(self, features: NDArray[np.float64]) -> NDArray[np.int64]:
        return (self.predict_proba(features) >= 0.5).astype(np.int64)


@dataclass(frozen=True)
class BinaryLogisticGradientCheck:
    perturbation: float
    maximum_absolute_error: float
    threshold: float
    components_checked: int

    @property
    def passed(self) -> bool:
        return self.maximum_absolute_error < self.threshold


def sigmoid(logits: NDArray[np.float64]) -> NDArray[np.float64]:
    """Compute the sigmoid without exponentiating a large positive value."""
    with np.errstate(under="ignore"):
        return np.exp(-np.logaddexp(0.0, -logits))


def binary_logistic_objective(
    features: NDArray[np.float64], targets: NDArray[np.int64], weights: NDArray[np.float64],
    bias: float, *, l2: float,
) -> BinaryLogisticObjective:
    """Evaluate mean binary cross-entropy plus L2/(2M) times squared weights."""
    if features.ndim != 2 or weights.shape != (features.shape[1],):
        raise ValueError("Expected one weight per feature column.")
    if targets.shape != (features.shape[0],) or not targets.size or not np.isin(targets, (0, 1)).all():
        raise ValueError("Expected one binary target per row and at least one row.")
    if isinstance(l2, bool) or not np.isfinite(l2) or l2 < 0:
        raise ValueError("Expected a finite nonnegative L2 coefficient.")
    count = targets.size

    with np.errstate(over="raise", invalid="raise", divide="raise", under="ignore"):
        logits = features @ weights + bias
        if not np.isfinite(logits).all():
            raise FloatingPointError("Binary objective received nonfinite logits.")
        # For y=0 use softplus(z). For y=1 use softplus(-z) to avoid cancellation.
        sign = np.where(targets == 0, 1.0, -1.0)
        signed_logits = sign * logits
        losses = np.logaddexp(0.0, signed_logits)
        largest_loss = float(losses.max())
        if largest_loss >= np.finfo(np.float64).max / count:
            loss = largest_loss * np.mean(losses / largest_loss)
        else:
            loss = np.mean(losses)

        # This is p - y, expressed without subtracting 1 from a rounded sigmoid.
        residual = sign * sigmoid(signed_logits)
        weight_gradient = features.T @ (residual / count)
        if l2:
            l2_per_row = l2 / count
            scaled_weights = np.sqrt(l2_per_row / 2) * weights
            loss += scaled_weights @ scaled_weights
            weight_gradient += l2_per_row * weights
        bias_gradient = np.mean(residual)

    if not np.isfinite(loss) or not np.isfinite(weight_gradient).all() or not np.isfinite(bias_gradient):
        raise FloatingPointError("Binary objective produced a nonfinite result.")
    return BinaryLogisticObjective(float(loss), weight_gradient, float(bias_gradient))


def gradient_descent_step(
    weights: NDArray[np.float64], bias: float, objective: BinaryLogisticObjective, *, learning_rate: float,
) -> tuple[NDArray[np.float64], float]:
    """Take one full-batch step with the objective's weight and bias gradients."""
    with np.errstate(over="raise", invalid="raise", under="ignore"):
        return (
            weights - learning_rate * objective.weight_gradient,
            bias - learning_rate * objective.bias_gradient,
        )


def fit_binary_logistic(
    features: NDArray[np.float64], targets: NDArray[np.int64],
    settings: BinaryLogisticSettings = BinaryLogisticSettings(),
) -> BinaryLogisticFit:
    """Fit both binary classes and retain the initial and per-update objective."""
    if features.ndim != 2 or not features.shape[1] or not np.array_equal(np.unique(targets), [0, 1]):
        raise ValueError("Binary fitting requires feature columns and both target classes.")
    rng = np.random.Generator(np.random.PCG64(settings.seed))
    weights = rng.normal(0.0, settings.initial_weight_std, size=int(features.shape[1]))
    bias = 0.0
    objective = binary_logistic_objective(features, targets, weights, bias, l2=settings.l2)
    loss_history = [objective.loss]
    for _ in range(settings.epochs):
        weights, bias = gradient_descent_step(weights, bias, objective, learning_rate=settings.learning_rate)
        objective = binary_logistic_objective(features, targets, weights, bias, l2=settings.l2)
        loss_history.append(objective.loss)
    weights.setflags(write=False)
    return BinaryLogisticFit(weights, bias, tuple(loss_history))


def check_binary_logistic_gradient() -> BinaryLogisticGradientCheck:
    """Central-difference every parameter on a fixed float64 fixture."""
    features = np.array([[1.5, -0.5, 0.0], [-2.0, 0.25, 1.0], [0.5, 2.0, -1.0]], dtype=np.float64)
    targets = np.array([0, 1, 1], dtype=np.int64)
    parameters = np.array([0.4, -0.3, 0.2, -0.1], dtype=np.float64)
    l2 = 0.7
    perturbation, threshold = 1e-6, 1e-5

    def objective_at(point: NDArray[np.float64]) -> BinaryLogisticObjective:
        return binary_logistic_objective(features, targets, point[:-1], float(point[-1]), l2=l2)

    analytical = objective_at(parameters)
    numerical_gradient = np.empty_like(parameters)
    for index in range(parameters.size):
        offset = np.zeros_like(parameters)
        offset[index] = perturbation
        numerical_gradient[index] = (
            objective_at(parameters + offset).loss - objective_at(parameters - offset).loss
        ) / (2 * perturbation)
    analytical_gradient = np.append(analytical.weight_gradient, analytical.bias_gradient)
    error = float(np.max(np.abs(numerical_gradient - analytical_gradient)))
    if not np.isfinite(error):
        raise FloatingPointError("Binary gradient check produced a nonfinite error.")
    return BinaryLogisticGradientCheck(perturbation, error, threshold, parameters.size)
