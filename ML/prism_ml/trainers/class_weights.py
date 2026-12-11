"""Shared class-weighting rules for the three trainers.

``unweighted`` keeps every training row equal. ``balanced`` counts each class as if it had the
same total weight, using the class counts of the rows the fit receives.
"""

import numpy as np
from numpy.typing import NDArray

IMBALANCE_TREATMENTS = ("unweighted", "balanced")


def check_imbalance_treatment(treatment: str, model_name: str) -> None:
    if treatment not in IMBALANCE_TREATMENTS:
        raise ValueError(f"{model_name} imbalance treatment must be one of {', '.join(IMBALANCE_TREATMENTS)}.")


def balanced_loss_weights(labels: NDArray[np.int64], class_count: int) -> NDArray[np.float64]:
    """Per-class loss weights n / (K n_c) over the K classes present, so the mean row weight is 1.

    Classes absent from ``labels`` get weight 0. They carry no training rows to weigh.
    """
    counts = np.bincount(labels, minlength=class_count).astype(np.float64)
    present = counts > 0
    weights = np.zeros(class_count, dtype=np.float64)
    weights[present] = len(labels) / (present.sum() * counts[present])
    return weights


def balanced_integer_weights(labels: NDArray[np.int64], class_count: int) -> NDArray[np.int64]:
    """Per-class integer weights round(n_max / n_c), at least 1, so weighted tree counts stay integers."""
    counts = np.bincount(labels, minlength=class_count)
    weights = np.ones(class_count, dtype=np.int64)
    present = counts > 0
    weights[present] = np.maximum(1, np.rint(counts.max() / counts[present])).astype(np.int64)
    return weights
