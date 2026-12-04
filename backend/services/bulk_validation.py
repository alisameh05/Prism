"""Validate the entire CSV before publishing an immutable bulk stage."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Literal, TypedDict

from backend.config import MAX_REQUEST_TEXT_BYTES
from backend.storage import create_bulk_stage
from core.contracts import LabelMap


MAX_CSV_BYTES = 5 * 1024 * 1024
MAX_DATA_RECORDS = 1_000
_REQUEST_HEADERS = {"full_http_request", "request", "raw_request", "http_request"}
_REFERENCE_HEADERS = {"label", "reference_label", "class"}
_UNQUOTED_DELIMITER = re.compile(r'[,"\r\n]')
_QUOTE_RUN = re.compile(r'"+')


class InvalidUpload(ValueError):
    """Malformed upload with a fixed, safe message."""


class UploadTooLarge(ValueError):
    """The upload exceeded a configured limit."""


class ReferenceMapUnavailable(RuntimeError):
    """A usable row supplies a label without an applicable class map."""


class RowRejection(TypedDict):
    record_number: int
    reason: Literal["blank_request", "request_too_large"]


class UsableRow(TypedDict):
    record_number: int
    request_text: str
    reference_label: str | None


class StagedRow(UsableRow):
    mapped_reference_class_id: str | None
    eval_eligible: bool
    evaluation_exclusion_reason: Literal["absent_reference_label", "unrecognized_reference_label"] | None


class LabelCoverage(TypedDict):
    eligible_count: int
    unrecognized_count: int
    absent_count: int


class ValidationSummary(TypedDict):
    file_name: str
    data_records: int
    usable_records: int
    rejected_records: int
    rejections: list[RowRejection]
    label_coverage: LabelCoverage


class ValidationResult(ValidationSummary):
    staging_id: str


def _csv_field(text: str, start: int) -> tuple[str, int]:
    if not text.startswith('"', start):
        delimiter = _UNQUOTED_DELIMITER.search(text, start)
        end = delimiter.start() if delimiter else len(text)
        return text[start:end], end

    # After the opening quote, pairs are escaped quotes. An odd run closes the field.
    for quotes in _QUOTE_RUN.finditer(text, start + 1):
        if (quotes.end() - quotes.start()) % 2 == 1:
            end = quotes.end()
            return text[start + 1:end - 1].replace('""', '"'), end
    raise InvalidUpload("CSV contains invalid quoting.")


def _csv_records(text: str) -> Iterator[list[str]]:
    offset = 0
    while offset < len(text):
        fields: list[str] = []
        if text[offset] not in "\r\n":
            while True:
                field, offset = _csv_field(text, offset)
                fields.append(field)
                if not text.startswith(",", offset):
                    break
                offset += 1

        if text.startswith("\r\n", offset):
            offset += 2
        elif text.startswith("\n", offset):
            offset += 1
        elif offset != len(text):
            raise InvalidUpload("CSV contains invalid quoting or record endings.")
        yield fields


def label_map_identity(label_map: LabelMap) -> str:
    """Fingerprint the validated map for comparison with the admitted model's map."""
    canonical_json = json.dumps(label_map.to_dict(), sort_keys=True, separators=(",", ":"))
    return sha256(canonical_json.encode("utf-8")).hexdigest()


def _unique_reference_aliases(label_map: LabelMap) -> dict[str, str]:
    matches: defaultdict[str, set[str]] = defaultdict(set)
    for label in label_map.classes:
        for alias in (label.class_id, label.display_label, *label.source_labels):
            matches[alias.casefold()].add(label.class_id)
    if len(label_map.classes) == 2:
        matches["legitimate"].add("normal")
        matches["normal"].add("normal")
    return {alias: next(iter(class_ids)) for alias, class_ids in matches.items() if len(class_ids) == 1}


