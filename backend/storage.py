"""Durable SQLite schema and managed application connections."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from uuid import uuid4


SCHEMA_VERSION = 3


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
    failure_reason TEXT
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

CREATE INDEX IF NOT EXISTS requests_analyzed_at_idx ON requests(analyzed_at);
CREATE INDEX IF NOT EXISTS requests_run_cursor_idx ON requests(run_id, commit_cursor);
CREATE INDEX IF NOT EXISTS alerts_analyzed_at_idx ON alerts(analyzed_at);
CREATE INDEX IF NOT EXISTS run_items_run_record_idx ON run_items(run_id, record_number);
"""


def _open_connection(path: Path) -> sqlite3.Connection:
    try:
        connection = sqlite3.connect(path, timeout=5.0, factory=ManagedConnection)
        _enable_and_verify_pragmas(connection)
        return connection
    except sqlite3.Error as exc:
        raise StorageError("Database connection failed.") from exc


def _enable_and_verify_pragmas(connection: sqlite3.Connection) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
        connection.close()
        raise StorageError("Database foreign-key enforcement is unavailable.")
    mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
    if str(mode).lower() != "wal":
        connection.close()
        raise StorageError("Database write-ahead logging is unavailable.")


def connect_database(path: Path) -> sqlite3.Connection:
    """Open the configured database with verified foreign keys and WAL."""

    return _open_connection(Path(path))


def _operation_from_row(row: sqlite3.Row | tuple | None) -> dict[str, object] | None:
    if row is None:
        return None
    operation_key, kind, state, request_id, alert_id, receipt_data = row
    wire_state = "failed_uncommitted" if state == "uncommitted" else state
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
    """Read a tracked operation without dispatching work or creating storage state."""

    try:
        with connect_database(path) as connection:
            row = connection.execute(
                "SELECT operation_key, kind, state, request_id, alert_id, receipt_data FROM operation_keys "
                "WHERE operation_key = ?", (operation_key,),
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
            _insert_prediction_records(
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


def _insert_prediction_records(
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
    class_label: str,
    confidence: float,
    inference_time_ms: float,
    request_text: str,
    parsed_metadata: str,
) -> None:
    connection.execute(
        "INSERT INTO requests (request_id, analyzed_at, mode, model_id, model_revision, provider, "
        "classification, class_id, class_label, confidence, inference_time_ms, request_text, "
        "parsed_metadata, reference_label, run_id) "
        "VALUES (?, ?, 'manual', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)",
        (request_id, analyzed_at, model_id, model_revision, provider, classification, class_id,
         class_label, confidence, inference_time_ms, request_text, parsed_metadata),
    )
    if alert_id is not None:
        endpoint = json.loads(parsed_metadata).get("endpoint")
        connection.execute(
            "INSERT INTO alerts (alert_id, request_id, analyzed_at, category, endpoint, confidence, "
            "model_id, model_revision, provider, mode, run_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'manual', NULL)",
            (alert_id, request_id, analyzed_at, class_id, endpoint, confidence, model_id,
             model_revision, provider),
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
        _insert_prediction_records(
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
            if version not in (0, 1, 2, SCHEMA_VERSION):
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
            connection.executescript(
                "BEGIN IMMEDIATE;\n"
                + migration
                + _SCHEMA
                + f"\nPRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;"
            )
            updated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            connection.execute(
                "UPDATE runs SET state = 'interrupted', updated_at = ? "
                "WHERE state NOT IN ('stopped', 'completed', 'interrupted', 'failed')",
                (updated_at,),
            )
            connection.execute(
                "UPDATE operation_keys SET state = 'interrupted', updated_at = ? "
                "WHERE state IN ('active', 'uncertain')",
                (updated_at,),
            )
    except sqlite3.Error as exc:
        raise StorageError("Database initialization failed.") from exc
