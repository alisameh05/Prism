"""Independently rebuild held-out figures from checked ledger rows."""

from collections import Counter
from collections.abc import Iterator
from typing import Any, TypedDict

from .data_prep.wamm import PreparationError
from .validation_selection import HELD_OUT_SCORING_PROTOCOL

STAGE = "benchmark_verification"
LEDGER_FIELDS = {"model_id", "model_version", "split_id", "member_key", "reference_class", "predicted_class"}


class ClassRecord(TypedDict):
    class_id: str
    support: int
    metrics: dict[str, float | None]
    metric_reasons: dict[str, str]


def _ratio(numerator: int | float, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def rebuild_classification(
    counts: list[list[int]], class_ids: list[str],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Calculate v1 scores and the two derived fields the v1 reader renders separately."""
    supports = [sum(row) for row in counts]
    size = sum(supports)
    per_class: list[ClassRecord] = []
    for i, class_id in enumerate(class_ids):
        tp = counts[i][i]
        fp = sum(row[i] for j, row in enumerate(counts) if i != j)
        fn = supports[i] - tp
        scores = {
            "precision": _ratio(tp, tp + fp),
            "recall": _ratio(tp, tp + fn),
            "f1": _ratio(2 * tp, 2 * tp + fp + fn),
        }
        per_class.append({
            "class_id": class_id, "support": supports[i], "metrics": scores,
            "metric_reasons": {name: "UNDEFINED_METRIC" for name, score in scores.items() if score is None},
        })
    metrics: dict[str, float | None] = {
        name: sum(row["metrics"][name] or 0.0 for row in per_class) / len(class_ids)
        for name in ("precision", "recall", "f1")
    }
    normal = class_ids.index("normal")
    normal_count = supports[normal]
    attack_count = size - normal_count
    false_alarms = sum(count for i, count in enumerate(counts[normal]) if i != normal)
    missed_attacks = sum(row[normal] for i, row in enumerate(counts) if i != normal)
    metrics.update(
        accuracy=_ratio(sum(counts[i][i] for i in range(len(class_ids))), size),
        macro_f1=metrics["f1"],
        weighted_f1=_ratio(sum(row["support"] * (row["metrics"]["f1"] or 0.0) for row in per_class), size),
        attack_false_positive_rate=_ratio(false_alarms, normal_count),
        attack_false_negative_rate=_ratio(missed_attacks, attack_count),
    )
    reasons = {
        "accuracy": "UNDEFINED_METRIC", "weighted_f1": "UNDEFINED_METRIC",
        "attack_false_positive_rate": "NO_NORMAL_SAMPLES", "attack_false_negative_rate": "NO_ATTACK_SAMPLES",
    }
    detail: dict[str, Any] = {
        "attack_recall": _ratio(attack_count - missed_attacks, attack_count),
        "row_share_reasons": {class_ids[i]: "ZERO_REFERENCE_SUPPORT" for i, support in enumerate(supports) if not support},
    }
    if not attack_count:
        detail["attack_recall_reason"] = "NO_ATTACK_SAMPLES"
    return {
        "sample_count": size,
        "protocol": {**HELD_OUT_SCORING_PROTOCOL, "class_ids": class_ids},
        "metrics": metrics,
        "metric_reasons": {name: reasons[name] for name, score in metrics.items() if score is None},
        "per_class": per_class,
        "confusion_matrix": {
            "class_ids": class_ids, "counts": counts,
            "row_shares": [[_ratio(cell, support) for cell in row] for row, support in zip(counts, supports, strict=True)],
        },
    }, detail


def rebuild_held_out(
    ledger: Iterator[dict[str, Any]], references: dict[str, str], class_ids: list[str],
    versions: dict[str, str], split_id: str, dataset_revision: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Check each model's membership, ground truth and identity before aggregating."""
    cells: dict[str, Counter[tuple[str, str]]] = {family: Counter() for family in versions}
    seen: dict[str, set[str]] = {family: set() for family in versions}
    labels = set(class_ids)
    for row in ledger:
        if row.keys() != LEDGER_FIELDS or any(type(value) is not str for value in row.values()):
            raise PreparationError(STAGE, "ledger_mismatch", "The prediction ledger contains an invalid row.")
        family, member = row["model_id"], row["member_key"]
        actual, predicted = row["reference_class"], row["predicted_class"]
        if (
            family not in versions or row["model_version"] != versions[family] or row["split_id"] != split_id
            or references.get(member) != actual or member in seen[family] or predicted not in labels
        ):
            raise PreparationError(STAGE, "ledger_mismatch", "A prediction differs from the frozen cohort or model identity.")
        seen[family].add(member)
        cells[family][actual, predicted] += 1
    if any(len(members) != len(references) for members in seen.values()):
        raise PreparationError(STAGE, "ledger_mismatch", "The prediction ledger does not cover every member for every model.")
    records, details = {}, {}
    for family, version in versions.items():
        counts = [[cells[family][actual, predicted] for predicted in class_ids] for actual in class_ids]
        scores, details[family] = rebuild_classification(counts, class_ids)
        records[family] = {**scores, "dataset_revision": dataset_revision, "split_id": split_id, "model_version": version}
    return records, details
