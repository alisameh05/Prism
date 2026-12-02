"""WAMM compressed SQLite archive verification, extraction, and schema adapter."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import lzma
import os
from pathlib import Path
import sqlite3
from typing import Iterator, Literal, Mapping

from core.contracts import LabelMap, SUPPORTED_LABEL_SCHEMA_VERSION

PINNED_WAMM_REVISION = "2783eab560c4355f5976a57fc2e97a2e6c5c79a1"
PINNED_GIT_BLOB = "c139f63166eaa8337301285f9adf3cbb398660e7"
PUBLISHER_DOC_URL = (
    "https://github.com/CyShield-Security-R-D/WAMM-Dataset-Repository/blob/"
    f"{PINNED_WAMM_REVISION}/README.md#3-ds-augmented-v2--recommended"
)

_CHUNK_SIZE = 1024 * 1024


class PreparationError(RuntimeError):
    """Sanitized failure with a stable stage name and reason code."""

    def __init__(self, stage: str, reason: str, message: str) -> None:
        super().__init__(message)
        self.stage = stage
        self.reason = reason
        self.safe_message = message


@dataclass(frozen=True)
class SourceSpec:
    """Pinned source specification for archive verification, schema, and labels."""

    revision: str
    expected_git_blob: str
    label_mapping: Mapping[str, tuple[str, str]]
    schema_policy: Literal["auto", "pinned_combined_data", "logical_columns"] = "auto"
    publisher_url: str | None = None
    publisher_reported_counts: Mapping[str, int] | None = None


WAMM_LABEL_MAPPING: dict[str, tuple[str, str]] = {
    "000 - Normal": ("normal", "Normal"),
    "94 - Code Injection": ("code_injection", "Code Injection"),
    "248 - Command Injection": ("command_injection", "Command Injection"),
    "79 - Cross-Site Scripting": ("cross_site_scripting", "Cross-Site Scripting"),
    "88 - OS Command Injection": ("os_command_injection", "OS Command Injection"),
    "126 - Path Traversal": ("path_traversal", "Path Traversal"),
    "918 - SSRF": ("server_side_request_forgery", "Server-Side Request Forgery"),
    "1336 - SSTI": ("server_side_template_injection", "Server-Side Template Injection"),
    "66 - SQL Injection": ("sql_injection", "SQL Injection"),
}

WAMM_SOURCE = SourceSpec(
    revision=PINNED_WAMM_REVISION,
    expected_git_blob=PINNED_GIT_BLOB,
    label_mapping=WAMM_LABEL_MAPPING,
    schema_policy="pinned_combined_data",
    publisher_url=PUBLISHER_DOC_URL,
    publisher_reported_counts={
        "000 - Normal": 493_515,
        "94 - Code Injection": 1_200,
        "248 - Command Injection": 2_645,
        "79 - Cross-Site Scripting": 2_895,
        "88 - OS Command Injection": 17_720,
        "126 - Path Traversal": 36_115,
        "918 - SSRF": 2_595,
        "1336 - SSTI": 1_895,
        "66 - SQL Injection": 146_085,
    },
)


@dataclass(frozen=True)
class ArchiveHashes:
    """Integrity digests for a compressed WAMM archive."""

    size_bytes: int
    git_blob_sha1: str
    sha256: str


@dataclass(frozen=True)
class WammSourceLayout:
    """Resolved SQLite table, physical columns, and logical field mapping."""

    table_name: str
    request_column: str
    label_column: str
    mapping_kind: Literal["pinned_combined_data", "logical_columns"]

    def logical_mapping(self) -> dict[str, str]:
        return {
            self.request_column: "Full_HTTP_Request",
            self.label_column: "Label",
        }


def compute_archive_hashes(archive_path: Path) -> ArchiveHashes:
    """Compute Git blob SHA-1 and SHA-256 of compressed archive bytes."""
    return _stream_archive(archive_path, copy_to=None)


def stage_and_verify_archive(
    source_archive: Path,
    staged_archive: Path,
    *,
    expected_git_blob: str,
) -> ArchiveHashes:
    """Copy archive into staging while computing and verifying compressed digests."""
    hashes = _stream_archive(source_archive, copy_to=staged_archive)
    if hashes.git_blob_sha1 != expected_git_blob:
        raise PreparationError(
            "verify_archive",
            "git_blob_mismatch",
            f"Archive Git blob mismatch: expected {expected_git_blob}, got {hashes.git_blob_sha1}.",
        )
    return hashes


def _stream_archive(archive_path: Path, *, copy_to: Path | None) -> ArchiveHashes:
    """Stream archive bytes once to compute digests and optionally copy to staging."""
    if not archive_path.is_file():
        raise PreparationError(
            "verify_archive",
            "archive_not_found",
            f"Archive file does not exist: {archive_path.name}",
        )

    size_bytes = os.path.getsize(archive_path)
    git_digest = hashlib.sha1()
    git_digest.update(f"blob {size_bytes}\0".encode("ascii"))
    archive_digest = hashlib.sha256()

    try:
        with archive_path.open("rb") as src:
            dst = copy_to.open("wb") if copy_to is not None else None
            try:
                while chunk := src.read(_CHUNK_SIZE):
                    if dst is not None:
                        dst.write(chunk)
                    git_digest.update(chunk)
                    archive_digest.update(chunk)
            finally:
                if dst is not None:
                    dst.close()
    except OSError as exc:
        raise PreparationError(
            "verify_archive",
            "unreadable_archive",
            f"Failed to read archive bytes: {type(exc).__name__}",
        ) from exc

    return ArchiveHashes(
        size_bytes=size_bytes,
        git_blob_sha1=git_digest.hexdigest(),
        sha256=archive_digest.hexdigest(),
    )


def extract_xz_to_sqlite(archive_path: Path, scratch_db_path: Path) -> None:
    """Stream-decompress an .xz archive into scratch_db_path and close both handles."""
    try:
        with lzma.open(archive_path, "rb") as src, scratch_db_path.open("wb") as dst:
            while chunk := src.read(_CHUNK_SIZE):
                dst.write(chunk)
    except (lzma.LZMAError, EOFError, OSError) as exc:
        raise PreparationError(
            "extract_archive",
            "invalid_xz_archive",
            f"Failed to decompress XZ archive: {type(exc).__name__}",
        ) from exc


def _quote_ident(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def resolve_wamm_layout(
    connection: sqlite3.Connection,
    *,
    schema_policy: Literal["auto", "pinned_combined_data", "logical_columns"] = "auto",
) -> WammSourceLayout:
    """Inspect SQLite metadata and resolve the source table and request/label columns."""
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
    except sqlite3.DatabaseError as exc:
        raise PreparationError(
            "open_database",
            "unreadable_sqlite_database",
            f"Extracted file is not a readable SQLite database: {type(exc).__name__}",
        ) from exc

    if not tables:
        raise PreparationError(
            "inspect_schema",
            "missing_source_table",
            "Source SQLite database contains no user tables.",
        )

    table_cols: dict[str, dict[str, str]] = {
        table: {
            row[1]: row[1]
            for row in connection.execute(f"PRAGMA table_info({_quote_ident(table)})").fetchall()
        }
        for table in tables
    }

    if schema_policy == "pinned_combined_data":
        if "combined_data" not in table_cols:
            raise PreparationError(
                "inspect_schema",
                "missing_source_table",
                "Pinned schema requires table 'combined_data'.",
            )
        cols = table_cols["combined_data"]
        if "col1" not in cols or "col2" not in cols:
            raise PreparationError(
                "inspect_schema",
                "missing_required_columns",
                "Table 'combined_data' must declare columns 'col1' and 'col2'.",
            )
        return WammSourceLayout(
            table_name="combined_data",
            request_column="col1",
            label_column="col2",
            mapping_kind="pinned_combined_data",
        )

    logical_candidates: list[WammSourceLayout] = []
    for table, cols in table_cols.items():
        lower_cols = {name.lower(): name for name in cols}
        if "full_http_request" in lower_cols and "label" in lower_cols:
            logical_candidates.append(
                WammSourceLayout(
                    table_name=table,
                    request_column=lower_cols["full_http_request"],
                    label_column=lower_cols["label"],
                    mapping_kind="logical_columns",
                )
            )

    if schema_policy == "logical_columns":
        if len(logical_candidates) == 1:
            return logical_candidates[0]
        if len(logical_candidates) > 1:
            raise PreparationError(
                "inspect_schema",
                "ambiguous_source_table",
                "Multiple SQLite tables declare 'Full_HTTP_Request' and 'Label'.",
            )
        raise PreparationError(
            "inspect_schema",
            "invalid_source_schema",
            "Expected a single table declaring 'Full_HTTP_Request' and 'Label'.",
        )

    # schema_policy == "auto": require exactly one unambiguous candidate across layouts.
    pinned_candidates: list[WammSourceLayout] = []
    if "combined_data" in table_cols:
        cols = table_cols["combined_data"]
        if "col1" not in cols or "col2" not in cols:
            raise PreparationError(
                "inspect_schema",
                "missing_required_columns",
                "Table 'combined_data' must declare columns 'col1' and 'col2'.",
            )
        pinned_candidates.append(
            WammSourceLayout(
                table_name="combined_data",
                request_column="col1",
                label_column="col2",
                mapping_kind="pinned_combined_data",
            )
        )

    all_candidates = pinned_candidates + [
        c for c in logical_candidates if c.table_name != "combined_data"
    ]
    if len(all_candidates) == 1:
        return all_candidates[0]
    if len(all_candidates) > 1:
        raise PreparationError(
            "inspect_schema",
            "ambiguous_source_table",
            "Multiple candidate source tables found in SQLite database.",
        )

    raise PreparationError(
        "inspect_schema",
        "invalid_source_schema",
        "Expected 'combined_data(col1, col2)' or a single table declaring 'Full_HTTP_Request' and 'Label'.",
    )


def open_sqlite_readonly(db_path: Path) -> sqlite3.Connection:
    """Open an extracted SQLite database in read-only mode."""
    uri = db_path.resolve().as_uri() + "?mode=ro"
    try:
        return sqlite3.connect(uri, uri=True)
    except sqlite3.DatabaseError as exc:
        raise PreparationError(
            "open_database",
            "unreadable_sqlite_database",
            f"Unable to open extracted SQLite database: {type(exc).__name__}",
        ) from exc


def stream_wamm_rows(
    connection: sqlite3.Connection,
    layout: WammSourceLayout,
) -> Iterator[tuple[int, object, object]]:
    """Stream (source_rowid, request_value, label_value) ordered by rowid."""
    query = (
        f"SELECT rowid, {_quote_ident(layout.request_column)}, {_quote_ident(layout.label_column)} "
        f"FROM {_quote_ident(layout.table_name)} ORDER BY rowid"
    )
    try:
        cursor = connection.execute(query)
        while batch := cursor.fetchmany(4096):
            for rowid, request_value, label_value in batch:
                yield int(rowid), request_value, label_value
    except sqlite3.DatabaseError as exc:
        raise PreparationError(
            "read_rows",
            "unreadable_sqlite_rows",
            f"Failed reading SQLite rows: {type(exc).__name__}",
        ) from exc


def build_label_map(
    label_mapping: Mapping[str, tuple[str, str]],
) -> tuple[LabelMap, dict[str, str]]:
    """Build and validate the ordered LabelMap with 'normal' at index 0."""
    by_class_id: dict[str, tuple[str, list[str]]] = {}
    for source_label, (class_id, display_label) in sorted(label_mapping.items()):
        if class_id not in by_class_id:
            by_class_id[class_id] = (display_label, [source_label])
        else:
            existing_display, sources = by_class_id[class_id]
            if existing_display != display_label:
                raise PreparationError(
                    "reconcile_labels",
                    "conflicting_display_label",
                    f"Conflicting display labels configured for class_id '{class_id}'.",
                )
            sources.append(source_label)

    if "normal" not in by_class_id:
        raise PreparationError(
            "reconcile_labels",
            "missing_normal_class",
            "Label mapping must define class_id 'normal'.",
        )

    ordered_ids = ["normal"] + sorted(cid for cid in by_class_id if cid != "normal")
    classes_payload = []
    source_to_class_id: dict[str, str] = {}

    for idx, class_id in enumerate(ordered_ids):
        display_label, sources = by_class_id[class_id]
        sorted_sources = sorted(sources)
        classes_payload.append(
            {
                "index": idx,
                "class_id": class_id,
                "display_label": display_label,
                "source_labels": sorted_sources,
            }
        )
        for src in sorted_sources:
            source_to_class_id[src] = class_id

    label_map = LabelMap.from_dict(
        {
            "label_schema_version": SUPPORTED_LABEL_SCHEMA_VERSION,
            "classes": classes_payload,
        }
    )
    return label_map, source_to_class_id
