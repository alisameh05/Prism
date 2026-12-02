"""Projection and scope for committed alerts linked to malicious predictions."""

from dataclasses import dataclass
from pathlib import Path
import sqlite3

from backend.saved_records import InvalidSavedScope, SavedPage, SavedRecordNotFound, SavedScope, register_saved_timestamps
from backend.storage import StorageError, connect_database


ALERT_PROJECTION = """
alert.alert_id, alert.request_id, alert.category, request.class_label AS category_label,
saved_utc(alert.analyzed_at) AS analyzed_at, alert.endpoint, alert.confidence, alert.mode,
alert.model_id, alert.model_revision AS model_version, alert.provider AS source, alert.run_id
"""
ALERT_SOURCE = "FROM alerts AS alert JOIN requests AS request ON request.request_id = alert.request_id"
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
    projected = dict(row)
    analyzed_at = row["analyzed_at"]
    if analyzed_at.endswith("000Z"):
        projected["analyzed_at"] = analyzed_at[:-4] + "Z"
    return projected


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
