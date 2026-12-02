"""Durable SQLite schema and managed application connections."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from typing import Literal, NamedTuple
from uuid import uuid4

from core.contracts import MODEL_NAMES


SCHEMA_VERSION = 8
TERMINAL_RUN_STATES = ("stopped", "completed", "interrupted", "failed")
_NONTERMINAL_RUN = f"state NOT IN ({', '.join('?' for _ in TERMINAL_RUN_STATES)})"
_UNSETTLED_RUN_ITEMS = (
    "(EXISTS (SELECT 1 FROM run_items AS item WHERE item.run_id = runs.run_id AND item.save_state = 'pending') "
    "OR (runs.mode = 'simulation' AND runs.submitted_count > runs.saved_count + runs.failed_count))"
)


class StorageError(RuntimeError):
    """A database operation failed without exposing SQLite diagnostics."""


class PredictionSaveError(StorageError):
    """A prediction save failed with a known or uncertain transaction outcome."""

    def __init__(self, save_status: str) -> None:
        super().__init__("Prediction save outcome could not be confirmed.")
        self.save_status = save_status


class OperationConflict(RuntimeError):
    """A tracked key is already bound to another input or active attempt."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class ManagedConnection(sqlite3.Connection):
    """Commit or roll back and release the file handle when used as a context."""

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL CHECK (mode IN ('simulation', 'bulk')),
    input_source TEXT NOT NULL,
    model_id TEXT NOT NULL CHECK (model_id IN ('logistic_regression', 'decision_tree', 'ann')),
    model_revision TEXT NOT NULL,
    provider TEXT NOT NULL CHECK (provider IN ('trained', 'mock')),
    bundle_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN (
        'starting', 'running', 'pausing', 'paused', 'stopping', 'stopped',
        'completed', 'interrupted', 'failed'
    )),
    submitted_count INTEGER NOT NULL DEFAULT 0 CHECK (submitted_count >= 0),
    saved_count INTEGER NOT NULL DEFAULT 0 CHECK (saved_count >= 0),
    failed_count INTEGER NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT,
    effective_rate REAL CHECK (effective_rate IS NULL OR effective_rate >= 0),
    failure_reason TEXT,
    dataset_revision TEXT,
    split_designation TEXT,
    split_id TEXT,
    sample_count INTEGER NOT NULL DEFAULT 0 CHECK (sample_count >= 0),
    inference_failed_count INTEGER NOT NULL DEFAULT 0 CHECK (inference_failed_count >= 0),
    storage_failed_count INTEGER NOT NULL DEFAULT 0 CHECK (storage_failed_count >= 0),
    progress_incomplete INTEGER NOT NULL DEFAULT 0 CHECK (progress_incomplete IN (0, 1))
);

CREATE TRIGGER IF NOT EXISTS runs_keep_bound_identity_immutable
BEFORE UPDATE OF mode, input_source, model_id, model_revision, provider, bundle_id ON runs
BEGIN
    SELECT RAISE(ABORT, 'run provenance and model identity are immutable');
END;

CREATE TABLE IF NOT EXISTS requests (
    commit_cursor INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL UNIQUE,
    analyzed_at TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('manual', 'simulation', 'bulk')),
    model_id TEXT NOT NULL CHECK (model_id IN ('logistic_regression', 'decision_tree', 'ann')),
    model_revision TEXT NOT NULL,
    provider TEXT NOT NULL CHECK (provider IN ('trained', 'mock')),
    classification TEXT NOT NULL CHECK (classification IN ('normal', 'malicious')),
    class_id TEXT NOT NULL,
    class_label TEXT,
    confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    inference_time_ms REAL NOT NULL CHECK (inference_time_ms >= 0),
    request_text TEXT NOT NULL,
    parsed_metadata TEXT,
    reference_label TEXT,
    run_id TEXT REFERENCES runs(run_id) ON DELETE RESTRICT,
    model_name TEXT,
    UNIQUE (request_id, run_id)
);

CREATE TRIGGER IF NOT EXISTS requests_are_immutable
BEFORE UPDATE ON requests
BEGIN
    SELECT RAISE(ABORT, 'saved request records are immutable');
END;

CREATE TABLE IF NOT EXISTS alerts (
    alert_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    analyzed_at TEXT NOT NULL,
    category TEXT NOT NULL,
    endpoint TEXT,
    confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    model_id TEXT NOT NULL CHECK (model_id IN ('logistic_regression', 'decision_tree', 'ann')),
    model_revision TEXT NOT NULL,
    provider TEXT NOT NULL CHECK (provider IN ('trained', 'mock')),
    mode TEXT NOT NULL CHECK (mode IN ('manual', 'simulation', 'bulk')),
    run_id TEXT,
    FOREIGN KEY (request_id) REFERENCES requests(request_id) ON DELETE CASCADE,
    FOREIGN KEY (request_id, run_id) REFERENCES requests(request_id, run_id) ON DELETE CASCADE,
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE RESTRICT
);

CREATE TRIGGER IF NOT EXISTS alerts_match_malicious_request_insert
BEFORE INSERT ON alerts
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM requests AS request
        WHERE request.request_id = NEW.request_id
          AND request.classification = 'malicious'
          AND request.analyzed_at = NEW.analyzed_at
          AND request.class_id = NEW.category
          AND json_extract(request.parsed_metadata, '$.endpoint') IS NEW.endpoint
          AND request.model_id = NEW.model_id
          AND request.model_revision = NEW.model_revision
          AND request.provider = NEW.provider
          AND request.mode = NEW.mode
          AND request.confidence = NEW.confidence
          AND request.run_id IS NEW.run_id
    ) THEN RAISE(ABORT, 'alert must match a malicious request') END;
END;

CREATE TRIGGER IF NOT EXISTS alerts_match_malicious_request_update
BEFORE UPDATE OF request_id, analyzed_at, category, confidence, model_id, model_revision, provider, mode, run_id ON alerts
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM requests AS request
        WHERE request.request_id = NEW.request_id
          AND request.classification = 'malicious'
          AND request.analyzed_at = NEW.analyzed_at
          AND request.class_id = NEW.category
          AND json_extract(request.parsed_metadata, '$.endpoint') IS NEW.endpoint
          AND request.model_id = NEW.model_id
          AND request.model_revision = NEW.model_revision
          AND request.provider = NEW.provider
          AND request.mode = NEW.mode
          AND request.confidence = NEW.confidence
          AND request.run_id IS NEW.run_id
    ) THEN RAISE(ABORT, 'alert must match a malicious request') END;
END;

