"""Durable SQLite schema and managed application connections."""

from __future__ import annotations

from pathlib import Path
import sqlite3


SCHEMA_VERSION = 1


class StorageError(RuntimeError):
    """A database operation failed without exposing SQLite diagnostics."""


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
    confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    inference_time_ms REAL NOT NULL CHECK (inference_time_ms >= 0),
    request_text TEXT NOT NULL,
    parsed_metadata TEXT,
    reference_label TEXT,
    run_id TEXT REFERENCES runs(run_id) ON DELETE SET NULL,
    UNIQUE (request_id, run_id)
);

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
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS operation_keys (
    operation_key TEXT PRIMARY KEY,
    input_identity TEXT NOT NULL,
    expected_model_revision TEXT NOT NULL,
    expected_provider TEXT NOT NULL CHECK (expected_provider IN ('trained', 'mock')),
    state TEXT NOT NULL CHECK (state IN (
        'active', 'uncertain', 'uncommitted', 'committed', 'interrupted'
    )),
    request_id TEXT REFERENCES requests(request_id) ON DELETE SET NULL,
    alert_id TEXT REFERENCES alerts(alert_id) ON DELETE SET NULL,
    run_id TEXT REFERENCES runs(run_id) ON DELETE SET NULL,
    receipt_data TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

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

CREATE INDEX IF NOT EXISTS requests_analyzed_at_idx ON requests(analyzed_at);
CREATE INDEX IF NOT EXISTS requests_run_cursor_idx ON requests(run_id, commit_cursor);
CREATE INDEX IF NOT EXISTS alerts_analyzed_at_idx ON alerts(analyzed_at);
CREATE INDEX IF NOT EXISTS run_items_run_record_idx ON run_items(run_id, record_number);
"""


def _open_connection(path: Path) -> sqlite3.Connection:
    try:
        connection = sqlite3.connect(path, timeout=5.0, factory=ManagedConnection)
        connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            connection.close()
            raise StorageError("Database foreign-key enforcement is unavailable.")
        mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        if str(mode).lower() != "wal":
            connection.close()
            raise StorageError("Database write-ahead logging is unavailable.")
        return connection
    except sqlite3.Error as exc:
        raise StorageError("Database connection failed.") from exc


def connect_database(path: Path) -> sqlite3.Connection:
    """Open the configured database with verified foreign keys and WAL."""

    return _open_connection(Path(path))


def initialize_database(path: Path) -> None:
    """Create the durable schema or reopen its current version without data loss."""

    database_path = Path(path)
    try:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(database_path, timeout=5.0)
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
                raise StorageError("Database foreign-key enforcement is unavailable.")
            journal_mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            if str(journal_mode).lower() != "wal":
                raise StorageError("Database write-ahead logging is unavailable.")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, SCHEMA_VERSION):
                raise StorageError("Database schema version is not supported.")
            connection.executescript(_SCHEMA)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            connection.commit()
        finally:
            connection.close()
    except sqlite3.Error as exc:
        raise StorageError("Database initialization failed.") from exc
