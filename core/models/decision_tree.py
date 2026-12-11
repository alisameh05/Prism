"""Decision Tree parameter validation and array-based forward pass."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import numpy as np

from core.contracts import ArtifactValidationError

_REQUIRED_ARRAYS = frozenset(
    {"feature_index", "threshold", "left_child", "right_child", "class_counts"}
)


@dataclass(frozen=True)
class DecisionTreeParams:
    """Validated bundle v1 Decision Tree node arrays and leaf class counts."""

    feature_index: np.ndarray
    threshold: np.ndarray
    left_child: np.ndarray
    right_child: np.ndarray
    class_counts: np.ndarray
    feature_count: int


def validate_decision_tree_arrays(
    arrays: Mapping[str, np.ndarray],
    feature_count: int,
    class_count: int,
) -> DecisionTreeParams:
    """Validate Decision Tree arrays, shapes, dtypes, graph links, and leaf counts."""

    if feature_count <= 0 or class_count <= 0:
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "Decision Tree dimensions must be positive.",
        )

    if set(arrays.keys()) != _REQUIRED_ARRAYS:
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "Decision Tree archive must contain exact required node and class_counts arrays.",
        )

    feature_index = arrays["feature_index"]
    threshold = arrays["threshold"]
    left_child = arrays["left_child"]
    right_child = arrays["right_child"]
    class_counts = arrays["class_counts"]

    if feature_index.ndim != 1 or feature_index.shape[0] < 1:
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "Decision Tree must contain at least one node.",
        )

    node_count = feature_index.shape[0]
    int_arrays = (
        ("feature_index", feature_index),
        ("left_child", left_child),
        ("right_child", right_child),
    )
    for name, arr in int_arrays:
        if arr.dtype != np.int64 or arr.shape != (node_count,):
            raise ArtifactValidationError(
                "MODEL_ARTIFACT_INVALID",
                f"Decision Tree {name} must be int64 with shape [N].",
            )

    if threshold.dtype != np.float64 or threshold.shape != (node_count,):
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "Decision Tree threshold must be float64 with shape [N].",
        )
    if not np.all(np.isfinite(threshold)):
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "Decision Tree threshold values must be finite.",
        )

    if class_counts.dtype != np.int64 or class_counts.shape != (node_count, class_count):
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "Decision Tree class_counts must be int64 with shape [N, C].",
        )
    if not np.all(class_counts >= 0):
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "Decision Tree class_counts must be non-negative.",
        )

    for node_idx in range(node_count):
        left = int(left_child[node_idx])
        right = int(right_child[node_idx])
        feat_idx = int(feature_index[node_idx])
        is_left_leaf = left == -1
        is_right_leaf = right == -1

        if is_left_leaf != is_right_leaf:
            raise ArtifactValidationError(
                "MODEL_ARTIFACT_INVALID",
                "Decision Tree leaves must use -1 for both left_child and right_child.",
            )

        if is_left_leaf:
            if feat_idx != -1 and not 0 <= feat_idx < feature_count:
                raise ArtifactValidationError(
                    "MODEL_ARTIFACT_INVALID",
                    "Decision Tree leaf feature_index must be -1 or within feature bounds.",
                )
            if sum(int(count) for count in class_counts[node_idx]) <= 0:
                raise ArtifactValidationError(
                    "MODEL_ARTIFACT_INVALID",
                    "Decision Tree leaf class_counts must have a positive total.",
                )
        else:
            if not (0 <= left < node_count and 0 <= right < node_count):
                raise ArtifactValidationError(
                    "MODEL_ARTIFACT_INVALID",
                    "Decision Tree internal child indices must reference valid nodes.",
                )
            if not 0 <= feat_idx < feature_count:
                raise ArtifactValidationError(
                    "MODEL_ARTIFACT_INVALID",
                    "Decision Tree internal feature_index must be within feature bounds.",
                )

    visited: set[int] = set()
    stack: list[int] = [0]
    while stack:
        current = stack.pop()
        if current in visited:
            raise ArtifactValidationError(
                "MODEL_ARTIFACT_INVALID",
                "Decision Tree must be an acyclic rooted tree.",
            )
        visited.add(current)
        left = int(left_child[current])
        if left != -1:
            right = int(right_child[current])
            stack.append(right)
            stack.append(left)

    if len(visited) != node_count:
        raise ArtifactValidationError(
            "MODEL_ARTIFACT_INVALID",
            "All Decision Tree nodes must be reachable from root node 0.",
        )

    return DecisionTreeParams(
        feature_index=np.array(feature_index, dtype=np.int64, copy=True),
        threshold=np.array(threshold, dtype=np.float64, copy=True),
        left_child=np.array(left_child, dtype=np.int64, copy=True),
        right_child=np.array(right_child, dtype=np.int64, copy=True),
        class_counts=np.array(class_counts, dtype=np.int64, copy=True),
        feature_count=feature_count,
    )


def _predict_row_proba(row: np.ndarray, params: DecisionTreeParams, smoothing: float = 0.0) -> np.ndarray:
    node = 0
    node_count = int(params.feature_index.shape[0])
    for _ in range(node_count):
        left = int(params.left_child[node])
        right = int(params.right_child[node])
        if left == -1 and right == -1:
            counts = params.class_counts[node].astype(np.float64)
            total = float(np.sum(counts))
            if total <= 0.0 or not np.isfinite(total):
                raise ValueError("Decision Tree leaf class_counts must sum to a positive finite value.")
            probs = (counts + smoothing) / (total + smoothing * counts.shape[0])
            if not np.all(np.isfinite(probs)):
                raise ValueError("Decision Tree probabilities are not finite.")
            return probs
        if left == -1 or right == -1:
            raise ValueError("Decision Tree leaf sentinels must be paired.")
        feat_idx = int(params.feature_index[node])
        if not 0 <= feat_idx < row.shape[0]:
            raise ValueError("Decision Tree feature_index is outside the feature vector.")
        node = left if float(row[feat_idx]) <= float(params.threshold[node]) else right
    raise ValueError("Decision Tree traversal exceeded node count without reaching a leaf.")


def predict_proba(features: np.ndarray, params: DecisionTreeParams, smoothing: float = 0.0) -> np.ndarray:
    """Compute leaf class probability distributions for 1D (F,) or 2D (M, F) inputs.

    ``smoothing`` is a fitted pseudo-count added to every class of the leaf (0 returns raw leaf frequencies).
    """

    x = np.asarray(features, dtype=np.float64)
    if x.ndim == 1:
        if x.shape != (params.feature_count,):
            raise ValueError("Feature vector width does not match Decision Tree feature count.")
    elif x.ndim == 2:
        if x.shape[1] != params.feature_count:
            raise ValueError("Feature matrix width does not match Decision Tree feature count.")
    else:
        raise ValueError("Features must be a 1D vector or 2D matrix.")

    if not np.all(np.isfinite(x)):
        raise ValueError("Feature values must be finite.")

    if x.ndim == 1:
        return _predict_row_proba(x, params, smoothing)
    if x.shape[0] == 0:
        return np.empty((0, params.class_counts.shape[1]), dtype=np.float64)
    return np.vstack([_predict_row_proba(row, params, smoothing) for row in x])


def predict_one(features: np.ndarray, params: DecisionTreeParams) -> tuple[int, float]:
    """Predict (class_index, confidence) for a single standardized feature vector."""

    x = np.asarray(features, dtype=np.float64)
    if x.ndim != 1:
        raise ValueError("predict_one expects a 1D feature vector.")
    probs = predict_proba(x, params)
    class_index = int(np.argmax(probs))
    confidence = float(min(1.0, max(0.0, probs[class_index])))
    return class_index, confidence