CREATE TABLE IF NOT EXISTS operation_keys (
    operation_key TEXT PRIMARY KEY,
    kind TEXT NOT NULL DEFAULT 'run' CHECK (kind IN ('prediction', 'run')),
    input_identity TEXT NOT NULL,
    expected_model_id TEXT NOT NULL CHECK (expected_model_id IN ('logistic_regression', 'decision_tree', 'ann')),
    expected_model_revision TEXT NOT NULL,
    expected_provider TEXT NOT NULL CHECK (expected_provider IN ('trained', 'mock')),
    state TEXT NOT NULL CHECK (state IN (
        'active', 'uncertain', 'uncommitted', 'committed', 'interrupted'
    )),
    request_id TEXT REFERENCES requests(request_id) ON DELETE SET NULL,
    alert_id TEXT REFERENCES alerts(alert_id) ON DELETE SET NULL,
    run_id TEXT REFERENCES runs(run_id) ON DELETE RESTRICT,
    receipt_data TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS operation_keys_keep_bound_identity_immutable
BEFORE UPDATE OF operation_key, input_identity, expected_model_id, expected_model_revision, expected_provider ON operation_keys
BEGIN
    SELECT RAISE(ABORT, 'operation key identity is immutable');
END;

CREATE TRIGGER IF NOT EXISTS operation_keys_keep_bulk_run_link_immutable
BEFORE UPDATE OF kind, run_id ON operation_keys
WHEN (NEW.kind IS NOT OLD.kind OR NEW.run_id IS NOT OLD.run_id) AND EXISTS (
    SELECT 1 FROM runs WHERE mode = 'bulk' AND run_id IN (OLD.run_id, NEW.run_id)
)
BEGIN
    SELECT RAISE(ABORT, 'bulk operation kind and run link are immutable');
END;

CREATE TRIGGER IF NOT EXISTS operation_keys_match_result_insert
BEFORE INSERT ON operation_keys
BEGIN
    SELECT CASE WHEN NEW.kind = 'prediction' AND NEW.run_id IS NOT NULL
        THEN RAISE(ABORT, 'prediction operation cannot reference a run') END;
    SELECT CASE WHEN NEW.request_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM requests AS request
        WHERE request.request_id = NEW.request_id
          AND request.run_id IS NEW.run_id
          AND request.model_id = NEW.expected_model_id
          AND request.model_revision = NEW.expected_model_revision
          AND request.provider = NEW.expected_provider
    ) THEN RAISE(ABORT, 'operation request must match its run') END;
    SELECT CASE WHEN NEW.run_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM runs AS run
        WHERE run.run_id = NEW.run_id
          AND run.model_revision = NEW.expected_model_revision
          AND run.model_id = NEW.expected_model_id
          AND run.provider = NEW.expected_provider
    ) THEN RAISE(ABORT, 'operation run must match its expected model') END;
    SELECT CASE WHEN NEW.alert_id IS NOT NULL AND (
        NEW.request_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM alerts AS alert
            WHERE alert.alert_id = NEW.alert_id
              AND alert.request_id = NEW.request_id
              AND alert.run_id IS NEW.run_id
        )
    ) THEN RAISE(ABORT, 'operation alert must match its request and run') END;
END;

CREATE TRIGGER IF NOT EXISTS operation_keys_match_result_update
BEFORE UPDATE OF request_id, alert_id, run_id ON operation_keys
BEGIN
    SELECT CASE WHEN NEW.kind = 'prediction' AND NEW.run_id IS NOT NULL
        THEN RAISE(ABORT, 'prediction operation cannot reference a run') END;
    SELECT CASE WHEN NEW.request_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM requests AS request
        WHERE request.request_id = NEW.request_id
          AND request.run_id IS NEW.run_id
          AND request.model_id = NEW.expected_model_id
          AND request.model_revision = NEW.expected_model_revision
          AND request.provider = NEW.expected_provider
    ) THEN RAISE(ABORT, 'operation request must match its run') END;
    SELECT CASE WHEN NEW.run_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM runs AS run
        WHERE run.run_id = NEW.run_id
          AND run.model_revision = NEW.expected_model_revision
          AND run.model_id = NEW.expected_model_id
          AND run.provider = NEW.expected_provider
    ) THEN RAISE(ABORT, 'operation run must match its expected model') END;
    SELECT CASE WHEN NEW.alert_id IS NOT NULL AND (
        NEW.request_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM alerts AS alert
            WHERE alert.alert_id = NEW.alert_id
              AND alert.request_id = NEW.request_id
              AND alert.run_id IS NEW.run_id
        )
    ) THEN RAISE(ABORT, 'operation alert must match its request and run') END;
END;

CREATE TABLE IF NOT EXISTS bulk_staging (
    staging_id TEXT PRIMARY KEY,
    input_identity TEXT NOT NULL,
    staged_data TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS bulk_staging_keep_payload_immutable
BEFORE UPDATE OF staging_id, input_identity, staged_data, created_at, expires_at ON bulk_staging
BEGIN
    SELECT RAISE(ABORT, 'bulk staging payload is immutable');
END;

CREATE TABLE IF NOT EXISTS bulk_runs (
    run_id TEXT PRIMARY KEY REFERENCES runs(run_id) ON DELETE RESTRICT,
    staging_id TEXT NOT NULL UNIQUE,
    input_identity TEXT NOT NULL,
    validation_summary TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS bulk_runs_keep_provenance_immutable
BEFORE UPDATE ON bulk_runs
BEGIN
    SELECT RAISE(ABORT, 'bulk run provenance is immutable');
END;

CREATE TABLE IF NOT EXISTS bulk_run_class_orders (
    run_id TEXT PRIMARY KEY REFERENCES bulk_runs(run_id) ON DELETE CASCADE,
    class_ids TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS bulk_run_class_orders_keep_order_immutable
BEFORE UPDATE ON bulk_run_class_orders
BEGIN
    SELECT RAISE(ABORT, 'bulk run class order is immutable');
END;

CREATE TABLE IF NOT EXISTS run_items (
    run_item_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    record_number INTEGER NOT NULL CHECK (record_number >= 1),
    validation_state TEXT NOT NULL CHECK (validation_state IN ('pending', 'valid', 'rejected')),
    validation_reason TEXT,
    inference_state TEXT NOT NULL CHECK (inference_state IN ('pending', 'succeeded', 'failed', 'skipped')),
    save_state TEXT NOT NULL CHECK (save_state IN ('pending', 'saved', 'failed', 'not_applicable')),
    reference_label TEXT,
    reference_class_id TEXT,
    evaluation_eligible INTEGER CHECK (evaluation_eligible IS NULL OR evaluation_eligible IN (0, 1)),
    request_id TEXT REFERENCES requests(request_id) ON DELETE SET NULL,
    alert_id TEXT REFERENCES alerts(alert_id) ON DELETE SET NULL,
    UNIQUE (run_id, record_number)
);

CREATE TABLE IF NOT EXISTS bulk_unsaved_predictions (
    run_item_id TEXT PRIMARY KEY REFERENCES run_items(run_item_id) ON DELETE CASCADE,
    analyzed_at TEXT NOT NULL,
    classification TEXT NOT NULL CHECK (classification IN ('normal', 'malicious')),
    class_id TEXT NOT NULL,
    class_label TEXT NOT NULL,
    confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    inference_time_ms REAL NOT NULL CHECK (inference_time_ms >= 0)
);

CREATE TRIGGER IF NOT EXISTS run_items_match_saved_results_insert
BEFORE INSERT ON run_items
BEGIN
    SELECT CASE WHEN NEW.request_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM requests AS request
        WHERE request.request_id = NEW.request_id AND request.run_id = NEW.run_id
    ) THEN RAISE(ABORT, 'run item request must belong to its run') END;
    SELECT CASE WHEN NEW.alert_id IS NOT NULL AND (
        NEW.request_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM alerts AS alert
            WHERE alert.alert_id = NEW.alert_id
              AND alert.request_id = NEW.request_id
              AND alert.run_id = NEW.run_id
        )
    ) THEN RAISE(ABORT, 'run item alert must match its request and run') END;
    SELECT CASE WHEN NEW.request_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM requests AS request
        WHERE request.request_id = NEW.request_id AND request.classification = 'malicious'
    ) AND NOT EXISTS (
        SELECT 1 FROM alerts AS alert
        WHERE alert.request_id = NEW.request_id AND alert.alert_id = NEW.alert_id
    ) THEN RAISE(ABORT, 'saved malicious request must include its alert') END;
