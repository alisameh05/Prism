"""Fit a multiclass Decision Tree by exact greedy Shannon entropy splits."""

from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from math import ulp
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
from numpy.typing import ArrayLike, NDArray

from .class_weights import balanced_integer_weights, check_imbalance_treatment
from core.models.decision_tree import DecisionTreeParams, predict_proba, validate_decision_tree_arrays

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int64]


@dataclass(frozen=True, kw_only=True)
class DecisionTreeSettings:
    max_depth: int
    min_samples_split: int
    min_samples_leaf: int
    seed: int
    criterion: str = field(default="entropy", init=False)
    imbalance_treatment: str = "unweighted"

    def __post_init__(self) -> None:
        check_imbalance_treatment(self.imbalance_treatment, "Decision Tree")
        for name, value, minimum in (
            ("max_depth", self.max_depth, 0),
            ("min_samples_split", self.min_samples_split, 2),
            ("min_samples_leaf", self.min_samples_leaf, 1),
            ("seed", self.seed, 0),
        ):
            if type(value) is not int or value < minimum:
                raise ValueError(f"Decision Tree {name} must be an integer >= {minimum}.")


@dataclass(frozen=True)
class DecisionTreeFit:
    params: DecisionTreeParams
    class_order: tuple[str, ...]
    settings: DecisionTreeSettings
    depth: int
    information_gain: FloatArray

    @property
    def node_count(self) -> int:
        return len(self.params.feature_index)

    def predict_proba(self, features: ArrayLike) -> FloatArray:
        """Return leaf probabilities in class_order using the shared forward pass."""
        return predict_proba(np.asarray(features, dtype=np.float64), self.params)

    def export(self, path: Path) -> None:
        """Write the five numeric arrays of a bundle-v1 model component."""
        with NamedTemporaryFile(dir=path.parent, suffix=".npz", delete=False) as stream:
            temporary = Path(stream.name)
        try:
            np.savez(
                temporary,
                feature_index=self.params.feature_index,
                threshold=self.params.threshold,
                left_child=self.params.left_child,
                right_child=self.params.right_child,
                class_counts=self.params.class_counts,
            )
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _entropy(counts: IntArray) -> FloatArray:
    # Sum in the same order for distributions that differ only by class permutation.
    probabilities = np.sort(counts, axis=1) / counts.sum(axis=1, keepdims=True)
    logs = np.zeros_like(probabilities)
    np.log2(probabilities, out=logs, where=probabilities > 0)
    return -(probabilities * logs).sum(axis=1)


def _precise_gain(parent: IntArray, left: IntArray, right: IntArray) -> Decimal:
    def weighted_entropy(counts: IntArray) -> Decimal:
        # n H in natural log units is n log(n) minus the sum of count log(count).
        terms = [Decimal(int(count)) for count in counts if count > 0]
        total = sum(terms, Decimal(0))
        return total * total.ln() - sum((count * count.ln() for count in terms), Decimal(0))

    with localcontext() as context:
        context.prec = 64
        improvement = weighted_entropy(parent) - weighted_entropy(left) - weighted_entropy(right)
        gain = improvement / (Decimal(int(parent.sum())) * Decimal(2).ln())
        # Drop the guard digits used by the logarithms and subtraction before comparing gains.
        context.prec = 48
        return +gain


def _best_split(
    features: FloatArray, labels: IntArray, rows: IntArray, counts: IntArray, min_leaf: int,
    class_weights: IntArray,
) -> tuple[int, float, float] | None:
    """Counts are class weights summed over rows. Row counts only bound the leaf size."""
    size = len(rows)
    total = int(counts.sum())
    parent_entropy = _entropy(counts[None, :])[0]
    roundoff = 16 * ulp(max(1.0, float(parent_entropy)))
    best_gain = Decimal(0)
    best_split = None
    for feature in range(features.shape[1]):
        values = features[rows, feature]
        order = np.argsort(values, kind="stable")
        sorted_values = values[order]
        # Boundaries count the rows on the left. Identical values cannot be separated.
        boundaries = np.flatnonzero(sorted_values[:-1] < sorted_values[1:]) + 1
        boundaries = boundaries[(boundaries >= min_leaf) & (boundaries <= size - min_leaf)]
        if not boundaries.size:
            continue

        cumulative = np.zeros((size, len(counts)), dtype=np.int64)
        row_labels = labels[rows[order]]
        cumulative[np.arange(size), row_labels] = class_weights[row_labels]
        np.cumsum(cumulative, axis=0, out=cumulative)
        left_counts = cumulative[boundaries - 1]
        right_counts = counts - left_counts
        left_total = left_counts.sum(axis=1)
        gains = (
            left_total * (parent_entropy - _entropy(left_counts))
            + (total - left_total) * (parent_entropy - _entropy(right_counts))
        ) / total
        # Screen candidates in NumPy, then resolve competitive gains at high precision.
        # Subtracting similar entropies can hide a small positive gain or break an exact tie.
        finalists = np.flatnonzero(gains >= max(float(gains.max()), float(best_gain)) - roundoff)
        different_proportions = np.any(
            left_counts[finalists] * total != left_total[finalists, None] * counts, axis=1,
        )
        for winner in finalists[different_proportions]:
            gain = _precise_gain(counts, left_counts[winner], right_counts[winner])
            if gain <= best_gain:
                continue
            boundary = boundaries[winner]
            low, high = float(sorted_values[boundary - 1]), float(sorted_values[boundary])
            midpoint = low / 2 + high / 2
            # If rounding reaches the upper value, use the lower one to preserve <= routing.
            threshold = midpoint if low <= midpoint < high else low
            best_gain = gain
            best_split = (feature, threshold, float(gain))
    return best_split


