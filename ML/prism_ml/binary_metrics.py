"""Validation metrics for the normal (0) and malicious (1) target order."""

from typing import Any

import numpy as np
from numpy.typing import NDArray

BINARY_CLASS_ORDER = ("normal", "malicious")


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def binary_validation_metrics(targets: NDArray[np.int64], predictions: NDArray[np.int64]) -> dict[str, Any]:
    """Count each reference/prediction pair once and leave undefined ratios null."""
    if targets.ndim != 1 or predictions.shape != targets.shape:
        raise ValueError("Expected one binary prediction per validation target.")
    for labels in (targets, predictions):
        if not np.issubdtype(labels.dtype, np.integer) or np.any((labels < 0) | (labels > 1)):
            raise ValueError("Binary labels must be integer indices 0 or 1.")

    pairs = 2 * targets.astype(np.int64, copy=False) + predictions.astype(np.int64, copy=False)
    tn, fp, fn, tp = map(int, np.bincount(pairs, minlength=4))
    ratios = {
        "accuracy": _ratio(tn + tp, tn + fp + fn + tp),
        "malicious_precision": _ratio(tp, tp + fp),
        "malicious_recall": _ratio(tp, tp + fn),
        "malicious_f1": _ratio(2 * tp, 2 * tp + fp + fn),
    }
    reasons = {
        "accuracy": "No validation rows.",
        "malicious_precision": "No predicted malicious rows.",
        "malicious_recall": "No reference malicious rows.",
        "malicious_f1": "No reference or predicted malicious rows.",
    }
    return {
        "support": {"normal": tn + fp, "malicious": fn + tp},
        "confusion_matrix": {
            "rows": "actual",
            "columns": "predicted",
            "class_order": list(BINARY_CLASS_ORDER),
            "counts": [[tn, fp], [fn, tp]],
        },
        "confusion_counts": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
        "positive_class": "malicious",
        **ratios,
        "undefined_ratio": "null when the denominator is zero",
        "undefined_metrics": {name: reasons[name] for name, value in ratios.items() if value is None},
    }