END;

CREATE TRIGGER IF NOT EXISTS run_items_match_saved_results_update
BEFORE UPDATE OF run_id, request_id, alert_id ON run_items
BEGIN
    SELECT CASE WHEN NEW.request_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM requests AS request
        WHERE request.request_id = NEW.request_id AND request.run_id = NEW.run_id
    ) THEN RAISE(ABORT, 'run item request must belong to its run') END;
    SELECT CASE WHEN NEW.alert_id IS NOT NULL AND (
        NEW.request_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM alerts AS alert
            WHERE alert.alert_id = NEW.alert_id
              AND alert.request_id = NEW.request_id
              AND alert.run_id = NEW.run_id
        )
    ) THEN RAISE(ABORT, 'run item alert must match its request and run') END;
    SELECT CASE WHEN NEW.request_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM requests AS request
        WHERE request.request_id = NEW.request_id AND request.classification = 'malicious'
    ) AND NOT EXISTS (
        SELECT 1 FROM alerts AS alert
        WHERE alert.request_id = NEW.request_id AND alert.alert_id = NEW.alert_id
    ) THEN RAISE(ABORT, 'saved malicious request must include its alert') END;
END;

CREATE INDEX IF NOT EXISTS requests_time_commit_idx ON requests(analyzed_at DESC, commit_cursor DESC);
CREATE INDEX IF NOT EXISTS requests_mode_model_class_idx ON requests(mode, model_id, classification, class_label);
CREATE INDEX IF NOT EXISTS requests_run_commit_idx ON requests(run_id, commit_cursor DESC);
DROP INDEX IF EXISTS requests_analyzed_at_idx;
DROP INDEX IF EXISTS requests_run_cursor_idx;
CREATE INDEX IF NOT EXISTS alerts_analyzed_at_idx ON alerts(analyzed_at);
CREATE INDEX IF NOT EXISTS alerts_time_category_endpoint_idx ON alerts(analyzed_at DESC, category, endpoint);
CREATE INDEX IF NOT EXISTS run_items_run_record_idx ON run_items(run_id, record_number);
"""


def _open_connection(path: Path, *, read_only: bool = False) -> sqlite3.Connection:
    try:
        database = f"{path.absolute().as_uri()}?mode=ro" if read_only else path
        connection = sqlite3.connect(database, uri=read_only, timeout=5.0, factory=ManagedConnection)
        _enable_and_verify_pragmas(connection, read_only=read_only)
        return connection
    except sqlite3.Error as exc:
        raise StorageError("Database connection failed.") from exc


def _enable_and_verify_pragmas(connection: sqlite3.Connection, *, read_only: bool = False) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
        connection.close()
        raise StorageError("Database foreign-key enforcement is unavailable.")
    mode = connection.execute("PRAGMA journal_mode" if read_only else "PRAGMA journal_mode = WAL").fetchone()[0]
    if str(mode).lower() != "wal":
        connection.close()
        raise StorageError("Database write-ahead logging is unavailable.")


def connect_database(path: Path, *, read_only: bool = False) -> sqlite3.Connection:
    """Open the configured database with verified foreign keys and WAL."""

    return _open_connection(Path(path), read_only=read_only)


def create_bulk_stage(path: Path, *, input_identity: str, staged_data: dict[str, object]) -> str:
    """Prune expired stages and insert the validated input in one transaction."""
    staging_id = str(uuid4())
    payload = json.dumps(staged_data, ensure_ascii=False, separators=(",", ":"))
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            now = datetime.now(timezone.utc)
            created_at = now.isoformat(timespec="milliseconds").replace("+00:00", "Z")
            expires_at = (now + timedelta(minutes=30)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            connection.execute(
                "DELETE FROM bulk_staging WHERE expires_at <= ? AND staging_id NOT IN "
                "(SELECT staging_id FROM bulk_runs)", (created_at,),
            )
            connection.execute(
                "INSERT INTO bulk_staging (staging_id, input_identity, staged_data, created_at, expires_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (staging_id, input_identity, payload, created_at, expires_at),
            )
    except sqlite3.Error as exc:
        raise StorageError("Bulk validation stage could not be committed.") from exc
    return staging_id


def _operation_from_row(row: sqlite3.Row | tuple | None) -> dict[str, object] | None:
    if row is None:
        return None
    operation_key, kind, state, request_id, alert_id, receipt_data, run_mode, run_id, has_matching_input = row
    if run_mode is None and (run_id is not None or (kind == "run" and state == "committed" and receipt_data is None)):
        raise StorageError("Linked operation run could not be loaded.")
    wire_state = "failed_uncommitted" if state == "uncommitted" else state
    if run_mode == "bulk" or has_matching_input is not None:
        if run_mode != "bulk" or kind != "run" or not has_matching_input:
            raise StorageError("Bulk Start binding could not be loaded.")
        return {
            "operation_key": operation_key,
            "kind": "bulk_start",
            "state": wire_state,
            "retry_eligible": False,
            "result": {"run_id": run_id} if state == "committed" else None,
        }
    return {
        "operation_key": operation_key,
        "kind": kind,
        "state": wire_state,
        "retry_eligible": (
            state in ("interrupted", "uncommitted")
            and request_id is None and alert_id is None and receipt_data is None
        ),
        "result": json.loads(receipt_data) if state == "committed" and receipt_data else None,
    }


def get_operation(path: Path, operation_key: str) -> dict[str, object] | None:
    """Read a receipt or the link to a bulk snapshot without changing storage state."""

    try:
        with connect_database(path, read_only=True) as connection:
            row = connection.execute(
                "SELECT op.operation_key, op.kind, op.state, op.request_id, op.alert_id, op.receipt_data, "
                "runs.mode, op.run_id, op.input_identity = bulk_runs.input_identity "
                "FROM operation_keys AS op LEFT JOIN runs ON runs.run_id = op.run_id "
                "LEFT JOIN bulk_runs ON bulk_runs.run_id = op.run_id WHERE op.operation_key = ?", (operation_key,),
            ).fetchone()
        return _operation_from_row(row)
    except (sqlite3.Error, ValueError, TypeError) as exc:
        raise StorageError("Operation lookup failed.") from exc


def _existing_operation(
    connection: sqlite3.Connection,
    operation_key: str,
    *,
    kind: str,
    input_identity: str,
    model_id: str,
    model_revision: str,
    provider: str,
) -> dict[str, object] | None:
    row = connection.execute(
        "SELECT kind, input_identity, expected_model_id, expected_model_revision, "
        "expected_provider, state, receipt_data, request_id, alert_id "
        "FROM operation_keys WHERE operation_key = ?",
        (operation_key,),
    ).fetchone()
    if row is None:
        return None
    if row[:5] != (kind, input_identity, model_id, model_revision, provider):
        raise OperationConflict("OPERATION_KEY_CONFLICT")
    if row[5] == "committed":
        return json.loads(row[6])
    if row[5] == "active":
        raise OperationConflict("OPERATION_IN_PROGRESS")
    if row[5] in ("interrupted", "uncommitted"):
        if row[6] is not None or row[7] is not None or row[8] is not None:
            raise OperationConflict("OPERATION_IN_PROGRESS")
        return None
    raise OperationConflict("OPERATION_IN_PROGRESS")


def resolve_prediction_operation(
    path: Path,
    *,
    operation_key: str,
    input_identity: str,
    model_id: str,
    model_revision: str,
    provider: str,
) -> dict[str, object] | None:
    """Resolve a known prediction key before callers inspect current readiness."""

    try:
        with connect_database(path) as connection:
            return _existing_operation(
                connection, operation_key, kind="prediction", input_identity=input_identity,
                model_id=model_id, model_revision=model_revision, provider=provider,
            )
    except OperationConflict:
        raise
    except (sqlite3.Error, ValueError, TypeError) as exc:
        raise StorageError("Operation lookup failed.") from exc


def reserve_operation(
    path: Path,
    *,
    operation_key: str,
    input_identity: str,
    model_id: str,
    model_revision: str,
    provider: str,
    created_at: str,
) -> dict[str, object] | None:
    """Durably reserve a prediction key or resolve its original committed result."""

    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT kind, input_identity, expected_model_id, expected_model_revision, "
                "expected_provider, state, receipt_data, request_id, alert_id "
                "FROM operation_keys WHERE operation_key = ?",
                (operation_key,),
            ).fetchone()
            if row is not None:
                if row[:5] != ("prediction", input_identity, model_id, model_revision, provider):
                    raise OperationConflict("OPERATION_KEY_CONFLICT")
                if row[5] == "committed":
                    connection.commit()
                    return json.loads(row[6])
                if row[5] == "active":
                    raise OperationConflict("OPERATION_IN_PROGRESS")
                if row[5] not in ("interrupted", "uncommitted"):
                    raise OperationConflict("OPERATION_IN_PROGRESS")
                if row[6] is not None or row[7] is not None or row[8] is not None:
                    raise OperationConflict("OPERATION_IN_PROGRESS")
                cursor = connection.execute(
                    "UPDATE operation_keys SET state = 'active', updated_at = ? "
                    "WHERE operation_key = ? AND state IN ('interrupted', 'uncommitted')",
                    (created_at, operation_key),
                )
                if cursor.rowcount != 1:
                    raise StorageError("Retry reservation could not be confirmed.")
            else:
                connection.execute(
                    "INSERT INTO operation_keys (operation_key, kind, input_identity, expected_model_id, "
                    "expected_model_revision, expected_provider, state, created_at, updated_at) "
                    "VALUES (?, 'prediction', ?, ?, ?, ?, 'active', ?, ?)",
                    (operation_key, input_identity, model_id, model_revision, provider, created_at, created_at),
                )
            state = connection.execute(
                "SELECT state FROM operation_keys WHERE operation_key = ?", (operation_key,),
            ).fetchone()
            if state is None or state[0] != "active":
                raise StorageError("Prediction operation is not active.")
            connection.commit()
        return None
    except OperationConflict:
        raise
    except (sqlite3.Error, ValueError, TypeError) as exc:
        raise StorageError("Operation reservation failed.") from exc


def mark_operation_uncommitted(path: Path, operation_key: str, updated_at: str) -> None:
    """Mark an active operation retryable only after its empty outcome is durable."""

    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "UPDATE operation_keys SET state = 'uncommitted', updated_at = ? "
                "WHERE operation_key = ? AND kind = 'prediction' AND state = 'active' "
                "AND request_id IS NULL AND alert_id IS NULL AND receipt_data IS NULL",
                (updated_at, operation_key),
            )
            if cursor.rowcount != 1:
                raise StorageError("Operation outcome could not be confirmed.")
            connection.commit()
    except (sqlite3.Error, StorageError) as exc:
        try:
            operation = get_operation(path, operation_key)
        except StorageError:
            operation = None
        if operation is not None and operation["state"] == "failed_uncommitted" and operation["retry_eligible"]:
            return
        raise StorageError("Operation update failed.") from exc

    try:
        operation = get_operation(path, operation_key)
    except StorageError as exc:
        raise StorageError("Operation update could not be verified.") from exc
    if operation is None or operation["state"] != "failed_uncommitted" or not operation["retry_eligible"]:
        raise StorageError("Operation update could not be verified.")


def mark_operation_uncertain(path: Path, operation_key: str, updated_at: str) -> None:
    """Keep an attempt explicitly blocked when its retryable transition is unverified."""

    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "UPDATE operation_keys SET state = 'uncertain', updated_at = ? "
                "WHERE operation_key = ? AND kind = 'prediction' AND state = 'active' "
                "AND request_id IS NULL AND alert_id IS NULL AND receipt_data IS NULL",
                (updated_at, operation_key),
            )
            if cursor.rowcount != 1:
                raise StorageError("Operation uncertainty could not be confirmed.")
            connection.commit()
    except (sqlite3.Error, StorageError) as exc:
        try:
            operation = get_operation(path, operation_key)
        except StorageError:
            operation = None
        if operation is not None and operation["state"] == "uncertain" and not operation["retry_eligible"]:
            return
        raise StorageError("Operation uncertainty could not be stored.") from exc

    try:
        operation = get_operation(path, operation_key)
    except StorageError as exc:
        raise StorageError("Operation uncertainty could not be verified.") from exc
    if operation is None or operation["state"] != "uncertain" or operation["retry_eligible"]:
        raise StorageError("Operation uncertainty could not be verified.")


def save_tracked_prediction(
    path: Path,
    *,
    operation_key: str,
    response: dict[str, object],
    analyzed_at: str,
    model_id: str,
    model_revision: str,
    provider: str,
    classification: str,
    class_id: str,
    class_label: str,
    confidence: float,
    inference_time_ms: float,
    request_text: str,
    parsed_metadata: str,
) -> dict[str, str | None]:
    """Commit the request, alert, original response and operation IDs atomically."""

    request_id = str(uuid4())
    alert_id = str(uuid4()) if classification == "malicious" else None
    serialized_response = json.dumps(response, ensure_ascii=False, separators=(",", ":"))
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT state FROM operation_keys WHERE operation_key = ? AND kind = 'prediction'",
                (operation_key,),
            ).fetchone()
            if row is None or row[0] != "active":
                raise StorageError("Reserved prediction operation is unavailable.")
            insert_prediction_records(
                connection, request_id=request_id, alert_id=alert_id, analyzed_at=analyzed_at,
                model_id=model_id, model_revision=model_revision, provider=provider,
                classification=classification, class_id=class_id, class_label=class_label,
                confidence=confidence, inference_time_ms=inference_time_ms,
                request_text=request_text, parsed_metadata=parsed_metadata,
            )
            receipt = response["save_receipt"]
            if not isinstance(receipt, dict):
                raise StorageError("Prediction receipt is invalid.")
            receipt.update({"save_status": "saved", "request_id": request_id,
                            "alert_id": alert_id, "operation_key": operation_key})
            serialized_response = json.dumps(response, ensure_ascii=False, separators=(",", ":"))
            connection.execute(
                "UPDATE operation_keys SET state = 'committed', request_id = ?, alert_id = ?, "
                "receipt_data = ?, updated_at = ? WHERE operation_key = ? AND state = 'active'",
                (request_id, alert_id, serialized_response, analyzed_at, operation_key),
            )
            connection.commit()
        return {"request_id": request_id, "alert_id": alert_id}
    except StorageError:
        raise
    except sqlite3.Error as exc:
        raise StorageError("Tracked prediction save failed.") from exc


def insert_prediction_records(
    connection: sqlite3.Connection,
    *,
    request_id: str,
    alert_id: str | None,
    analyzed_at: str,
    model_id: str,
    model_revision: str,
    provider: str,
    classification: str,
    class_id: str,
    class_label: str | None,
    confidence: float,
    inference_time_ms: float,
    request_text: str,
    parsed_metadata: str,
    mode: Literal["manual", "simulation", "bulk"] = "manual",
    run_id: str | None = None,
    reference_label: str | None = None,
) -> None:
    connection.execute(
        "INSERT INTO requests (request_id, analyzed_at, mode, model_id, model_revision, provider, "
        "classification, class_id, class_label, confidence, inference_time_ms, request_text, "
        "parsed_metadata, reference_label, run_id, model_name) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (request_id, analyzed_at, mode, model_id, model_revision, provider, classification, class_id,
         class_label, confidence, inference_time_ms, request_text, parsed_metadata, reference_label, run_id,
         MODEL_NAMES.get(model_id)),
    )
    if alert_id is not None:
        endpoint = json.loads(parsed_metadata).get("endpoint")
        connection.execute(
            "INSERT INTO alerts (alert_id, request_id, analyzed_at, category, endpoint, confidence, "
            "model_id, model_revision, provider, mode, run_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (alert_id, request_id, analyzed_at, class_id, endpoint, confidence, model_id,
             model_revision, provider, mode, run_id),
        )


def save_prediction(
    path: Path,
    *,
    analyzed_at: str,
    model_id: str,
    model_revision: str,
    provider: str,
    classification: str,
    class_id: str,
    class_label: str,
    confidence: float,
    inference_time_ms: float,
    request_text: str,
    parsed_metadata: str,
) -> dict[str, str | None]:
    """Atomically save one prediction and its conditional alert.

    The boundary accepts the same provenance and outcome fields used by each
    analysis mode so later run writers can share its transaction semantics.
    """

    request_id = str(uuid4())
    alert_id = str(uuid4()) if classification == "malicious" else None
    connection: sqlite3.Connection | None = None
    transaction_started = False
    try:
        connection = connect_database(path)
        connection.execute("BEGIN IMMEDIATE")
        transaction_started = True
        insert_prediction_records(
            connection, request_id=request_id, alert_id=alert_id, analyzed_at=analyzed_at,
            model_id=model_id, model_revision=model_revision, provider=provider,
            classification=classification, class_id=class_id, class_label=class_label,
            confidence=confidence, inference_time_ms=inference_time_ms,
            request_text=request_text, parsed_metadata=parsed_metadata,
        )
        connection.commit()
        return {"request_id": request_id, "alert_id": alert_id}
    except Exception as exc:
        if not transaction_started or connection is None:
            raise PredictionSaveError("failed") from exc
        try:
            connection.rollback()
            request_exists = connection.execute(
                "SELECT 1 FROM requests WHERE request_id = ?", (request_id,)
            ).fetchone() is not None
            saved_alert = (
                connection.execute(
                    "SELECT 1 FROM alerts WHERE alert_id = ? AND request_id = ?",
                    (alert_id, request_id),
                ).fetchone() is not None
                if alert_id is not None
                else True
            )
            orphan_alert = (
                connection.execute("SELECT 1 FROM alerts WHERE alert_id = ?", (alert_id,)).fetchone()
                is not None
                if alert_id is not None
                else False
            )
            if request_exists and saved_alert and not orphan_alert:
                return {"request_id": request_id, "alert_id": alert_id}
            if not request_exists and not orphan_alert:
                raise PredictionSaveError("failed") from exc
        except PredictionSaveError:
            raise
        except sqlite3.Error:
            pass
        raise PredictionSaveError("unresolved") from exc
    finally:
        if connection is not None:
            try:
                connection.close()
            except sqlite3.Error:
                pass


def initialize_database(path: Path) -> None:
    """Create the durable schema or reopen its current version without data loss."""

    database_path = Path(path)
    try:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        with _open_connection(database_path) as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if not 0 <= version <= SCHEMA_VERSION:
                raise StorageError("Database schema version is not supported.")
            migration = (
                "ALTER TABLE requests ADD COLUMN class_label TEXT;\n"
                "DROP TRIGGER IF EXISTS alerts_match_malicious_request_insert;\n"
                "DROP TRIGGER IF EXISTS alerts_match_malicious_request_update;\n"
                if version == 1
                else ""
            )
            if version == 2:
                migration += "ALTER TABLE operation_keys ADD COLUMN kind TEXT NOT NULL DEFAULT 'run' CHECK (kind IN ('prediction', 'run'));\n"
            if version in (2, 3):
                migration += (
                    "ALTER TABLE runs ADD COLUMN dataset_revision TEXT;\n"
                    "ALTER TABLE runs ADD COLUMN split_designation TEXT;\n"
                    "ALTER TABLE runs ADD COLUMN split_id TEXT;\n"
                    "ALTER TABLE runs ADD COLUMN sample_count INTEGER NOT NULL DEFAULT 0;\n"
                    "ALTER TABLE runs ADD COLUMN inference_failed_count INTEGER NOT NULL DEFAULT 0;\n"
                    "ALTER TABLE runs ADD COLUMN storage_failed_count INTEGER NOT NULL DEFAULT 0;\n"
                    "ALTER TABLE runs ADD COLUMN progress_incomplete INTEGER NOT NULL DEFAULT 0;\n"
                )
            if 1 <= version < 8 and not any(
                column[1] == "model_name" for column in connection.execute("PRAGMA table_info(requests)")
            ):
                migration += "ALTER TABLE requests ADD COLUMN model_name TEXT;\n"
            connection.executescript(
                "BEGIN IMMEDIATE;\n"
                + migration
                + _SCHEMA
                + f"\nPRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;"
            )
            updated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE runs SET state = 'interrupted', updated_at = ?, finished_at = ?, "
                f"progress_incomplete = progress_incomplete OR {_UNSETTLED_RUN_ITEMS} WHERE {_NONTERMINAL_RUN}",
                (updated_at, updated_at, *TERMINAL_RUN_STATES),
            )
            connection.execute(
                "UPDATE operation_keys SET state = 'interrupted', updated_at = ? "
                "WHERE state IN ('active', 'uncertain')",
                (updated_at,),
            )
            connection.execute(
                "DELETE FROM bulk_staging WHERE staging_id IN (SELECT staging_id FROM bulk_runs)"
            )
    except sqlite3.Error as exc:
        raise StorageError("Database initialization failed.") from exc


def _simulation_snapshot(
    connection: sqlite3.Connection, run_id: str, *, show_pending: bool = False
) -> dict[str, object] | None:
    row = connection.execute(
        "SELECT run_id, mode, model_id, model_revision, provider, bundle_id, input_source, "
        "dataset_revision, split_designation, split_id, state, effective_rate, sample_count, "
        "saved_count, failed_count, inference_failed_count, storage_failed_count, "
        f"progress_incomplete OR (? AND {_UNSETTLED_RUN_ITEMS}), failure_reason "
        "FROM runs WHERE run_id = ? AND mode = 'simulation'",
        (show_pending, run_id),
    ).fetchone()
    if row is None:
        return None
    failure_reason = json.loads(row[18]) if row[18] is not None else None
    return {
        "run_id": row[0],
        "mode": row[1],
        "model_id": row[2],
        "model_version": row[3],
        "source": row[4],
        "bundle_id": row[5],
        "input_source": {
            "sample_pack_id": row[6],
            "dataset_revision": row[7],
            "split": row[8],
            "split_id": row[9],
        },
        "state": row[10],
        "effective_requests_per_second": row[11],
        "sample_count": row[12],
        "saved_count": row[13],
        "failed_count": row[14],
        "inference_failed_count": row[15],
        "storage_failed_count": row[16],
        "progress_incomplete": bool(row[17]),
        "failure_reason": failure_reason,
    }


def _check_active_simulation(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        f"SELECT run_id FROM runs WHERE mode = 'simulation' AND {_NONTERMINAL_RUN} LIMIT 1",
        TERMINAL_RUN_STATES,
    ).fetchone()
    if row is not None:
        raise OperationConflict("RUN_ALREADY_ACTIVE")


def _resolve_simulation_key(
    connection: sqlite3.Connection,
    *,
    operation_key: str,
    input_identity: str,
    model_id: str,
    model_revision: str,
    provider: str,
) -> dict[str, object] | None:
    row = connection.execute(
        "SELECT kind, input_identity, expected_model_id, expected_model_revision, expected_provider, "
        "state, run_id, EXISTS (SELECT 1 FROM bulk_runs WHERE bulk_runs.run_id = operation_keys.run_id) "
        "FROM operation_keys WHERE operation_key = ?",
        (operation_key,),
    ).fetchone()
    if row is None:
        return None
    if row[:5] != ("run", input_identity, model_id, model_revision, provider) or row[7]:
        raise OperationConflict("OPERATION_KEY_CONFLICT")
    if row[5] == "committed" and row[6] is not None:
        snapshot = _simulation_snapshot(connection, row[6])
        if snapshot is not None:
            return snapshot
        raise StorageError("Committed simulation could not be loaded.")
    raise OperationConflict("OPERATION_IN_PROGRESS")


def resolve_simulation_start(
    path: Path,
    *,
    operation_key: str,
    input_identity: str,
    model_id: str,
    model_revision: str,
    provider: str,
) -> dict[str, object] | None:
    """Resolve an existing start key before readiness and active-run checks."""
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN")
            replay = _resolve_simulation_key(
                connection, operation_key=operation_key, input_identity=input_identity,
                model_id=model_id, model_revision=model_revision, provider=provider,
            )
            if replay is not None:
                return replay
            _check_active_simulation(connection)
            return None
    except OperationConflict:
        raise
    except (sqlite3.Error, ValueError, TypeError) as exc:
        raise StorageError("Simulation admission lookup failed.") from exc


def get_simulation_snapshot(path: Path, run_id: str, *, show_pending: bool = False) -> dict[str, object] | None:
    """Read the durable public snapshot of a simulation run."""
    try:
        with connect_database(path) as connection:
            return _simulation_snapshot(connection, run_id, show_pending=show_pending)
    except (sqlite3.Error, ValueError, TypeError) as exc:
        raise StorageError("Simulation status lookup failed.") from exc


def select_current_simulation_id(connection: sqlite3.Connection, *, active_only: bool = False) -> str | None:
    """Select the active simulation, or the newest terminal one, within the caller's snapshot."""
    query = "SELECT run_id FROM runs WHERE mode = 'simulation'"
    if active_only:
        query += f" AND {_NONTERMINAL_RUN}"
    else:
        query += f" ORDER BY {_NONTERMINAL_RUN} DESC, created_at DESC, run_id DESC"
    row = connection.execute(f"{query} LIMIT 1", TERMINAL_RUN_STATES).fetchone()
    return row[0] if row is not None else None


