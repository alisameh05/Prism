"""One-hidden-layer ReLU ANN parameter validation and forward pass."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import numpy as np

from core.contracts import ArtifactValidationError

_REQUIRED_ARRAYS = frozenset(
    {"hidden_weights", "hidden_bias", "output_weights", "output_bias"}
)


@dataclass(frozen=True)
class ANNParams:
    """Validated float64 parameters for a single-hidden-layer ReLU + softmax ANN."""

    hidden_weights: np.ndarray
    hidden_bias: np.ndarray
    output_weights: np.ndarray
    output_bias: np.ndarray


@dataclass(frozen=True)
class ANNForwardPass:
    hidden: np.ndarray
    shifted_logits: np.ndarray
    normalizer: np.ndarray
    scores: np.ndarray


def validate_ann_arrays(
    arrays: Mapping[str, np.ndarray],
    feature_count: int,
    class_count: int,
) -> ANNParams:
    """Validate array names, positive dimensions, float64 dtype, and finite values."""

    if feature_count <= 0 or class_count <= 0:
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "ANN feature and class dimensions must be positive.",
        )

    if set(arrays.keys()) != _REQUIRED_ARRAYS:
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "ANN archive must contain only 'hidden_weights', 'hidden_bias', 'output_weights', and 'output_bias' arrays.",
        )

    hidden_weights = arrays["hidden_weights"]
    hidden_bias = arrays["hidden_bias"]
    output_weights = arrays["output_weights"]
    output_bias = arrays["output_bias"]

    if (
        hidden_weights.dtype != np.float64
        or hidden_weights.ndim != 2
        or hidden_weights.shape[0] != feature_count
        or hidden_weights.shape[1] < 1
    ):
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "ANN hidden_weights must be float64 with shape [F, H] and positive hidden width H.",
        )

    hidden_width = hidden_weights.shape[1]

    if hidden_bias.dtype != np.float64 or hidden_bias.shape != (hidden_width,):
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "ANN hidden_bias must be float64 with shape [H].",
        )
    if output_weights.dtype != np.float64 or output_weights.shape != (hidden_width, class_count):
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "ANN output_weights must be float64 with shape [H, C].",
        )
    if output_bias.dtype != np.float64 or output_bias.shape != (class_count,):
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "ANN output_bias must be float64 with shape [C].",
        )

    if not (
        np.all(np.isfinite(hidden_weights))
        and np.all(np.isfinite(hidden_bias))
        and np.all(np.isfinite(output_weights))
        and np.all(np.isfinite(output_bias))
    ):
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "ANN parameters must contain only finite values.",
        )

    return ANNParams(
        hidden_weights=np.array(hidden_weights, dtype=np.float64, copy=True),
        hidden_bias=np.array(hidden_bias, dtype=np.float64, copy=True),
        output_weights=np.array(output_weights, dtype=np.float64, copy=True),
        output_bias=np.array(output_bias, dtype=np.float64, copy=True),
    )


def forward_pass(features: np.ndarray, params: ANNParams) -> ANNForwardPass:
    """Compute shared ReLU and softmax values from validated, nonempty features."""
    hidden = np.maximum(0.0, features @ params.hidden_weights + params.hidden_bias)
    logits = hidden @ params.output_weights + params.output_bias
    shifted = logits - np.max(logits, axis=-1, keepdims=True)
    exponentials = np.exp(shifted)
    normalizer = np.sum(exponentials, axis=-1, keepdims=True)
    return ANNForwardPass(hidden, shifted, normalizer, exponentials / normalizer)


def predict_proba(features: np.ndarray, params: ANNParams) -> np.ndarray:
    """Compute ReLU + numerically stable softmax probabilities for 1D (F,) or 2D (M, F) inputs."""

    x = np.asarray(features, dtype=np.float64)
    feature_count = params.hidden_weights.shape[0]
    if x.ndim == 1:
        if x.shape != (feature_count,):
            raise ValueError("Feature vector width does not match ANN hidden_weights.")
    elif x.ndim == 2:
        if x.shape[1] != feature_count:
            raise ValueError("Feature matrix width does not match ANN hidden_weights.")
    else:
        raise ValueError("Features must be a 1D vector or 2D matrix.")

    if not np.all(np.isfinite(x)):
        raise ValueError("Feature values must be finite.")

    if x.ndim == 2 and x.shape[0] == 0:
        return np.empty((0, params.output_bias.shape[0]), dtype=np.float64)

    probs = forward_pass(x, params).scores
    if not np.all(np.isfinite(probs)):
        raise ValueError("ANN probabilities are not finite.")
    return probs


def predict_one(features: np.ndarray, params: ANNParams) -> tuple[int, float]:
    """Predict (class_index, confidence) for a single standardized feature vector."""

    x = np.asarray(features, dtype=np.float64)
    if x.ndim != 1:
        raise ValueError("predict_one expects a 1D feature vector.")
    probs = predict_proba(x, params)
    class_index = int(np.argmax(probs))
    confidence = float(min(1.0, max(0.0, probs[class_index])))
    return class_index, confidence
