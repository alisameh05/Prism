"""SQLite admission, status reads and item transactions for bulk runs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import TYPE_CHECKING, cast
from uuid import uuid4

from backend.storage import OperationConflict, StorageError, connect_database, insert_prediction_records

if TYPE_CHECKING:
    from backend.services.bulk_validation import StagedRow
    from backend.services.inference import InferenceResult


@dataclass(frozen=True)
class BulkStart:
    operation_key: str
    staging_id: str
    model_id: str
    expected_model_version: str
    expected_source: str


@dataclass(frozen=True)
class BulkStageIdentity:
    input_identity: str
    label_map_identity: str | None
    references_verified: bool


class StageNotFound(LookupError):
    """The validated CSV is missing or expired."""


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _snapshot(connection: sqlite3.Connection, run_id: str) -> dict[str, object] | None:
    run = connection.execute(
        "SELECT runs.*, bulk_runs.staging_id, bulk_runs.validation_summary FROM runs "
        "JOIN bulk_runs USING (run_id) WHERE run_id = ? AND mode = 'bulk'", (run_id,),
    ).fetchone()
    if run is None:
        return None
    validation = json.loads(run["validation_summary"])
    page_size = 50
    items = connection.execute(
        "SELECT item.*, req.analyzed_at, req.class_id, req.class_label, req.classification, "
        "req.confidence, req.inference_time_ms FROM run_items AS item "
        "LEFT JOIN requests AS req USING (request_id) WHERE item.run_id = ? "
        "ORDER BY item.record_number LIMIT ?", (run_id, page_size),
    ).fetchall()
    model = {"model_id": run["model_id"], "model_version": run["model_revision"], "source": run["provider"]}
    rows = []
    for item in items:
        prediction = None
        if item["save_state"] == "saved":
            prediction = {
                **model,
                **{field: item[field] for field in (
                    "analyzed_at", "class_id", "class_label", "classification", "confidence", "inference_time_ms",
                )},
            }
        exclusion = None
        if item["validation_state"] == "valid" and not item["evaluation_eligible"]:
            exclusion = "unrecognized_reference_label" if (item["reference_label"] or "").strip() else "absent_reference_label"
        rows.append({
            **{field: item[field] for field in (
                "run_item_id", "record_number", "validation_state", "validation_reason", "inference_state", "save_state",
                "request_id", "alert_id", "reference_label", "reference_class_id",
            )},
            "prediction": prediction,
            "evaluation_eligible": bool(item["evaluation_eligible"]),
            "evaluation_exclusion_reason": exclusion,
        })
    matching_count = validation["data_records"]
    return {
        **model,
        **{field: run[field] for field in ("run_id", "mode", "bundle_id", "state", "created_at", "updated_at", "finished_at")},
        "input_source": {"staging_id": run["staging_id"], "file_name": validation["file_name"]},
        "validation": validation,
        "counts": {
            "data_records": matching_count,
            "rejected_at_validation": validation["rejected_records"],
            "submitted_for_inference": run["submitted_count"],
            "saved": run["saved_count"],
        },
        "progress_incomplete": bool(run["progress_incomplete"]),
        "failure_reason": json.loads(run["failure_reason"]) if run["failure_reason"] else None,
        "items": {
            "rows": rows,
            "matching_count": matching_count,
            "page": 1,
            "page_size": page_size,
            "total_pages": (matching_count + page_size - 1) // page_size,
        },
    }


def _replay(connection: sqlite3.Connection, start: BulkStart) -> dict[str, object] | None:
    operation = connection.execute(
        "SELECT op.kind, op.state, op.run_id, op.expected_model_id, op.expected_model_revision, op.expected_provider, "
        "bulk_runs.staging_id, op.input_identity = bulk_runs.input_identity, runs.mode, op.receipt_data IS NOT NULL "
        "FROM operation_keys AS op LEFT JOIN runs ON runs.run_id = op.run_id "
        "LEFT JOIN bulk_runs ON bulk_runs.run_id = op.run_id WHERE op.operation_key = ?", (start.operation_key,),
    ).fetchone()
    if operation is None:
        return None
    kind, state, run_id, model_id, revision, provider, staging_id, has_matching_input, run_mode, has_receipt = operation
    if kind != "run":
        raise OperationConflict("OPERATION_KEY_CONFLICT")
    if run_mode is None and (run_id is not None or (state == "committed" and not has_receipt)):
        raise StorageError("Linked operation run could not be loaded.")
    if run_mode != "bulk" and staging_id is None:
        raise OperationConflict("OPERATION_KEY_CONFLICT")
    if run_mode != "bulk" or run_id is None or staging_id is None or not has_matching_input:
        raise StorageError("Bulk Start binding could not be loaded.")
    if (staging_id, model_id, revision, provider) != (
        start.staging_id, start.model_id, start.expected_model_version, start.expected_source,
    ):
        raise OperationConflict("OPERATION_KEY_CONFLICT")
    if state != "committed":
        raise OperationConflict("OPERATION_IN_PROGRESS")
    if (snapshot := _snapshot(connection, run_id)) is None:
        raise StorageError("Committed bulk admission could not be loaded.")
    return snapshot


def _stage(connection: sqlite3.Connection, staging_id: str) -> sqlite3.Row:
    if connection.execute("SELECT 1 FROM bulk_runs WHERE staging_id = ?", (staging_id,)).fetchone():
        raise OperationConflict("STAGING_ALREADY_USED")
    stage = connection.execute(
        "SELECT input_identity, staged_data FROM bulk_staging WHERE staging_id = ? AND expires_at > ?",
        (staging_id, _timestamp()),
    ).fetchone()
    if stage is None:
        raise StageNotFound
    return stage


def _stage_identity(stage: sqlite3.Row, payload: dict) -> BulkStageIdentity:
    return BulkStageIdentity(
        stage["input_identity"], payload.get("label_map_identity"),
        payload["validation"]["label_coverage"] is not None,
    )


def lookup_bulk_start(path: Path, start: BulkStart) -> dict[str, object] | BulkStageIdentity:
    """Resolve replay or conflicts before a fresh start consults the model registry."""
    try:
        with connect_database(path, read_only=True) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN")
            replay = _replay(connection, start)
            if replay is not None:
                return replay
            stage = _stage(connection, start.staging_id)
            return _stage_identity(stage, json.loads(stage["staged_data"]))
    except (sqlite3.Error, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise StorageError("Bulk admission lookup failed.") from exc


def admit_bulk(
    path: Path, start: BulkStart, stage_identity: BulkStageIdentity, bundle_id: str,
) -> tuple[dict[str, object], bool]:
    """Claim the stage through its unique run link and commit the run and Start together."""
    run_id = str(uuid4())
    try:
        with connect_database(path) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            replay = _replay(connection, start)
            if replay is not None:
                return replay, False
            stage = _stage(connection, start.staging_id)
            payload = json.loads(stage["staged_data"])
            if _stage_identity(stage, payload) != stage_identity:
                raise StorageError("Validated bulk input identity could not be verified.")
            now = _timestamp()
            connection.execute(
                "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, provider, bundle_id, state, "
                "created_at, updated_at) VALUES (?, 'bulk', 'csv', ?, ?, ?, ?, 'starting', ?, ?)",
                (run_id, start.model_id, start.expected_model_version, start.expected_source, bundle_id, now, now),
            )
            connection.execute(
                "INSERT INTO bulk_runs (run_id, staging_id, input_identity, validation_summary) VALUES (?, ?, ?, ?)",
                (run_id, start.staging_id, stage_identity.input_identity, json.dumps(payload["validation"])),
            )
            connection.executemany(
                "INSERT INTO run_items (run_item_id, run_id, record_number, validation_state, inference_state, "
                "save_state, reference_label, reference_class_id, evaluation_eligible) "
                "VALUES (?, ?, ?, 'valid', 'pending', 'pending', ?, ?, ?)",
                [(str(uuid4()), run_id, row["record_number"], row["reference_label"], row.get("mapped_reference_class_id"),
                  row.get("eval_eligible", False)) for row in payload["rows"]],
            )
            connection.executemany(
                "INSERT INTO run_items (run_item_id, run_id, record_number, validation_state, validation_reason, "
                "inference_state, save_state) VALUES (?, ?, ?, 'rejected', ?, 'skipped', 'not_applicable')",
                [(str(uuid4()), run_id, row["record_number"], row["reason"]) for row in payload["validation"]["rejections"]],
            )
            connection.execute(
                "INSERT INTO operation_keys (operation_key, kind, input_identity, expected_model_id, "
                "expected_model_revision, expected_provider, state, run_id, created_at, updated_at) "
                "VALUES (?, 'run', ?, ?, ?, ?, 'committed', ?, ?, ?)",
                (start.operation_key, stage_identity.input_identity, start.model_id, start.expected_model_version,
                 start.expected_source, run_id, now, now),
            )
            snapshot = _snapshot(connection, run_id)
            if snapshot is None:
                raise StorageError("Bulk admission snapshot could not be verified.")
            return snapshot, True
    except sqlite3.Error as exc:
        # A failed commit acknowledgement can still leave a durable admission.
        # Only the writer whose generated ID was committed owns the handoff.
        recovered = lookup_bulk_start(path, start)
        if isinstance(recovered, dict):
            return recovered, recovered["run_id"] == run_id
        raise StorageError("Bulk admission could not be committed.") from exc
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise StorageError("Bulk admission could not be committed.") from exc


def get_bulk_snapshot(path: Path, run_id: str) -> dict[str, object] | None:
    try:
        with connect_database(path, read_only=True) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN")
            return _snapshot(connection, run_id)
    except (sqlite3.Error, ValueError, TypeError, KeyError) as exc:
        raise StorageError("Bulk run could not be loaded.") from exc


def get_bulk_rows(path: Path, run_id: str) -> list[StagedRow]:
    try:
        with connect_database(path) as connection:
            stage = connection.execute(
                "SELECT staged_data FROM bulk_runs JOIN bulk_staging USING (staging_id) WHERE run_id = ?", (run_id,),
            ).fetchone()
            if stage is not None:
                return cast("list[StagedRow]", json.loads(stage[0])["rows"])
    except (sqlite3.Error, ValueError, TypeError, KeyError) as exc:
        raise StorageError("Admitted bulk input could not be loaded.") from exc
    raise StorageError("Admitted bulk input is missing.")


def claim_bulk_item(path: Path, run_id: str, record_number: int) -> None:
    """Record submission before inference starts. Only one item can be in flight."""
    try:
        with connect_database(path) as connection:
            updated = connection.execute(
                "UPDATE runs SET state = 'running', submitted_count = submitted_count + 1, updated_at = ? "
                "WHERE run_id = ? AND mode = 'bulk' AND state IN ('starting', 'running') AND submitted_count = saved_count "
                "AND ? = (SELECT min(record_number) FROM run_items WHERE run_id = ? AND inference_state = 'pending')",
                (_timestamp(), run_id, record_number, run_id),
            )
            if updated.rowcount != 1:
                raise StorageError("Bulk item claim could not be recorded.")
    except sqlite3.Error as exc:
        raise StorageError("Bulk item claim could not be recorded.") from exc


def save_bulk_item(
    path: Path, run_id: str, row: StagedRow, prediction: InferenceResult, parsed_metadata: str,
) -> None:
    """Persist immutable evidence, its optional alert and saved progress in one transaction."""
    request_id = str(uuid4())
    alert_id = str(uuid4()) if prediction.classification == "malicious" else None
    now = _timestamp()
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            insert_prediction_records(
                connection, request_id=request_id, alert_id=alert_id, analyzed_at=now,
                model_id=prediction.model_id, model_revision=prediction.model_version, provider=prediction.source,
                classification=prediction.classification, class_id=prediction.class_id, class_label=prediction.class_label,
                confidence=prediction.confidence, inference_time_ms=prediction.inference_time_ms,
                request_text=row["request_text"], parsed_metadata=parsed_metadata, mode="bulk", run_id=run_id,
                reference_label=row["reference_label"],
            )
            item = connection.execute(
                "UPDATE run_items SET inference_state = 'succeeded', save_state = 'saved', request_id = ?, alert_id = ? "
                "WHERE run_id = ? AND record_number = ? AND inference_state = 'pending' AND save_state = 'pending'",
                (request_id, alert_id, run_id, row["record_number"]),
            )
            run = connection.execute(
                "UPDATE runs SET saved_count = saved_count + 1, updated_at = ? WHERE run_id = ? AND mode = 'bulk' "
                "AND state = 'running' AND submitted_count = saved_count + 1 "
                "AND model_id = ? AND model_revision = ? AND provider = ?",
                (now, run_id, prediction.model_id, prediction.model_version, prediction.source),
            )
            if item.rowcount != 1 or run.rowcount != 1:
                raise StorageError("Bulk saved outcome could not be recorded.")
    except sqlite3.Error as exc:
        raise StorageError("Bulk saved outcome could not be recorded.") from exc


def finish_bulk(path: Path, run_id: str, *, failure_code: str | None = None) -> None:
    """Settle the run and release raw staging data, retaining the ownership link."""
    now = _timestamp()
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            updated = connection.execute(
                "UPDATE runs SET state = ?, updated_at = ?, finished_at = ?, progress_incomplete = ?, failure_reason = ? "
                "WHERE run_id = ? AND mode = 'bulk' AND state IN ('starting', 'running') "
                "AND (? IS NOT NULL OR NOT EXISTS (SELECT 1 FROM run_items WHERE run_id = ? AND save_state = 'pending'))",
                ("failed" if failure_code else "completed", now, now, failure_code is not None,
                 json.dumps({"code": failure_code}) if failure_code else None, run_id, failure_code, run_id),
            )
            if updated.rowcount != 1:
                raise StorageError("Bulk run result could not be recorded.")
            connection.execute(
                "DELETE FROM bulk_staging WHERE staging_id = (SELECT staging_id FROM bulk_runs WHERE run_id = ?)",
                (run_id,),
            )
    except sqlite3.Error as exc:
        raise StorageError("Bulk run result could not be recorded.") from exc