def get_current_simulation_snapshot(
    path: Path, *, active_only: bool, suspended_run_id: str | None
) -> dict[str, object] | None:
    """Read the active simulation, or optionally the newest terminal one."""
    try:
        with _open_connection(path, read_only=True) as connection:
            connection.execute("BEGIN")
            run_id = select_current_simulation_id(connection, active_only=active_only)
            if run_id is None:
                return None
            return _simulation_snapshot(connection, run_id, show_pending=run_id == suspended_run_id)
    except (sqlite3.Error, ValueError, TypeError) as exc:
        raise StorageError("Current simulation status lookup failed.") from exc


def admit_simulation(
    path: Path,
    *,
    operation_key: str,
    input_identity: str,
    model_id: str,
    model_revision: str,
    provider: str,
    bundle_id: str,
    sample_pack_id: str,
    dataset_revision: str,
    split: str,
    split_id: str,
    sample_count: int,
    requests_per_second: float,
    created_at: str,
) -> tuple[dict[str, object], bool]:
    """Commit one starting run and its operation link under the SQLite write lock."""
    run_id = str(uuid4())
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            replay = _resolve_simulation_key(
                connection, operation_key=operation_key, input_identity=input_identity,
                model_id=model_id, model_revision=model_revision, provider=provider,
            )
            if replay is not None:
                return replay, False
            _check_active_simulation(connection)
            connection.execute(
                "INSERT INTO runs (run_id, mode, input_source, model_id, model_revision, provider, "
                "bundle_id, state, submitted_count, saved_count, failed_count, created_at, updated_at, "
                "effective_rate, dataset_revision, split_designation, split_id, sample_count) "
                "VALUES (?, 'simulation', ?, ?, ?, ?, ?, 'starting', 0, 0, 0, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, sample_pack_id, model_id, model_revision, provider, bundle_id,
                 created_at, created_at, requests_per_second, dataset_revision, split, split_id, sample_count),
            )
            connection.execute(
                "INSERT INTO operation_keys (operation_key, kind, input_identity, expected_model_id, "
                "expected_model_revision, expected_provider, state, run_id, receipt_data, created_at, updated_at) "
                "VALUES (?, 'run', ?, ?, ?, ?, 'committed', ?, NULL, ?, ?)",
                (operation_key, input_identity, model_id, model_revision, provider, run_id, created_at, created_at),
            )
            snapshot = _simulation_snapshot(connection, run_id)
            connection.execute(
                "UPDATE operation_keys SET receipt_data = ? WHERE operation_key = ?",
                (json.dumps(snapshot, separators=(",", ":")), operation_key),
            )
            return snapshot, True  # type: ignore[return-value]
    except OperationConflict:
        raise
    except sqlite3.Error as exc:
        raise StorageError("Simulation admission could not be committed.") from exc


