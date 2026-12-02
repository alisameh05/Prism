"""Versioned HTTP signatures and connected groups for M1."""

from array import array
from collections import Counter
import hashlib
from heapq import nlargest
import json
from pathlib import Path
import re
from typing import Iterator

from .wamm import PreparationError

GROUPING_RULE_VERSION = "wamm_http_v1"
CONFLICT_DISPOSITION = "preserve_original_labels_keep_group_intact"
_TOKEN = r"[!#$%&'*+.^_`|~0-9A-Za-z-]+"
_REQUEST_LINE = re.compile(rf"({_TOKEN})[ \t]+([^\x00-\x20\x7f]+)[ \t]+(HTTP/(?:1\.[01]|[23](?:\.0)?))")
_HEADER = re.compile(rf"({_TOKEN}):([^\x00-\x08\x0a-\x1f\x7f]*)")
_HEAD_END = re.compile(r"\r\n\r\n|\n\n")
_DIGITS = re.compile(r"[0-9]+")
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def _json_digest(value: object) -> bytes:
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).digest()


def exact_signature(request_text: str) -> bytes:
    """Hash the original UTF-8 text, including original line endings."""
    return hashlib.sha256(request_text.encode("utf-8")).digest()


def group_id_from_anchor(exact_digest: bytes) -> str:
    """Derive the stable group ID from the smallest exact digest in the group."""
    return _json_digest([GROUPING_RULE_VERSION, exact_digest.hex()]).hex()


def _query_field(field: str) -> tuple[str, ...]:
    name, separator, value = field.partition("=")
    if not separator:
        return (name,)
    if _DIGITS.fullmatch(value):
        return (name, "digits")
    if _UUID.fullmatch(value):
        return (name, "uuid")
    return (name, "literal", value)


def structural_signature(request_text: str) -> bytes | None:
    """Hash a reliably parsed head and the unchanged body."""
    separator = _HEAD_END.search(request_text)
    head = request_text[:separator.start()] if separator else request_text
    body = request_text[separator.end():] if separator else ""
    lines = head.replace("\r\n", "\n").removesuffix("\n").split("\n")
    request_line = _REQUEST_LINE.fullmatch(lines[0])
    if request_line is None:
        return None
    method, target, version = request_line.groups()
    method = method.upper()
    if not (target.startswith("/") or (method == "OPTIONS" and target == "*")):
        return None
    if "#" in target or any(character.isspace() for character in target):
        return None

    headers = []
    for line in lines[1:]:
        header = _HEADER.fullmatch(line)
        if header is None:
            return None
        name, value = header.groups()
        headers.append((name.lower(), value.strip(" \t")))

    path, has_query, query = target.partition("?")
    fields = [_query_field(field) for field in query.split("&")] if has_query else None
    return _json_digest([GROUPING_RULE_VERSION, method, path, fields, version, headers, body])


class DisjointSets:
    """Track component positions with path compression and union by size."""

    def __init__(self) -> None:
        self.parents = array("I")
        self.sizes = array("I")

    def add(self) -> int:
        position = len(self.parents)
        self.parents.append(position)
        self.sizes.append(1)
        return position

    def find(self, position: int) -> int:
        while self.parents[position] != position:
            self.parents[position] = self.parents[self.parents[position]]
            position = self.parents[position]
        return position

    def union(self, left: int, right: int) -> None:
        left, right = self.find(left), self.find(right)
        if left == right:
            return
        if self.sizes[left] < self.sizes[right]:
            left, right = right, left
        self.parents[right] = left
        self.sizes[left] += self.sizes[right]


class GroupLinks:
    """Keep independent first-seen maps for two kinds of signatures."""

    def __init__(self) -> None:
        self.components = DisjointSets()
        self.exact: dict[bytes, tuple[int, str]] = {}
        self.structural: dict[bytes, int] = {}
        self.conflicts: set[int] = set()
        self.exact_only_rows = 0

    def add(self, exact: bytes, structural: bytes | None, source_label: str) -> None:
        position = self.components.add()
        first, first_label = self.exact.setdefault(exact, (position, source_label))
        if first != position:
            self.components.union(position, first)
            if source_label != first_label:
                self.conflicts.add(first)
        if structural is None:
            self.exact_only_rows += 1
        else:
            self.components.union(position, self.structural.setdefault(structural, position))

    def group_ids(self) -> tuple[dict[int, str], int]:
        smallest: dict[int, bytes] = {}
        near_duplicates: set[int] = set()
        for digest, (position, _) in self.exact.items():
            root = self.components.find(position)
            existing = smallest.setdefault(root, digest)
            if existing != digest:
                near_duplicates.add(root)
                smallest[root] = min(existing, digest)
        return {
            root: group_id_from_anchor(digest)
            for root, digest in smallest.items()
        }, len(near_duplicates)


def _read_rows(path: Path, digest) -> Iterator[dict[str, str]]:
    with path.open("rb") as source:
        for line in source:
            digest.update(line)
            yield json.loads(line)


def group_rows(
    cleaned_path: Path, grouped_path: Path, class_ids: tuple[str, ...], retained_rows: int
) -> dict:
    """Link cleaned rows, write their unchanged occurrences with IDs, and return aggregates."""
    links = GroupLinks()
    cleaned_digest = hashlib.sha256()
    row_ids: set[bytes] = set()
    labels: dict[str, str] = {}
    for row in _read_rows(cleaned_path, cleaned_digest):
        text = row["request_text"]
        row_ids.add(bytes.fromhex(row["row_id"]))
        label = labels.setdefault(row["source_label"], row["source_label"])
        links.add(exact_signature(text), structural_signature(text), label)
    if len(row_ids) != retained_rows or len(links.components.parents) != retained_rows:
        raise PreparationError("group_rows", "row_reconciliation_failed", "Cleaned row IDs or totals differ.")
    del row_ids

    exact_repeats = retained_rows - len(links.exact)
    exact_conflicts = len(links.conflicts)
    group_ids, near_duplicates = links.group_ids()
    components = links.components
    exact_only_rows = links.exact_only_rows
    del links

    class_bits = {class_id: 1 << index for index, class_id in enumerate(class_ids)}
    group_classes: dict[int, int] = {}
    second_digest = hashlib.sha256()
    with grouped_path.open("w", encoding="utf-8", newline="\n") as destination:
        for position, row in enumerate(_read_rows(cleaned_path, second_digest)):
            root = components.find(position)
            group_classes[root] = group_classes.get(root, 0) | class_bits[row["class_id"]]
            row["group_id"] = group_ids[root]
            destination.write(json.dumps(row, ensure_ascii=False) + "\n")
    if second_digest.digest() != cleaned_digest.digest():
        raise PreparationError("group_rows", "row_reconciliation_failed", "Cleaned rows changed during grouping.")

    sizes = Counter(components.sizes[root] for root in group_ids)
    return {
        "rule_version": GROUPING_RULE_VERSION,
        "grouped_rows": retained_rows,
        "groups": len(group_ids),
        "exact_only_rows": exact_only_rows,
        "exact_repeats": exact_repeats,
        "near_duplicate_groups": near_duplicates,
        "group_size_distribution": {str(size): sizes[size] for size in sorted(sizes)},
        "largest_group_sizes": nlargest(10, sizes.elements()),
        "mixed_class_groups": sum(bits.bit_count() > 1 for bits in group_classes.values()),
        "conflicting_exact_keys": exact_conflicts,
        "conflict_disposition": CONFLICT_DISPOSITION,
        "groups_per_class": {
            class_id: sum(bool(bits & bit) for bits in group_classes.values())
            for class_id, bit in class_bits.items()
        },
    }
