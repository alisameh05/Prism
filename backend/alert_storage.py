"""Summary and detail reads for committed alerts linked to malicious predictions."""

from dataclasses import dataclass
from pathlib import Path
import sqlite3

from backend.request_storage import find_request_summary
from backend.saved_records import (
    InvalidSavedScope, SavedPage, SavedRecordNotFound, SavedScope, project_saved_timestamp, register_saved_timestamps,
)
from backend.storage import StorageError, connect_database


ALERT_PROJECTION = """
alert.alert_id, alert.request_id, alert.category, request.class_label AS category_label,
saved_utc(alert.analyzed_at) AS analyzed_at, alert.endpoint, alert.confidence, alert.mode,
alert.model_id, alert.model_revision AS model_version, alert.provider AS source, alert.run_id
"""
_ALERT_REQUEST_LINK = "requests AS request ON request.request_id = alert.request_id"
ALERT_SOURCE = f"FROM alerts AS alert JOIN {_ALERT_REQUEST_LINK}"
ALERT_PREDICATE = "request.classification = 'malicious'"


@dataclass(frozen=True)
class AlertFilters:
    category: str | None = None
    endpoint_selector: str | None = None
    include_unknown_endpoint: bool | None = None

    def __post_init__(self) -> None:
        if self.endpoint_selector == "unknown" and self.include_unknown_endpoint is False:
            raise InvalidSavedScope("An unknown endpoint selector requires unknown endpoints.")

    def predicates(self, connection: sqlite3.Connection) -> tuple[list[str], list[str]]:
        predicates = [ALERT_PREDICATE]
        parameters: list[str] = []
        if self.category is not None:
            predicates.append("alert.category = ?")
            parameters.append(self.category)

        if self.endpoint_selector is None:
            if self.include_unknown_endpoint is False:
                predicates.append("alert.endpoint IS NOT NULL")
        elif self.endpoint_selector == "unknown":
            predicates.append("alert.endpoint IS NULL")
        else:
            representative = connection.execute(
                f"SELECT alert.endpoint {ALERT_SOURCE} WHERE {ALERT_PREDICATE} AND alert.alert_id = ?",
                (self.endpoint_selector,),
            ).fetchone()
            if representative is None:
                raise SavedRecordNotFound("Endpoint representative was not found.")
            if representative[0] is None:
                raise InvalidSavedScope("Endpoint representative must have a known endpoint.")
            endpoint_predicate = "alert.endpoint COLLATE BINARY = ?"
            if self.include_unknown_endpoint is True:
                endpoint_predicate = f"({endpoint_predicate} OR alert.endpoint IS NULL)"
            predicates.append(endpoint_predicate)
            parameters.append(representative[0])
        return predicates, parameters


def project_alert(row: sqlite3.Row) -> dict[str, object]:
    return {**dict(row), "analyzed_at": project_saved_timestamp(row["analyzed_at"])}


def read_alert_detail(path: Path, alert_id: str) -> dict[str, object]:
    try:
        with connect_database(path, read_only=True) as connection:
            register_saved_timestamps(connection)
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN")
            # The alert remains readable even when its linked request is unavailable.
            row = connection.execute(
                f"SELECT {ALERT_PROJECTION} FROM alerts AS alert LEFT JOIN {_ALERT_REQUEST_LINK} WHERE alert.alert_id = ?",
                (alert_id,),
            ).fetchone()
            if row is None:
                raise SavedRecordNotFound("Saved alert was not found.")
            request = find_request_summary(connection, row["request_id"])
            return {
                "summary": project_alert(row),
                "request": request,
                "request_availability": "available" if request is not None else "unavailable",
            }
    except sqlite3.Error as exc:
        raise StorageError("Saved alert detail could not be loaded.") from exc


def read_alerts(path: Path, scope: SavedScope, page: SavedPage, filters: AlertFilters) -> dict[str, object]:
    try:
        with connect_database(path, read_only=True) as connection:
            register_saved_timestamps(connection)
            connection.execute("BEGIN")
            resolved_scope = scope.resolve(connection)
            scope_predicates, scope_parameters = resolved_scope.request_predicates()
            alert_predicates, alert_parameters = filters.predicates(connection)
            selection = f"{ALERT_SOURCE} WHERE " + " AND ".join([*scope_predicates, *alert_predicates])
            parameters = (*scope_parameters, *alert_parameters)
            count = connection.execute(f"SELECT COUNT(*) {selection}", parameters).fetchone()[0]
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                f"SELECT {ALERT_PROJECTION} {selection} "
                "ORDER BY analyzed_at DESC, request.commit_cursor DESC LIMIT ? OFFSET ?",
                (*parameters, page.page_size, page.offset),
            )
            return page.payload([project_alert(row) for row in rows], count, resolved_scope)
    except sqlite3.Error as exc:
        raise StorageError("Saved alerts could not be loaded.") from exc