def _map_references(
    rows: list[UsableRow], label_map: LabelMap | None,
) -> tuple[list[StagedRow], LabelCoverage]:
    aliases = _unique_reference_aliases(label_map) if label_map is not None else {}
    coverage: LabelCoverage = {"eligible_count": 0, "unrecognized_count": 0, "absent_count": 0}
    staged: list[StagedRow] = []
    for row in rows:
        reference = (row["reference_label"] or "").strip().casefold()
        class_id = aliases.get(reference)
        reason: Literal["absent_reference_label", "unrecognized_reference_label"] | None
        if not reference:
            coverage["absent_count"] += 1
            reason = "absent_reference_label"
        elif label_map is None:
            raise ReferenceMapUnavailable
        elif class_id is None:
            coverage["unrecognized_count"] += 1
            reason = "unrecognized_reference_label"
        else:
            coverage["eligible_count"] += 1
            reason = None
        staged.append({
            **row,
            "mapped_reference_class_id": class_id,
            "eval_eligible": class_id is not None,
            "evaluation_exclusion_reason": reason,
        })
    return staged, coverage


def parse_bulk_csv(
    content: bytes | bytearray, file_name: str, label_map: LabelMap | None,
    *, expected_header: tuple[str, ...] | None = None,
) -> tuple[list[StagedRow], dict[str, str], ValidationSummary]:
    """Read and map bulk records without creating a staging record."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InvalidUpload("CSV must contain valid UTF-8 text.") from exc

    records = _csv_records(text)
    header_fields = next(records, [])
    if expected_header is not None and tuple(header_fields) != expected_header:
        raise InvalidUpload("CSV does not have the expected column names.")
    header = [field.strip().casefold() for field in header_fields]
    request_columns = [index for index, field in enumerate(header) if field in _REQUEST_HEADERS]
    reference_columns = [index for index, field in enumerate(header) if field in _REFERENCE_HEADERS]
    if len(request_columns) != 1 or len(reference_columns) > 1:
        raise InvalidUpload("CSV must have one request column and at most one reference-label column.")
    request_column = request_columns[0]
    reference_column = reference_columns[0] if reference_columns else None

    rows: list[UsableRow] = []
    rejections: list[RowRejection] = []
    rejected_reference_labels: dict[str, str] = {}
    for record_number, fields in enumerate(records, start=2):
        if record_number > MAX_DATA_RECORDS + 1:
            raise UploadTooLarge("CSV exceeds the 1,000-data-record limit.")
        if fields and len(fields) != len(header):
            raise InvalidUpload("CSV contains inconsistent field counts.")

        request_text = fields[request_column] if fields else ""
        reference_label = fields[reference_column] if fields and reference_column is not None else None
        if not request_text.strip():
            rejections.append({"record_number": record_number, "reason": "blank_request"})
        elif len(request_text.encode("utf-8")) > MAX_REQUEST_TEXT_BYTES:
            rejections.append({"record_number": record_number, "reason": "request_too_large"})
        else:
            rows.append({
                "record_number": record_number,
                "request_text": request_text,
                "reference_label": reference_label,
            })
            continue
        if reference_label is not None:
            rejected_reference_labels[str(record_number)] = reference_label

    if not rows:
        raise InvalidUpload("CSV contains no usable request records.")

    staged_rows, coverage = _map_references(rows, label_map)
    validation: ValidationSummary = {
        "file_name": file_name,
        "data_records": len(rows) + len(rejections),
        "usable_records": len(rows),
        "rejected_records": len(rejections),
        "rejections": rejections,
        "label_coverage": coverage,
    }
    return staged_rows, rejected_reference_labels, validation


def validate_and_stage(
    db_path: Path, content: bytearray, file_name: str, label_map: LabelMap | None,
) -> ValidationResult:
    staged_rows, rejected_reference_labels, validation = parse_bulk_csv(content, file_name, label_map)
    staging_id = create_bulk_stage(
        db_path,
        input_identity=sha256(content).hexdigest(),
        staged_data={
            "rows": staged_rows,
            "rejected_reference_labels": rejected_reference_labels,
            "validation": validation,
            "label_map_identity": (
                label_map_identity(label_map)
                if label_map is not None and validation["label_coverage"]["absent_count"] < len(staged_rows) else None
            ),
        },
    )
    return {"staging_id": staging_id, **validation}