def finish_simulation(
    path: Path,
    run_id: str,
    state: Literal["failed", "interrupted"],
    *,
    updated_at: str,
    failure_reason: dict[str, str] | None = None,
) -> dict[str, object]:
    """Finish a nonterminal run and verify any lost acknowledgement against durable status."""
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE runs SET state = ?, updated_at = ?, finished_at = ?, failure_reason = ?, "
                f"progress_incomplete = progress_incomplete OR {_UNSETTLED_RUN_ITEMS} "
                f"WHERE run_id = ? AND mode = 'simulation' AND {_NONTERMINAL_RUN}",
                (state, updated_at, updated_at, json.dumps(failure_reason) if failure_reason else None,
                 run_id, *TERMINAL_RUN_STATES),
            )
            snapshot = _simulation_snapshot(connection, run_id)
            if snapshot is not None and snapshot["state"] in TERMINAL_RUN_STATES:
                return snapshot
            raise StorageError("Simulation terminal state could not be confirmed.")
    except (sqlite3.Error, StorageError) as exc:
        snapshot = get_simulation_snapshot(path, run_id)
        if snapshot is not None and snapshot["state"] in TERMINAL_RUN_STATES:
            return snapshot
        raise StorageError("Simulation state could not be saved.") from exc


def mark_simulation_running(path: Path, run_id: str, *, updated_at: str) -> dict[str, object] | None:
    """Start a newly admitted run without overwriting a concurrent control."""
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE runs SET state = 'running', updated_at = ? "
                "WHERE run_id = ? AND mode = 'simulation' AND state = 'starting'",
                (updated_at, run_id),
            )
            return _simulation_snapshot(connection, run_id)
    except sqlite3.Error as exc:
        raise StorageError("Simulation state could not be saved.") from exc


