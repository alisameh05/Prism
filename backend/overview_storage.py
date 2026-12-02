"""Read Overview activity and recent alerts in one saved-record snapshot."""

from collections import Counter
from collections.abc import Callable
from datetime import datetime, timezone
import json
import logging
import math
from pathlib import Path
import sqlite3

from backend.alert_storage import read_recent_alerts
from backend.saved_records import SavedScope, register_saved_timestamps
from backend.saved_timeline import SavedTimeline
from backend.storage import StorageError, connect_database


logger = logging.getLogger("prism.api")


def _unavailable_saved_section(message: str) -> dict[str, object]:
    return {"status": "unavailable", "reason": {"code": "STORAGE_FAILED", "message": message}, "data": None}


def _read_saved_section(read: Callable[[], dict[str, object]], failure_message: str) -> dict[str, object]:
    try:
        data = read()
    except (sqlite3.Error, StorageError):
        logger.error(failure_message)
        return _unavailable_saved_section(failure_message)
    return {"status": "available", "reason": None, "data": data}


def _activity(connection: sqlite3.Connection, scope: SavedScope, scope_filter: dict[str, object]) -> dict[str, object]:
    timeline = SavedTimeline()
    categories: Counter[str] = Counter()
    category_labels: dict[str, str] = {}
    normal = malicious = sample_count = 0
    mean_ms = 0.0
    predicates, parameters = scope.request_predicates()
    selection = "FROM requests AS request WHERE " + " AND ".join(predicates)
    rows = connection.execute(
        "SELECT saved_utc(request.analyzed_at), request.classification, request.class_id, "
        f"request.class_label, request.inference_time_ms {selection} ORDER BY request.commit_cursor",
        parameters,
    )
    for analyzed_at, verdict, category, label, duration_ms in rows:
        timeline.record(analyzed_at)
        if verdict == "normal":
            normal += 1
        elif verdict == "malicious":
            malicious += 1
            if not isinstance(category, str) or not category.strip() or (label is not None and not isinstance(label, str)):
                raise StorageError("Saved prediction category could not be loaded.")
            categories[category] += 1
            if label is not None:
                category_labels.setdefault(category, label)
        else:
            raise StorageError("Saved prediction verdict could not be loaded.")
        if duration_ms is not None:
            if not isinstance(duration_ms, (int, float)) or not math.isfinite(duration_ms) or duration_ms < 0:
                raise StorageError("Saved prediction duration could not be loaded.")
            sample_count += 1
            mean_ms += (duration_ms - mean_ms) / sample_count

    total = normal + malicious
    has_saved_traffic = total > 0
    if not has_saved_traffic:
        population, population_parameters = scope.request_predicates(include_time=False)
        has_saved_traffic = connection.execute(
            "SELECT 1 FROM requests AS request WHERE " + " AND ".join(population) + " LIMIT 1",
            population_parameters,
        ).fetchone() is not None
    bins = timeline.build(scope.from_ts, scope.to_ts)
    return {
        "has_saved_traffic": has_saved_traffic,
        "history_filter": scope_filter,
        "total_predictions": total,
        "normal_predictions": normal,
        "malicious_predictions": malicious,
        "malicious_share": malicious / total if total else None,
        "mean_inference_time_ms": mean_ms if sample_count else None,
        "mean_inference_sample_count": sample_count,
        "categories": [
            {"category": key, "category_label": category_labels.get(key), "count": categories[key],
             "alert_filter": {**scope_filter, "category": key}}
            for key in sorted(categories, key=lambda key: (-categories[key], key))
        ],
        "timeline": {
            "from_ts": bins.from_ts, "to_ts": bins.to_ts, "interval_minutes": bins.interval_minutes, "zone": "UTC",
            "bins": [
                {"from_ts": bucket.from_ts, "to_ts": bucket.to_ts, "count": bucket.count,
                 "history_filter": {**scope_filter, "from_ts": bucket.from_ts}
                 | ({"to_ts": bucket.to_ts} if bucket.to_ts is not None else {})}
                for bucket in bins.bins
            ],
        },
    }


def _recent_alerts(connection: sqlite3.Connection, scope: SavedScope, scope_filter: dict[str, object]) -> dict[str, object]:
    rows = read_recent_alerts(connection, scope)
    # SQLite permits binary values in text columns. Keep unreadable alert rows local to this section.
    try:
        json.dumps(rows, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise StorageError("Saved alert metadata could not be loaded.") from exc
    return {"alert_filter": scope_filter, "rows": rows}


def read_overview_saved(path: Path, scope: SavedScope) -> dict[str, object]:
    activity_failure = "Saved activity could not be loaded."
    alerts_failure = "Recent alerts could not be loaded."
    read_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    try:
        with connect_database(path, read_only=True) as connection:
            register_saved_timestamps(connection)
            connection.execute("BEGIN")
            scope = scope.resolve(connection)
            normalized = scope.public_scope()
            scope_filter = {key: value for key, value in normalized.items() if value is not None}
            scope_filter["as_of_commit_seq"] = scope.as_of_commit_seq
            return {
                "scope": normalized, "as_of_commit_seq": scope.as_of_commit_seq, "read_at": read_at,
                "activity": _read_saved_section(lambda: _activity(connection, scope, scope_filter), activity_failure),
                "recent_alerts": _read_saved_section(lambda: _recent_alerts(connection, scope, scope_filter), alerts_failure),
            }
    except (sqlite3.Error, StorageError):
        logger.error("Saved Overview scope could not be loaded.")
        return {
            "scope": None, "as_of_commit_seq": None, "read_at": read_at,
            "activity": _unavailable_saved_section(activity_failure),
            "recent_alerts": _unavailable_saved_section(alerts_failure),
        }
