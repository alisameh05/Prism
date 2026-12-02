"""Saved request summaries, detail, and paginated Request History reads."""

from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Literal

from backend.saved_records import (
    SavedPage, SavedRecordNotFound, SavedScope, project_saved_timestamp, register_saved_timestamps,
)
from backend.storage import StorageError, connect_database
from core.contracts import MODEL_NAMES


RequestMode = Literal["manual", "simulation", "bulk"]
Verdict = Literal["normal", "malicious"]
RequestSort = Literal["timestamp", "confidence", "inference_time_ms"]
SortOrder = Literal["asc", "desc"]

_ENDPOINT = "json_extract(request.parsed_metadata, '$.endpoint')"
REQUEST_SUMMARY_PROJECTION = f"""
request.request_id, saved_utc(request.analyzed_at) AS analyzed_at,
COALESCE(json_extract(request.parsed_metadata, '$.method'), 'UNKNOWN') AS method,
{_ENDPOINT} AS endpoint, request.mode, request.model_id, request.model_name,
request.model_revision AS model_version, request.provider AS source,
request.classification AS verdict, request.class_id, request.class_label,
request.confidence, request.inference_time_ms, request.run_id
"""
_SORT_COLUMNS: dict[RequestSort, str] = {
    "timestamp": "analyzed_at", "confidence": "request.confidence", "inference_time_ms": "request.inference_time_ms",
}
_SORT_DIRECTIONS: dict[SortOrder, str] = {"asc": "ASC", "desc": "DESC"}


def has_saved_traffic(connection: sqlite3.Connection, scope: SavedScope) -> bool:
    """Check the pinned provider and run population across all dates."""
    predicates, parameters = scope.request_predicates(include_time=False)
    return connection.execute(
        "SELECT 1 FROM requests AS request WHERE " + " AND ".join(predicates) + " LIMIT 1", parameters,
    ).fetchone() is not None


@dataclass(frozen=True)
class RequestFilters:
    search: str | None = None
    mode: RequestMode | None = None
    model_id: str | None = None
    verdict: Verdict | None = None
    category: str | None = None

    def predicates(self) -> tuple[list[str], list[str]]:
        predicates = []
        parameters = []
        for column, value in (("mode", self.mode), ("model_id", self.model_id), ("classification", self.verdict)):
            if value is not None:
                predicates.append(f"request.{column} = ?")
                parameters.append(value)
        if self.category is not None:
            predicates.append("request.classification = 'malicious' AND request.class_id = ?")
            parameters.append(self.category)
        if self.search is not None:
            # SQLite's built-in lower() folds ASCII only, and instr() treats every character literally.
            predicates.append(f"(instr(lower(request.request_text), lower(?)) OR instr(lower({_ENDPOINT}), lower(?)))")
            parameters.extend((self.search, self.search))
        return predicates, parameters


def project_request_summary(row: sqlite3.Row) -> dict[str, object]:
    name = row["model_name"]
    return {
        **dict(row),
        "analyzed_at": project_saved_timestamp(row["analyzed_at"]),
        "model_name": MODEL_NAMES[row["model_id"]] if name is None else name,
    }


def find_request_summary(connection: sqlite3.Connection, request_id: str) -> dict[str, object] | None:
    """Read the shared summary by ID within the caller's saved-record snapshot."""

    row = connection.execute(
        f"SELECT {REQUEST_SUMMARY_PROJECTION} FROM requests AS request WHERE request.request_id = ?",
        (request_id,),
    ).fetchone()
    return project_request_summary(row) if row is not None else None


def read_request_detail(path: Path, request_id: str) -> dict[str, object]:
    try:
        with connect_database(path, read_only=True) as connection:
            register_saved_timestamps(connection)
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN")
            summary = find_request_summary(connection, request_id)
            if summary is None:
                raise SavedRecordNotFound("Saved request was not found.")
            row = connection.execute(
                "SELECT request.request_text, request.reference_label, alert.alert_id "
                "FROM requests AS request LEFT JOIN alerts AS alert ON alert.request_id = request.request_id "
                "WHERE request.request_id = ?",
                (request_id,),
            ).fetchone()
            request_text, reference_label, alert_id = row if row is not None else (None, None, None)
            return {
                "summary": summary,
                "request_text": request_text,
                "request_text_availability": "available" if request_text is not None else "unavailable",
                "reference_label": reference_label,
                "alert_id": alert_id,
            }
    except sqlite3.Error as exc:
        raise StorageError("Saved request detail could not be loaded.") from exc


def read_request_history(
    path: Path, scope: SavedScope, page: SavedPage, filters: RequestFilters, sort_by: RequestSort, sort_order: SortOrder,
) -> dict[str, object]:
    try:
        with connect_database(path, read_only=True) as connection:
            register_saved_timestamps(connection)
            connection.execute("BEGIN")
            resolved_scope = scope.resolve(connection)
            scope_predicates, scope_parameters = resolved_scope.request_predicates()
            filter_predicates, filter_parameters = filters.predicates()
            selection = "FROM requests AS request WHERE " + " AND ".join([*scope_predicates, *filter_predicates])
            parameters = (*scope_parameters, *filter_parameters)
            count = connection.execute(f"SELECT COUNT(*) {selection}", parameters).fetchone()[0]
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                f"SELECT {REQUEST_SUMMARY_PROJECTION} {selection} "
                f"ORDER BY {_SORT_COLUMNS[sort_by]} {_SORT_DIRECTIONS[sort_order]}, request.commit_cursor DESC "
                "LIMIT ? OFFSET ?",
                (*parameters, page.page_size, page.offset),
            )
            return page.payload([project_request_summary(row) for row in rows], count, resolved_scope)
    except sqlite3.Error as exc:
        raise StorageError("Saved request history could not be loaded.") from exc
