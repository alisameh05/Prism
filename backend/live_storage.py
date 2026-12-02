"""Read the selected simulation and its committed requests in one snapshot."""

from pathlib import Path
import sqlite3

from backend.request_storage import REQUEST_SUMMARY_PROJECTION, project_request_summary
from backend.saved_records import InvalidSavedScope, SavedRecordNotFound, register_saved_timestamps
from backend.storage import StorageError, connect_database, select_current_simulation_id


_SIMULATION_REQUESTS = "FROM requests AS request WHERE request.run_id = ? AND request.mode = 'simulation'"
_SELECT_ROWS = f"SELECT {REQUEST_SUMMARY_PROJECTION}, request.commit_cursor AS commit_seq {_SIMULATION_REQUESTS}"


def _read_committed_batch(
    connection: sqlite3.Connection, run_id: str, limit: int, after_commit_seq: int | None, count_only: bool,
) -> dict[str, object]:
    if after_commit_seq is None:
        high_water = connection.execute(
            f"SELECT COALESCE(MAX(request.commit_cursor), 0) {_SIMULATION_REQUESTS}", (run_id,),
        ).fetchone()[0]
        recent = connection.execute(
            f"{_SELECT_ROWS} ORDER BY analyzed_at DESC, request.commit_cursor DESC LIMIT ?", (run_id, limit),
        ).fetchall()
        return {
            "rows": [project_request_summary(row) for row in recent],
            "next_commit_seq": high_water, "waiting_count": 0, "has_more": False,
        }

    if after_commit_seq and connection.execute(
        f"SELECT 1 {_SIMULATION_REQUESTS} AND request.commit_cursor = ?", (run_id, after_commit_seq),
    ).fetchone() is None:
        raise InvalidSavedScope("The cursor does not identify a committed request in this simulation.")

    scope = (run_id, after_commit_seq)
    waiting_count = connection.execute(
        f"SELECT COUNT(*) {_SIMULATION_REQUESTS} AND request.commit_cursor > ?", scope,
    ).fetchone()[0]
    rows = [] if count_only else connection.execute(
        f"{_SELECT_ROWS} AND request.commit_cursor > ? ORDER BY request.commit_cursor ASC LIMIT ?", (*scope, limit),
    ).fetchall()
    return {
        "rows": [project_request_summary(row) for row in rows],
        "next_commit_seq": rows[-1]["commit_seq"] if rows else after_commit_seq,
        "waiting_count": waiting_count, "has_more": waiting_count > len(rows),
    }


def read_live_stream(
    path: Path, run_id: str | None, limit: int, *, after_commit_seq: int | None, count_only: bool,
) -> dict[str, object]:
    try:
        with connect_database(path, read_only=True) as connection:
            connection.row_factory = sqlite3.Row
            register_saved_timestamps(connection)
            connection.execute("BEGIN")
            if run_id is None:
                run_id = select_current_simulation_id(connection)
            if run_id is None:
                return {
                    "run_id": None, "state": None, "model_id": None, "model_version": None, "source": None,
                    "bundle_id": None, "rows": [], "next_commit_seq": 0, "waiting_count": 0, "has_more": False,
                }

            run = connection.execute(
                "SELECT run_id, state, model_id, model_revision AS model_version, provider AS source, bundle_id "
                "FROM runs WHERE run_id = ? AND mode = 'simulation'", (run_id,),
            ).fetchone()
            if run is None:
                raise SavedRecordNotFound("Saved simulation was not found.")

            return {**dict(run), **_read_committed_batch(connection, run_id, limit, after_commit_seq, count_only)}
    except sqlite3.Error as exc:
        raise StorageError("Saved Live Stream could not be loaded.") from exc
