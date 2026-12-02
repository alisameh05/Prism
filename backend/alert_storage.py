"""Summary and detail reads for committed alerts linked to malicious predictions."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from backend.request_storage import find_request_summary
from backend.saved_records import (
    InvalidSavedScope, SavedPage, SavedRecordNotFound, SavedScope, project_saved_timestamp, register_saved_timestamps,
)
from backend.saved_timeline import SavedTimeline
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

    def public_scope(self) -> dict[str, object]:
        return {
            "category": self.category, "endpoint": self.endpoint_selector,
            "include_unknown_endpoint": self.include_unknown_endpoint,
        }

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


def _select_alerts(
    connection: sqlite3.Connection, scope: SavedScope, filters: AlertFilters,
) -> tuple[str, tuple[int | str, ...]]:
    scope_predicates, scope_parameters = scope.request_predicates()
    alert_predicates, alert_parameters = filters.predicates(connection)
    selection = f"{ALERT_SOURCE} WHERE " + " AND ".join([*scope_predicates, *alert_predicates])
    return selection, (*scope_parameters, *alert_parameters)


def project_alert(row: sqlite3.Row) -> dict[str, object]:
    return {**dict(row), "analyzed_at": project_saved_timestamp(row["analyzed_at"])}


def _read_alert_rows(
    connection: sqlite3.Connection, selection: str, parameters: tuple[int | str, ...], page: SavedPage,
) -> list[dict[str, object]]:
    cursor = connection.cursor()
    cursor.row_factory = sqlite3.Row
    rows = cursor.execute(
        f"SELECT {ALERT_PROJECTION} {selection} "
        "ORDER BY analyzed_at DESC, request.commit_cursor DESC LIMIT ? OFFSET ?",
        (*parameters, page.page_size, page.offset),
    )
    return [project_alert(row) for row in rows]


def read_recent_alerts(connection: sqlite3.Connection, scope: SavedScope) -> list[dict[str, object]]:
    """Read the first five alerts within an already resolved saved-record snapshot."""
    selection, parameters = _select_alerts(connection, scope, AlertFilters())
    return _read_alert_rows(connection, selection, parameters, SavedPage(page_size=5))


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
            selection, parameters = _select_alerts(connection, resolved_scope, filters)
            count = connection.execute(f"SELECT COUNT(*) {selection}", parameters).fetchone()[0]
            rows = _read_alert_rows(connection, selection, parameters, page)
            return page.payload(rows, count, resolved_scope)
    except sqlite3.Error as exc:
        raise StorageError("Saved alerts could not be loaded.") from exc


def read_threat_summary(path: Path, scope: SavedScope, filters: AlertFilters) -> dict[str, object]:
    timeline = SavedTimeline()
    categories: Counter[str] = Counter()
    category_labels: dict[str, str] = {}
    endpoints: Counter[str] = Counter()
    endpoint_ids: dict[str, str] = {}
    unknown = 0
    try:
        with connect_database(path, read_only=True) as connection:
            register_saved_timestamps(connection)
            connection.execute("BEGIN")
            scope = scope.resolve(connection)
            read_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            selection, parameters = _select_alerts(connection, scope, filters)
            rows = connection.execute(
                "SELECT saved_utc(request.analyzed_at), alert.category, request.class_label, alert.endpoint, alert.alert_id "
                f"{selection} ORDER BY request.commit_cursor",
                parameters,
            )
            for analyzed_at, category, label, endpoint, alert_id in rows:
                if (
                    not isinstance(category, str) or not isinstance(alert_id, str)
                    or (label is not None and not isinstance(label, str))
                    or (endpoint is not None and not isinstance(endpoint, str))
                ):
                    raise StorageError("Saved alert metadata could not be loaded.")
                timeline.record(analyzed_at)
                categories[category] += 1
                if label is not None:
                    category_labels.setdefault(category, label)
                if endpoint is None:
                    unknown += 1
                else:
                    endpoints[endpoint] += 1
                    endpoint_ids.setdefault(endpoint, alert_id)

            population, population_parameters = scope.request_predicates(include_time=False)
            has_saved_traffic = connection.execute(
                "SELECT 1 FROM requests AS request WHERE " + " AND ".join(population) + " LIMIT 1",
                population_parameters,
            ).fetchone() is not None
    except sqlite3.Error as exc:
        raise StorageError("The threat summary could not be loaded.") from exc

    normalized_scope = scope.public_scope() | filters.public_scope()
    alert_filter = {
        key: str(value).lower() if isinstance(value, bool) else value
        for key, value in normalized_scope.items() if value is not None
    } | {"as_of_commit_seq": scope.as_of_commit_seq}
    bins = timeline.build(scope.from_ts, scope.to_ts)
    return {
        "scope": normalized_scope,
        "as_of_commit_seq": scope.as_of_commit_seq,
        "read_at": read_at,
        "has_saved_traffic": has_saved_traffic,
        "alert_filter": alert_filter,
        "total_alerts": sum(categories.values()),
        "distinct_categories": len(categories),
        "unknown_endpoint_count": unknown,
        "unknown_endpoint_filter": {**alert_filter, "endpoint": "unknown"} if unknown else None,
        "categories": [
            {"category": key, "category_label": category_labels.get(key), "count": categories[key],
             "alert_filter": {**alert_filter, "category": key}}
            for key in sorted(categories, key=lambda key: (-categories[key], key))
        ],
        "known_endpoints": [
            {"endpoint": key, "endpoint_filter": endpoint_ids[key], "count": endpoints[key],
             "alert_filter": {**alert_filter, "endpoint": endpoint_ids[key], "include_unknown_endpoint": "false"}}
            for key in sorted(endpoints, key=lambda key: (-endpoints[key], key))
        ],
        "timeline": {
            "from_ts": bins.from_ts, "to_ts": bins.to_ts, "interval_minutes": bins.interval_minutes, "zone": "UTC",
            "bins": [
                {"from_ts": bucket.from_ts, "to_ts": bucket.to_ts, "count": bucket.count,
                 "alert_filter": {**alert_filter, "from_ts": bucket.from_ts}
                 | ({"to_ts": bucket.to_ts} if bucket.to_ts is not None else {})}
                for bucket in bins.bins
            ],
        },
    }