def control_simulation(
    path: Path,
    run_id: str,
    action: str,
    *,
    rate: float | None = None,
    updated_at: str,
) -> dict[str, object] | None:
    """Commit a control after checking state and in-flight work under the claim lock."""
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT state FROM runs WHERE run_id = ? AND mode = 'simulation'", (run_id,)
            ).fetchone()
            if row is None:
                return None
            state = row[0]
            if action == "set_speed":
                if state not in {"running", "paused"}:
                    raise OperationConflict("INVALID_RUN_TRANSITION")
                if rate is None:
                    raise ValueError("A simulation speed control requires a rate.")
                connection.execute(
                    "UPDATE runs SET effective_rate = ?, updated_at = ? WHERE run_id = ? AND mode = 'simulation'",
                    (rate, updated_at, run_id),
                )
                return _simulation_snapshot(connection, run_id)
            pending = connection.execute(
                "SELECT 1 FROM run_items WHERE run_id = ? AND save_state = 'pending' LIMIT 1",
                (run_id,),
            ).fetchone() is not None
            if action == "pause" and state == "running":
                next_state = "pausing" if pending else "paused"
            elif action == "stop" and state in {"running", "paused"}:
                next_state = "stopping" if state == "running" and pending else "stopped"
            elif action == "resume" and state == "paused":
                next_state = "running"
            else:
                raise OperationConflict("INVALID_RUN_TRANSITION")
            finished_at = updated_at if next_state == "stopped" else None
            connection.execute(
                "UPDATE runs SET state = ?, updated_at = ?, finished_at = COALESCE(?, finished_at) "
                "WHERE run_id = ? AND mode = 'simulation'",
                (next_state, updated_at, finished_at, run_id),
            )
            return _simulation_snapshot(connection, run_id)
    except OperationConflict:
        raise
    except sqlite3.Error as exc:
        raise StorageError("Simulation control could not be saved.") from exc


