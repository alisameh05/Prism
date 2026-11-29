"""Multiclass Logistic Regression parameter validation and forward pass."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import numpy as np

from core.contracts import ArtifactValidationError


@dataclass(frozen=True)
class LogisticRegressionParams:
    """Validated float64 weights [F, C] and bias [C] for Logistic Regression."""

    weights: np.ndarray
    bias: np.ndarray


def validate_logistic_regression_arrays(
    arrays: Mapping[str, np.ndarray],
    feature_count: int,
    class_count: int,
) -> LogisticRegressionParams:
    """Validate array names, shapes, float64 dtype, and finite values."""

    if set(arrays.keys()) != {"weights", "bias"}:
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "Logistic Regression archive must contain only 'weights' and 'bias' arrays.",
        )

    weights = arrays["weights"]
    bias = arrays["bias"]

    if weights.dtype != np.float64 or weights.shape != (feature_count, class_count):
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "Logistic Regression weights must be float64 with shape [F, C].",
        )
    if bias.dtype != np.float64 or bias.shape != (class_count,):
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "Logistic Regression bias must be float64 with shape [C].",
        )
    if not (np.all(np.isfinite(weights)) and np.all(np.isfinite(bias))):
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "Logistic Regression parameters must contain only finite values.",
        )

    return LogisticRegressionParams(
        weights=np.array(weights, dtype=np.float64, copy=True),
        bias=np.array(bias, dtype=np.float64, copy=True),
    )


def predict_proba(features: np.ndarray, params: LogisticRegressionParams) -> np.ndarray:
    """Compute numerically stable softmax probabilities for 1D (F,) or 2D (M, F) inputs."""

    x = np.asarray(features, dtype=np.float64)
    if x.ndim == 1:
        if x.shape != (params.weights.shape[0],):
            raise ValueError("Feature vector width does not match Logistic Regression weights.")
    elif x.ndim == 2:
        if x.shape[1] != params.weights.shape[0]:
            raise ValueError("Feature matrix width does not match Logistic Regression weights.")
    else:
        raise ValueError("Features must be a 1D vector or 2D matrix.")

    if not np.all(np.isfinite(x)):
        raise ValueError("Feature values must be finite.")

    logits = x @ params.weights + params.bias
    shifted = logits - np.max(logits, axis=-1, keepdims=True)
    exp_logits = np.exp(shifted)
    probs = exp_logits / np.sum(exp_logits, axis=-1, keepdims=True)
    if not np.all(np.isfinite(probs)):
        raise ValueError("Logistic Regression probabilities are not finite.")
    return probs


def predict_one(features: np.ndarray, params: LogisticRegressionParams) -> tuple[int, float]:
    """Predict (class_index, confidence) for a single standardized feature vector."""

    probs = predict_proba(features, params)
    class_index = int(np.argmax(probs))
    confidence = float(min(1.0, max(0.0, probs[class_index])))
    return class_index, confidence