def fit(
    features: FloatArray, label_indices: IntArray, class_order: tuple[str, ...], settings: DecisionTreeSettings,
) -> DecisionTreeFit:
    """Fit training rows only. Gain ties favor the lowest feature index and threshold.

    The seed is recorded for provenance. The exhaustive search has no random steps.
    The root has depth zero. Information gain is aligned with exported nodes and zero at leaves.
    """
    class_order = tuple(class_order)
    if len(class_order) < 2 or len(set(class_order)) != len(class_order):
        raise ValueError("The ordered label map must contain at least two distinct classes.")
    x = np.asarray(features, dtype=np.float64)
    y = np.asarray(label_indices)
    if x.ndim != 2 or not x.size or not np.all(np.isfinite(x)):
        raise ValueError("Features must be a nonempty 2D matrix of finite values.")
    if y.shape != (len(x),) or not np.issubdtype(y.dtype, np.integer):
        raise ValueError("Labels must supply one integer class index per row.")
    if np.any(y < 0) or np.any(y >= len(class_order)):
        raise ValueError("A class index is outside the ordered label map.")
    y = y.astype(np.int64, copy=False)
    class_weights = (
        balanced_integer_weights(y, len(class_order)) if settings.imbalance_treatment == "balanced"
        else np.ones(len(class_order), dtype=np.int64)
    )

    feature_index: list[int] = []
    thresholds: list[float] = []
    left_child: list[int] = []
    right_child: list[int] = []
    class_counts: list[IntArray] = []
    information_gain: list[float] = []
    depth = 0
    # Push right before left to number the nodes in root-first, left-first order.
    pending = [(np.arange(len(y), dtype=np.int64), 0, -1, left_child)]
    while pending:
        rows, node_depth, parent, parent_child_indices = pending.pop()
        node = len(feature_index)
        if parent >= 0:
            parent_child_indices[parent] = node
        counts = np.bincount(y[rows], minlength=len(class_order)).astype(np.int64, copy=False) * class_weights
        depth = max(depth, node_depth)
        feature_index.append(-1)
        thresholds.append(0.0)
        left_child.append(-1)
        right_child.append(-1)
        class_counts.append(counts)
        information_gain.append(0.0)

        if (
            node_depth >= settings.max_depth
            or len(rows) < max(settings.min_samples_split, 2 * settings.min_samples_leaf)
            or np.count_nonzero(counts) == 1
        ):
            continue
        split = _best_split(x, y, rows, counts, settings.min_samples_leaf, class_weights)
        if split is not None:
            feature, threshold, gain = split
            feature_index[node] = feature
            thresholds[node] = threshold
            information_gain[node] = gain
            goes_left = x[rows, feature] <= threshold
            pending.append((rows[~goes_left], node_depth + 1, node, right_child))
            pending.append((rows[goes_left], node_depth + 1, node, left_child))

    arrays = {
        "feature_index": np.array(feature_index, dtype=np.int64),
        "threshold": np.array(thresholds, dtype=np.float64),
        "left_child": np.array(left_child, dtype=np.int64),
        "right_child": np.array(right_child, dtype=np.int64),
        "class_counts": np.stack(class_counts),
    }
    params = validate_decision_tree_arrays(arrays, x.shape[1], len(class_order))
    gains = np.array(information_gain, dtype=np.float64)
    for array in (params.feature_index, params.threshold, params.left_child, params.right_child, params.class_counts, gains):
        array.setflags(write=False)
    return DecisionTreeFit(params, class_order, settings, depth, gains)
