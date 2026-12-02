"""Validate the entire CSV before publishing an immutable bulk stage."""

from __future__ import annotations

from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
import re
from typing import Literal, TypedDict

from backend.config import MAX_REQUEST_TEXT_BYTES
from backend.storage import create_bulk_stage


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


class RowRejection(TypedDict):
    record_number: int
    reason: Literal["blank_request", "request_too_large"]


class StagedRow(TypedDict):
    record_number: int
    request_text: str
    reference_label: str | None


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
    label_coverage: LabelCoverage | None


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


def validate_and_stage(db_path: Path, content: bytearray, file_name: str) -> ValidationResult:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InvalidUpload("CSV must contain valid UTF-8 text.") from exc

    records = _csv_records(text)
    header = [field.strip().casefold() for field in next(records, [])]
    request_columns = [index for index, field in enumerate(header) if field in _REQUEST_HEADERS]
    reference_columns = [index for index, field in enumerate(header) if field in _REFERENCE_HEADERS]
    if len(request_columns) != 1 or len(reference_columns) > 1:
        raise InvalidUpload("CSV must have one request column and at most one reference-label column.")
    request_column = request_columns[0]
    reference_column = reference_columns[0] if reference_columns else None

    rows: list[StagedRow] = []
    rejections: list[RowRejection] = []
    for record_number, fields in enumerate(records, start=2):
        if record_number > MAX_DATA_RECORDS + 1:
            raise UploadTooLarge("CSV exceeds the 1,000-data-record limit.")
        if fields and len(fields) != len(header):
            raise InvalidUpload("CSV contains inconsistent field counts.")

        request_text = fields[request_column] if fields else ""
        if not request_text.strip():
            rejections.append({"record_number": record_number, "reason": "blank_request"})
        elif len(request_text.encode("utf-8")) > MAX_REQUEST_TEXT_BYTES:
            rejections.append({"record_number": record_number, "reason": "request_too_large"})
        else:
            rows.append({
                "record_number": record_number,
                "request_text": request_text,
                "reference_label": fields[reference_column] if reference_column is not None else None,
            })

    if not rows:
        raise InvalidUpload("CSV contains no usable request records.")

    coverage: LabelCoverage | None = None
    if all(not (row["reference_label"] or "").strip() for row in rows):
        coverage = {"eligible_count": 0, "unrecognized_count": 0, "absent_count": len(rows)}
    validation: ValidationSummary = {
        "file_name": file_name,
        "data_records": len(rows) + len(rejections),
        "usable_records": len(rows),
        "rejected_records": len(rejections),
        "rejections": rejections,
        "label_coverage": coverage,
    }
    staging_id = create_bulk_stage(
        db_path, input_identity=sha256(content).hexdigest(), staged_data={"rows": rows, "validation": validation},
    )
    return {"staging_id": staging_id, **validation}