def settle_simulation_control(path: Path, run_id: str, *, updated_at: str) -> dict[str, object] | None:
    """Settle an accepted pause or stop once its claimed item is no longer pending."""
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT state FROM runs WHERE run_id = ? AND mode = 'simulation'", (run_id,)
            ).fetchone()
            if row is None:
                return None
            if row[0] in {"pausing", "stopping"}:
                pending = connection.execute(
                    "SELECT 1 FROM run_items WHERE run_id = ? AND save_state = 'pending' LIMIT 1",
                    (run_id,),
                ).fetchone()
                if pending is None:
                    state = "paused" if row[0] == "pausing" else "stopped"
                    finished_at = updated_at if state == "stopped" else None
                    connection.execute(
                        "UPDATE runs SET state = ?, updated_at = ?, finished_at = COALESCE(?, finished_at) "
                        "WHERE run_id = ? AND mode = 'simulation'",
                        (state, updated_at, finished_at, run_id),
                    )
            return _simulation_snapshot(connection, run_id)
    except sqlite3.Error as exc:
        raise StorageError("Simulation control could not be settled.") from exc


def complete_simulation_if_running(path: Path, run_id: str, *, updated_at: str) -> dict[str, object] | None:
    """Complete only an uncontrolled, exhausted run."""
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE runs SET state = 'completed', updated_at = ?, finished_at = ? "
                "WHERE run_id = ? AND mode = 'simulation' AND state = 'running'",
                (updated_at, updated_at, run_id),
            )
            return _simulation_snapshot(connection, run_id)
    except sqlite3.Error as exc:
        raise StorageError("Simulation state could not be saved.") from exc


