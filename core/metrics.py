"""Classification metrics shared by runtime evaluation and offline training."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class ClassificationMetrics:
    accuracy: float | None
    macro_f1: float | None
    reference_support: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class ClassScores:
    precision: float | None
    recall: float | None
    f1: float | None
    support: int


@dataclass(frozen=True)
class ClassificationBreakdown:
    accuracy: float | None
    macro_precision: float | None
    macro_recall: float | None
    macro_f1: float | None
    weighted_f1: float | None
    per_class: tuple[ClassScores, ...]
    confusion_counts: tuple[tuple[int, ...], ...]
    row_shares: tuple[tuple[float | None, ...], ...]


def _ratio(numerator: int | float, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def classification_breakdown(
    pairs: Sequence[tuple[str, str]], class_ids: Sequence[str],
) -> ClassificationBreakdown:
    """Score actual-by-predicted counts, contributing zero for undefined macro terms."""
    indices = {class_id: index for index, class_id in enumerate(class_ids)}
    if not indices or len(indices) != len(class_ids):
        raise ValueError("Expected a non-empty class order without duplicates.")
    counts = [[0] * len(indices) for _ in indices]
    try:
        for actual, predicted in pairs:
            counts[indices[actual]][indices[predicted]] += 1
    except KeyError:
        raise ValueError("The ordered class IDs must include every represented class.") from None

    predicted_counts = tuple(map(sum, zip(*counts, strict=True)))
    per_class = tuple(
        ClassScores(_ratio(row[i], predicted), _ratio(row[i], support), _ratio(2 * row[i], predicted + support), support)
        for i, (row, predicted, support) in enumerate(zip(counts, predicted_counts, map(sum, counts), strict=True))
    )
    return ClassificationBreakdown(
        accuracy=_ratio(sum(row[i] for i, row in enumerate(counts)), len(pairs)),
        macro_precision=sum(score.precision or 0.0 for score in per_class) / len(indices),
        macro_recall=sum(score.recall or 0.0 for score in per_class) / len(indices),
        macro_f1=sum(score.f1 or 0.0 for score in per_class) / len(indices),
        weighted_f1=_ratio(sum(score.support * (score.f1 or 0.0) for score in per_class), len(pairs)),
        per_class=per_class,
        confusion_counts=tuple(tuple(row) for row in counts),
        row_shares=tuple(
            tuple(_ratio(count, score.support) for count in row)
            for row, score in zip(counts, per_class, strict=True)
        ),
    )


def classification_metrics(
    pairs: Sequence[tuple[str, str]], class_ids: Sequence[str], *, include_unrepresented: bool = False,
) -> ClassificationMetrics:
    """Score in label-map order, optionally counting unrepresented classes as zero F1."""
    if not pairs:
        return ClassificationMetrics(None, None, ())

    references = Counter(actual for actual, _ in pairs)
    predictions = Counter(predicted for _, predicted in pairs)
    matches = Counter(actual for actual, predicted in pairs if actual == predicted)
    represented = references.keys() | predictions.keys()
    included = [class_id for class_id in class_ids if include_unrepresented or class_id in represented]
    if not represented.issubset(included) or len(included) != len(set(included)):
        raise ValueError("The ordered class IDs must include each represented class exactly once.")

    # Reference support plus prediction count equals 2 TP + FP + FN.
    f1_total = sum(
        _ratio(2 * matches[class_id], references[class_id] + predictions[class_id]) or 0.0
        for class_id in included
    )
    return ClassificationMetrics(
        accuracy=sum(matches.values()) / len(pairs),
        macro_f1=f1_total / len(included),
        reference_support=tuple((class_id, references[class_id]) for class_id in included),
    )
