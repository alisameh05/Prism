"""SQLite admission, status reads and item transactions for bulk runs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import TYPE_CHECKING, NamedTuple, cast
from uuid import uuid4

from backend.storage import OperationConflict, StorageError, connect_database, insert_prediction_records
from core.metrics import classification_metrics

if TYPE_CHECKING:
    from backend.services.bulk_validation import StagedRow
    from backend.services.inference import InferenceResult


DEFAULT_BULK_PAGE_SIZE = 50
_PREDICTION_FIELDS = ("analyzed_at", "class_id", "class_label", "classification", "confidence", "inference_time_ms")
_ITEM_PREDICTION_JOINS = (
    " FROM run_items AS item LEFT JOIN requests AS req ON req.request_id = item.request_id "
    "AND req.run_id = item.run_id AND item.save_state = 'saved' LEFT JOIN bulk_unsaved_predictions AS unsaved "
    "ON unsaved.run_item_id = item.run_item_id AND item.save_state = 'failed' "
)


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


class BulkItemOutcomeUnverified(StorageError):
    """The worker could not confirm the durable outcome of a claimed item."""


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _evaluation_snapshot(
    pairs: list[tuple[str, str]], class_ids_json: str | None, predicted: int, complete: bool,
) -> dict[str, object]:
    reason = None
    if not pairs:
        class_ids = ()
        reason = "no_eligible_predictions"
    elif class_ids_json is not None:
        class_ids = json.loads(class_ids_json)
    else:
        represented = {class_id for pair in pairs for class_id in pair}
        # Legacy runs retain the class IDs, and label maps always put normal first.
        class_ids = sorted(represented, key=lambda class_id: (class_id != "normal", class_id))
        if len(represented - {"normal"}) > 1:
            reason = "class_order_unavailable"
    metrics = classification_metrics(pairs, class_ids)
    ordered_support = metrics.reference_support if reason is None else ()
    return {
        "eligible_for_evaluation": len(pairs),
        "coverage_denominator": predicted,
        "accuracy": metrics.accuracy,
        "macro_f1": metrics.macro_f1,
        "included_class_ids": [class_id for class_id, _ in ordered_support],
        "reference_support": [{"class_id": class_id, "support": support} for class_id, support in ordered_support],
        "complete": complete,
        "unavailable_reason": reason,
    }


def _snapshot(
    connection: sqlite3.Connection, run_id: str, *, page: int = 1, page_size: int = DEFAULT_BULK_PAGE_SIZE,
) -> dict[str, object] | None:
    run = connection.execute(
        "SELECT runs.*, bulk_runs.staging_id, bulk_runs.validation_summary, bulk_run_class_orders.class_ids FROM runs "
        "LEFT JOIN bulk_runs USING (run_id) LEFT JOIN bulk_run_class_orders USING (run_id) "
        "WHERE run_id = ? AND mode = 'bulk'", (run_id,),
    ).fetchone()
    if run is None:
        if connection.execute("SELECT 1 FROM bulk_runs WHERE run_id = ?", (run_id,)).fetchone() is not None:
            raise StorageError("Bulk run could not be loaded.")
        return None
    if run["staging_id"] is None:
        raise StorageError("Bulk run provenance could not be loaded.")
    validation = json.loads(run["validation_summary"])
    matching_count = validation["data_records"]
    item_count = connection.execute("SELECT count(*) FROM run_items WHERE run_id = ?", (run_id,)).fetchone()[0]
    if item_count != matching_count:
        raise StorageError("Bulk run items could not be loaded.")
    total_pages = (matching_count + page_size - 1) // page_size
    items = []
    if page <= total_pages:
        prediction_fields = ", ".join(
            f"COALESCE(req.{field}, unsaved.{field}) AS {field}" for field in _PREDICTION_FIELDS
        )
        items = connection.execute(
            f"SELECT item.*, {prediction_fields}" + _ITEM_PREDICTION_JOINS
            + "WHERE item.run_id = ? ORDER BY item.record_number LIMIT ? OFFSET ?",
            (run_id, page_size, (page - 1) * page_size),
        ).fetchall()
    model = {"model_id": run["model_id"], "model_version": run["model_revision"], "source": run["provider"]}
    rows = []
    for item in items:
        prediction = None
        if item["analyzed_at"] is not None:
            prediction = {**model, **{field: item[field] for field in _PREDICTION_FIELDS}}
        exclusion = None
        if item["validation_state"] == "valid" and not item["evaluation_eligible"]:
            exclusion = "unrecognized_reference_label" if (item["reference_label"] or "").strip() else "absent_reference_label"
        rows.append({
            **{field: item[field] for field in (
                "run_item_id", "record_number", "validation_state", "validation_reason", "inference_state", "save_state",
                "request_id", "alert_id", "reference_label", "reference_class_id",
            )},
            "inference_reason": "prediction_failed" if item["inference_state"] == "failed" else None,
            "save_reason": "storage_failed" if item["save_state"] == "failed" else None,
            "prediction": prediction,
            "evaluation_eligible": bool(item["evaluation_eligible"]),
            "evaluation_exclusion_reason": exclusion,
        })
    verdict_counts = {"normal": 0, "malicious": 0}
    category_counts: dict[str, int] = {}
    predictions = connection.execute(
        "SELECT COALESCE(req.classification, unsaved.classification), COALESCE(req.class_id, unsaved.class_id), "
        "req.request_id IS NOT NULL, CASE WHEN item.validation_state = 'valid' AND item.evaluation_eligible = 1 "
        "THEN item.reference_class_id END"
        + _ITEM_PREDICTION_JOINS
        + "LEFT JOIN alerts AS alert ON alert.alert_id = item.alert_id AND alert.request_id = req.request_id "
        + "WHERE item.run_id = ? AND item.inference_state = 'succeeded' "
        "AND (unsaved.run_item_id IS NOT NULL OR (req.request_id IS NOT NULL "
        "AND CASE WHEN req.classification = 'malicious' THEN alert.alert_id IS NOT NULL ELSE item.alert_id IS NULL END))",
        (run_id,),
    )
    confirmed_saved = 0
    eligible_pairs: list[tuple[str, str]] = []
    for verdict, class_id, saved, reference_class_id in predictions:
        verdict_counts[verdict] += 1
        category_counts[class_id] = category_counts.get(class_id, 0) + 1
        confirmed_saved += saved
        if reference_class_id is not None:
            eligible_pairs.append((reference_class_id, class_id))
    predicted = sum(verdict_counts.values())
    if (confirmed_saved, predicted - confirmed_saved) != (run["saved_count"], run["storage_failed_count"]):
        raise StorageError("Bulk prediction evidence could not be loaded.")
    complete = predicted + run["inference_failed_count"] == validation["usable_records"]
    return {
        **model,
        **{field: run[field] for field in ("run_id", "mode", "bundle_id", "state", "created_at", "updated_at", "finished_at")},
        "input_source": {"staging_id": run["staging_id"], "file_name": validation["file_name"]},
        "validation": validation,
        "counts": {
            "data_records": matching_count,
            "rejected_at_validation": validation["rejected_records"],
            "submitted_for_inference": run["submitted_count"],
            "predicted": predicted,
            "failed_at_inference": run["inference_failed_count"],
            "saved": run["saved_count"],
            "failed_at_save": run["storage_failed_count"],
        },
        "observed": {
            "verdict_counts": verdict_counts,
            "category_counts": category_counts,
            "verdict_denominator": predicted,
            "complete": complete,
        },
        "evaluation": _evaluation_snapshot(eligible_pairs, run["class_ids"], predicted, complete),
        "progress_incomplete": bool(run["progress_incomplete"]),
        "failure_reason": json.loads(run["failure_reason"]) if run["failure_reason"] else None,
        "items": {
            "rows": rows,
            "matching_count": matching_count,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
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
    path: Path, start: BulkStart, stage_identity: BulkStageIdentity, bundle_id: str, class_ids: tuple[str, ...],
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
            connection.execute(
                "INSERT INTO bulk_run_class_orders (run_id, class_ids) VALUES (?, ?)", (run_id, json.dumps(class_ids)),
            )
            connection.executemany(
                "INSERT INTO run_items (run_item_id, run_id, record_number, validation_state, inference_state, "
                "save_state, reference_label, reference_class_id, evaluation_eligible) "
                "VALUES (?, ?, ?, 'valid', 'pending', 'pending', ?, ?, ?)",
                [(str(uuid4()), run_id, row["record_number"], row["reference_label"], row.get("mapped_reference_class_id"),
                  row.get("eval_eligible", False)) for row in payload["rows"]],
            )
            rejected_labels = payload.get("rejected_reference_labels", {})
            connection.executemany(
                "INSERT INTO run_items (run_item_id, run_id, record_number, validation_state, validation_reason, "
                "inference_state, save_state, reference_label) VALUES (?, ?, ?, 'rejected', ?, 'skipped', 'not_applicable', ?)",
                [(str(uuid4()), run_id, row["record_number"], row["reason"], rejected_labels.get(str(row["record_number"])))
                 for row in payload["validation"]["rejections"]],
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


def get_bulk_snapshot(
    path: Path, run_id: str, *, page: int = 1, page_size: int = DEFAULT_BULK_PAGE_SIZE,
) -> dict[str, object] | None:
    try:
        with connect_database(path, read_only=True) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN")
            return _snapshot(connection, run_id, page=page, page_size=page_size)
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
                "WHERE run_id = ? AND mode = 'bulk' AND state IN ('starting', 'running') "
                "AND submitted_count = saved_count + failed_count "
                "AND ? = (SELECT min(record_number) FROM run_items WHERE run_id = ? AND inference_state = 'pending')",
                (_timestamp(), run_id, record_number, run_id),
            )
            if updated.rowcount != 1:
                raise StorageError("Bulk item claim could not be recorded.")
    except sqlite3.Error as exc:
        raise StorageError("Bulk item claim could not be recorded.") from exc


class _ItemOutcome(NamedTuple):
    inference_state: str
    save_state: str
    request_id: str | None = None
    alert_id: str | None = None


def _verify_prediction_model(connection: sqlite3.Connection, run_id: str, prediction: InferenceResult) -> None:
    run = connection.execute(
        "SELECT model_id, model_revision, provider FROM runs WHERE run_id = ? AND mode = 'bulk'", (run_id,),
    ).fetchone()
    if run != (prediction.model_id, prediction.model_version, prediction.source):
        raise StorageError("Bulk prediction does not match the admitted model.")


def _settle_item(
    connection: sqlite3.Connection, run_id: str, record_number: int, outcome: _ItemOutcome, now: str,
) -> None:
    links = ", request_id = :request_id, alert_id = :alert_id" if outcome.save_state == "saved" else ""
    item = connection.execute(
        f"UPDATE run_items SET inference_state = :inference_state, save_state = :save_state{links} "
        "WHERE run_id = :run_id AND record_number = :record_number AND inference_state = 'pending' AND save_state = 'pending' "
        "AND request_id IS NULL AND alert_id IS NULL",
        {**outcome._asdict(), "run_id": run_id, "record_number": record_number},
    )
    inference_failed = outcome.inference_state == "failed"
    save_failed = outcome.save_state == "failed"
    run = connection.execute(
        "UPDATE runs SET saved_count = saved_count + ?, failed_count = failed_count + ?, "
        "inference_failed_count = inference_failed_count + ?, storage_failed_count = storage_failed_count + ?, "
        "updated_at = ? WHERE run_id = ? AND mode = 'bulk' AND state = 'running' "
        "AND submitted_count = saved_count + failed_count + 1",
        (outcome.save_state == "saved", inference_failed or save_failed, inference_failed, save_failed, now, run_id),
    )
    if item.rowcount != 1 or run.rowcount != 1:
        raise StorageError("Bulk item outcome could not be recorded.")


def record_bulk_inference_failure(path: Path, run_id: str, record_number: int) -> None:
    outcome = _ItemOutcome("failed", "not_applicable")
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            _settle_item(connection, run_id, record_number, outcome, _timestamp())
    except (sqlite3.Error, StorageError) as exc:
        if _read_item_outcome(path, run_id, record_number) != outcome:
            raise BulkItemOutcomeUnverified("Bulk inference failure could not be confirmed.") from exc


def _record_unsaved_prediction(
    path: Path, run_id: str, record_number: int, prediction: InferenceResult, analyzed_at: str,
) -> None:
    outcome = _ItemOutcome("succeeded", "failed")
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            _verify_prediction_model(connection, run_id, prediction)
            recorded = connection.execute(
                "INSERT INTO bulk_unsaved_predictions (run_item_id, analyzed_at, classification, class_id, "
                "class_label, confidence, inference_time_ms) "
                "SELECT run_item_id, ?, ?, ?, ?, ?, ? FROM run_items WHERE run_id = ? AND record_number = ?",
                (analyzed_at, prediction.classification, prediction.class_id, prediction.class_label,
                 prediction.confidence, prediction.inference_time_ms, run_id, record_number),
            )
            if recorded.rowcount != 1:
                raise StorageError("Bulk unsaved prediction could not be recorded.")
            _settle_item(connection, run_id, record_number, outcome, analyzed_at)
    except (sqlite3.Error, StorageError) as exc:
        if _read_item_outcome(path, run_id, record_number) != outcome:
            raise BulkItemOutcomeUnverified("Bulk unsaved prediction could not be confirmed.") from exc


def _read_item_outcome(path: Path, run_id: str, record_number: int) -> _ItemOutcome | None:
    try:
        with connect_database(path, read_only=True) as connection:
            row = connection.execute(
                "SELECT inference_state, save_state, request_id, alert_id FROM run_items "
                "WHERE run_id = ? AND record_number = ?", (run_id, record_number),
            ).fetchone()
    except (sqlite3.Error, StorageError) as exc:
        raise BulkItemOutcomeUnverified("Bulk item outcome could not be verified.") from exc
    return _ItemOutcome(*row) if row is not None else None


def save_bulk_item(path: Path, run_id: str, row: StagedRow, prediction: InferenceResult, parsed_metadata: str) -> None:
    """Persist immutable evidence, its optional alert and saved progress in one transaction."""
    request_id = str(uuid4())
    alert_id = str(uuid4()) if prediction.classification == "malicious" else None
    saved = _ItemOutcome("succeeded", "saved", request_id, alert_id)
    record_number = row["record_number"]
    now = _timestamp()
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            _verify_prediction_model(connection, run_id, prediction)
            insert_prediction_records(
                connection, request_id=request_id, alert_id=alert_id, analyzed_at=now,
                model_id=prediction.model_id, model_revision=prediction.model_version, provider=prediction.source,
                classification=prediction.classification, class_id=prediction.class_id, class_label=prediction.class_label,
                confidence=prediction.confidence, inference_time_ms=prediction.inference_time_ms,
                request_text=row["request_text"], parsed_metadata=parsed_metadata, mode="bulk", run_id=run_id,
                reference_label=row["reference_label"],
            )
            _settle_item(connection, run_id, record_number, saved, now)
    except (sqlite3.Error, StorageError) as exc:
        # The request and alert commit with the item. A fresh read of the still-pending item proves rollback.
        outcome = _read_item_outcome(path, run_id, record_number)
        if outcome == saved:
            return
        if outcome != _ItemOutcome("pending", "pending"):
            raise BulkItemOutcomeUnverified("Bulk save outcome could not be verified.") from exc
        _record_unsaved_prediction(path, run_id, record_number, prediction, now)


def finish_bulk(
    path: Path, run_id: str, *, failure_code: str | None = None, item_outcome_unverified: bool = False,
) -> None:
    """Settle the run and release raw staging data, retaining the ownership link."""
    now = _timestamp()
    failure_reason = json.dumps({"code": failure_code}) if failure_code is not None else None
    has_pending = "EXISTS (SELECT 1 FROM run_items WHERE run_id = runs.run_id AND save_state = 'pending')"
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            updated = connection.execute(
                "UPDATE runs SET state = CASE WHEN ? IS NOT NULL OR saved_count + storage_failed_count = 0 "
                "THEN 'failed' ELSE 'completed' END, updated_at = ?, finished_at = ?, "
                f"progress_incomplete = (? OR {has_pending}), "
                "failure_reason = coalesce(?, CASE WHEN saved_count + storage_failed_count = 0 THEN ? END) "
                "WHERE run_id = ? AND mode = 'bulk' AND state IN ('starting', 'running') "
                f"AND (? IS NOT NULL OR NOT {has_pending})",
                (failure_code, now, now, item_outcome_unverified, failure_reason,
                 json.dumps({"code": "PREDICTION_FAILED"}), run_id, failure_code),
            )
            if updated.rowcount != 1:
                raise StorageError("Bulk run result could not be recorded.")
            connection.execute(
                "DELETE FROM bulk_staging WHERE staging_id = (SELECT staging_id FROM bulk_runs WHERE run_id = ?)",
                (run_id,),
            )
    except sqlite3.Error as exc:
        raise StorageError("Bulk run result could not be recorded.") from exc