def claim_simulation_item(
    path: Path,
    *,
    run_id: str,
    record_number: int,
    sample_id: str,
    reference_label: str,
    updated_at: str,
) -> bool:
    """Durably claim the next fixed-pack position before inference begins."""
    item_id = f"{run_id}:{sample_id}"
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT state FROM runs WHERE run_id = ? AND mode = 'simulation'", (run_id,)
            ).fetchone()
            if row is None or row[0] != "running":
                return False
            claimed = connection.execute(
                "INSERT INTO run_items (run_item_id, run_id, record_number, validation_state, "
                "inference_state, save_state, reference_label, reference_class_id) "
                "VALUES (?, ?, ?, 'valid', 'pending', 'pending', ?, ?)",
                (item_id, run_id, record_number, reference_label, reference_label),
            )
            counted = connection.execute(
                "UPDATE runs SET submitted_count = submitted_count + 1, updated_at = ? WHERE run_id = ?",
                (updated_at, run_id),
            )
            if claimed.rowcount != 1 or counted.rowcount != 1:
                raise StorageError("Simulation item claim could not be verified.")
            return True
    except sqlite3.Error as exc:
        raise StorageError("Simulation item could not be claimed.") from exc


class SimulationItemOutcome(NamedTuple):
    """Persisted inference and save states with their committed record links."""

    inference_state: str
    save_state: str
    request_id: str | None
    alert_id: str | None


def _simulation_item_outcome(
    connection: sqlite3.Connection,
    run_id: str,
    sample_id: str,
) -> SimulationItemOutcome | None:
    row = connection.execute(
        "SELECT inference_state, save_state, request_id, alert_id FROM run_items "
        "WHERE run_item_id = ? AND run_id = ?",
        (f"{run_id}:{sample_id}", run_id),
    ).fetchone()
    return SimulationItemOutcome(*row) if row is not None else None


def get_simulation_item_outcome(path: Path, run_id: str, sample_id: str) -> SimulationItemOutcome | None:
    """Read the durable outcome for the simulation's fixed run and sample identity."""
    try:
        with connect_database(path) as connection:
            return _simulation_item_outcome(connection, run_id, sample_id)
    except sqlite3.Error as exc:
        raise StorageError("Simulation item outcome could not be read.") from exc


def save_simulation_prediction(
    path: Path,
    *,
    run_id: str,
    sample_id: str,
    reference_label: str,
    analyzed_at: str,
    model_id: str,
    model_revision: str,
    provider: str,
    classification: str,
    class_id: str,
    class_label: str,
    confidence: float,
    inference_time_ms: float,
    request_text: str,
    parsed_metadata: str,
) -> None:
    """Atomically save a simulation prediction, conditional alert, item result and counters."""
    request_id = str(uuid4())
    alert_id = str(uuid4()) if classification == "malicious" else None
    item_id = f"{run_id}:{sample_id}"
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            insert_prediction_records(
                connection, request_id=request_id, alert_id=alert_id, analyzed_at=analyzed_at, model_id=model_id,
                model_revision=model_revision, provider=provider, classification=classification, class_id=class_id,
                class_label=class_label, confidence=confidence, inference_time_ms=inference_time_ms,
                request_text=request_text, parsed_metadata=parsed_metadata, mode="simulation", run_id=run_id,
                reference_label=reference_label,
            )
            updated_item = connection.execute(
                "UPDATE run_items SET inference_state = 'succeeded', save_state = 'saved', "
                "request_id = ?, alert_id = ? WHERE run_item_id = ? AND run_id = ? "
                "AND inference_state = 'pending' AND save_state = 'pending' "
                "AND request_id IS NULL AND alert_id IS NULL",
                (request_id, alert_id, item_id, run_id),
            )
            if updated_item.rowcount != 1:
                raise sqlite3.IntegrityError("Simulation item claim is unavailable.")
            updated_run = connection.execute(
                "UPDATE runs SET saved_count = saved_count + 1, updated_at = ? WHERE run_id = ?",
                (analyzed_at, run_id),
            )
            if updated_run.rowcount != 1:
                raise StorageError("Simulation save counter could not be recorded.")
    except (sqlite3.Error, StorageError) as exc:
        try:
            outcome = get_simulation_item_outcome(path, run_id, sample_id)
        except StorageError:
            raise PredictionSaveError("unresolved") from exc
        # Every prediction write is in the transaction that settles the item.
        if outcome == SimulationItemOutcome("succeeded", "saved", request_id, alert_id):
            return
        # A still-pending claim after that transaction closed proves it did not commit.
        if outcome == SimulationItemOutcome("pending", "pending", None, None):
            raise PredictionSaveError("failed") from exc
        raise PredictionSaveError("unresolved") from exc


def fail_simulation_item(
    path: Path,
    *,
    run_id: str,
    sample_id: str,
    inference_failed: bool,
    updated_at: str,
) -> None:
    """Record a settled inference or storage failure exactly once."""
    item_id = f"{run_id}:{sample_id}"
    outcome = (
        SimulationItemOutcome("failed", "not_applicable", None, None)
        if inference_failed else SimulationItemOutcome("succeeded", "failed", None, None)
    )
    try:
        with connect_database(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "UPDATE run_items SET inference_state = ?, save_state = ? "
                "WHERE run_item_id = ? AND run_id = ? AND inference_state = 'pending' AND save_state = 'pending' "
                "AND request_id IS NULL AND alert_id IS NULL",
                (outcome.inference_state, outcome.save_state, item_id, run_id),
            )
            if cursor.rowcount != 1:
                if _simulation_item_outcome(connection, run_id, sample_id) == outcome:
                    return
                raise StorageError("Simulation outcome could not be recorded.")
            column = "inference_failed_count" if inference_failed else "storage_failed_count"
            updated_run = connection.execute(
                f"UPDATE runs SET failed_count = failed_count + 1, {column} = {column} + 1, updated_at = ? "
                "WHERE run_id = ?",
                (updated_at, run_id),
            )
            if updated_run.rowcount != 1:
                raise StorageError("Simulation outcome counters could not be recorded.")
    except (sqlite3.Error, StorageError) as exc:
        if get_simulation_item_outcome(path, run_id, sample_id) != outcome:
            raise StorageError("Simulation outcome could not be recorded.") from exc
