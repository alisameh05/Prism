"""Classification metrics shared by runtime evaluation and offline training."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class ClassificationMetrics:
    accuracy: float | None
    macro_f1: float | None
    reference_support: tuple[tuple[str, int], ...]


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
        2 * matches[class_id] / support if (support := references[class_id] + predictions[class_id]) else 0.0
        for class_id in included
    )
    return ClassificationMetrics(
        accuracy=sum(matches.values()) / len(pairs),
        macro_f1=f1_total / len(included),
        reference_support=tuple((class_id, references[class_id]) for class_id in included),
    )
