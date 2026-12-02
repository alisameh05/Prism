"""Versioned whole-group allocation for the frozen WAMM split."""

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import hashlib

from .data_prep.wamm import PreparationError

PARTITIONS = ("train", "validation", "test")
TARGET_PERCENT = (70, 15, 15)
RULE_VERSION = "wamm_group_stratified_v1"
DEFAULT_SEED = 114
_COVERAGE_SEARCH_LIMIT = 50_000


@dataclass(frozen=True)
class Group:
    group_id: str
    rows: int
    class_rows: dict[int, int]


def _coverage_groups(
    ordered: list[Group], class_count: int, diagnostics: str
) -> dict[str, str]:
    # For coverage alone, groups with the same class mask are interchangeable.
    # At most one of each mask per partition is needed. Keep the smallest
    # representatives so the balance pass has more room to move larger groups.
    by_mask: dict[int, list[str]] = defaultdict(list)
    for group in reversed(ordered):
        mask = sum(1 << index for index in group.class_rows)
        if len(by_mask[mask]) < len(PARTITIONS):
            by_mask[mask].append(group.group_id)
    masks = tuple(sorted(by_mask))
    buckets = tuple(by_mask[mask] for mask in masks)
    class_bits = tuple(1 << index for index in range(class_count))
    profiles = tuple(tuple(i for i, mask in enumerate(masks) if mask & bit) for bit in class_bits)
    visited = 0

    @lru_cache(maxsize=_COVERAGE_SEARCH_LIMIT)
    def search(missing: tuple[int, ...], available: tuple[int, ...]) -> tuple[tuple[str, str], ...] | None:
        nonlocal visited
        if not any(missing):
            return ()
        visited += 1
        if visited > _COVERAGE_SEARCH_LIMIT:
            raise PreparationError("split", "coverage_search_limit", f"Could not prove class coverage. {diagnostics}")

        pending = []
        for bit, candidates in zip(class_bits, profiles):
            needs = [part for part, mask in enumerate(missing) if mask & bit]
            if not needs:
                continue
            choices = [i for i in candidates if available[i]]
            if sum(available[i] for i in choices) < len(needs):
                return None
            pending.append((len(choices), -len(needs), needs[0], choices))

        _, _, part, choices = min(pending)
        for index in sorted(choices, key=lambda i: -(masks[i] & missing[part]).bit_count()):
            next_missing = list(missing)
            next_missing[part] &= ~masks[index]
            next_available = list(available)
            next_available[index] -= 1
            rest = search(tuple(next_missing), tuple(next_available))
            if rest is not None:
                group_id = buckets[index][len(buckets[index]) - available[index]]
                return ((group_id, PARTITIONS[part]), *rest)
        return None

    full_mask = (1 << class_count) - 1
    result = search((full_mask,) * len(PARTITIONS), tuple(map(len, buckets)))
    if result is None:
        raise PreparationError("split", "class_coverage_impossible", f"No whole-group assignment covers every class. {diagnostics}")
    return dict(result)


def _balance(
    ordered: list[Group], class_totals: tuple[int, ...], reserved: dict[str, str], *, row_first: bool = False
) -> tuple[dict[str, str], bool, int]:
    totals = (*class_totals, sum(class_totals))
    # Use integer weights and costs so comparison and tie-breaking reproduce
    # across platforms. Normalize by each population to account for rare classes.
    weights = tuple(max(1, 10**18 // (total * total)) for total in totals)
    deficits = [[percent * total for total in totals] for percent in TARGET_PERCENT]
    assigned = dict(reserved)

    for group in ordered:
        if group.group_id in reserved:
            deficit = deficits[PARTITIONS.index(reserved[group.group_id])]
            deficit[-1] -= group.rows * 100
            for index, count in group.class_rows.items():
                deficit[index] -= count * 100

    for group in ordered:
        if group.group_id in reserved:
            continue
        changes = (*group.class_rows.items(), (len(class_totals), group.rows))
        # The squared-error change differs by partition only in the deficit term.
        scores = [sum(weights[i] * count * deficit[i] for i, count in changes) for deficit in deficits]
        part = max(range(len(PARTITIONS)), key=lambda i: (deficits[i][-1] if row_first else 0, scores[i]))
        assigned[group.group_id] = PARTITIONS[part]
        for index, count in changes:
            deficits[part][index] -= count * 100

    covered = all(
        deficit[i] < percent * total
        for deficit, percent in zip(deficits, TARGET_PERCENT)
        for i, total in enumerate(class_totals)
    )
    row_error = sum(deficit[-1] ** 2 for deficit in deficits)
    return assigned, covered, row_error


def allocate(
    groups: list[Group], class_totals: tuple[int, ...], seed: int, diagnostics: str
) -> dict[str, str]:
    """Balance the verified groups, reserving a proven coverage assignment if needed."""
    seed_bytes = seed.to_bytes(8, "big")
    ordered = sorted(
        groups,
        key=lambda group: (-group.rows, hashlib.sha256(seed_bytes + bytes.fromhex(group.group_id)).digest(), group.group_id),
    )
    assigned, covered, row_error = _balance(ordered, class_totals, {})
    remainders = [(percent * sum(class_totals)) % 100 for percent in TARGET_PERCENT]
    rounding_error = sum(min(remainder, 100 - remainder) ** 2 for remainder in remainders)
    if covered and row_error == rounding_error:
        return assigned

    # A rare class may dominate the joint score. Also consider a row-first pass
    # and prefer the closer row balance among class-complete candidates.
    row_assignment, row_covered, alternate_error = _balance(ordered, class_totals, {}, row_first=True)
    if row_covered and (not covered or alternate_error < row_error):
        return row_assignment
    if covered:
        return assigned

    reserved = _coverage_groups(ordered, len(class_totals), diagnostics)
    assigned, _, row_error = _balance(ordered, class_totals, reserved)
    row_assignment, _, alternate_error = _balance(ordered, class_totals, reserved, row_first=True)
    return row_assignment if alternate_error < row_error else assigned
