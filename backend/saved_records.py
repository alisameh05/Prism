"""Shared scope and pagination for reads of committed predictions."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
import re
import sqlite3
from typing import Literal


DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100
SQLITE_MAX_INTEGER = 2**63 - 1
Provider = Literal["trained", "mock", "all"]

_OFFSET_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,3})?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


class SavedRecordNotFound(LookupError):
    """A requested saved record is absent."""


class InvalidSavedScope(ValueError):
    """A saved-record query is invalid."""


def _utc_timestamp(value: str, *, timespec: str) -> str:
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone.utc).isoformat(timespec=timespec).replace("+00:00", "Z")


def _normalize_bound(value: str) -> str:
    if not _OFFSET_TIMESTAMP.fullmatch(value):
        raise InvalidSavedScope("Expected an explicit-offset RFC 3339 timestamp.")
    try:
        return _utc_timestamp(value.upper(), timespec="milliseconds")
    except (ValueError, OverflowError) as exc:
        raise InvalidSavedScope("Invalid timestamp bound.") from exc


def register_saved_timestamps(connection: sqlite3.Connection) -> None:
    # A fixed width keeps legacy whole-second and offset timestamps in chronological order.
    connection.create_function(
        "saved_utc", 1, lambda value: _utc_timestamp(value, timespec="microseconds"), deterministic=True,
    )


@dataclass(frozen=True)
class SavedScope:
    from_ts: str | None = None
    to_ts: str | None = None
    provider: Provider | None = None
    run_id: str | None = None
    as_of_commit_seq: int | None = None

    def __post_init__(self) -> None:
        for name in ("from_ts", "to_ts"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _normalize_bound(value))
        if self.from_ts is not None and self.to_ts is not None and self.from_ts >= self.to_ts:
            raise InvalidSavedScope("The start must precede the end.")
        if self.as_of_commit_seq is not None and self.as_of_commit_seq < 0:
            raise InvalidSavedScope("The cutoff must be nonnegative.")

    def resolve(self, connection: sqlite3.Connection) -> SavedScope:
        """Resolve the effective scope inside the caller's read transaction."""

        high_water = connection.execute("SELECT COALESCE(MAX(commit_cursor), 0) FROM requests").fetchone()[0]
        cutoff = high_water if self.as_of_commit_seq is None else self.as_of_commit_seq
        if cutoff > high_water:
            raise InvalidSavedScope("The cutoff is ahead of committed requests.")

        provider = self.provider
        if self.run_id is not None:
            run = connection.execute("SELECT provider FROM runs WHERE run_id = ?", (self.run_id,)).fetchone()
            if run is None:
                raise SavedRecordNotFound("Saved run was not found.")
            provider = provider or run[0]
        elif provider is None:
            providers = connection.execute(
                "SELECT DISTINCT provider FROM requests WHERE commit_cursor <= ?", (cutoff,),
            ).fetchall()
            provider = "mock" if providers == [("mock",)] else "trained"
        return replace(self, provider=provider, as_of_commit_seq=cutoff)

    def request_predicates(self) -> tuple[list[str], list[int | str]]:
        """Apply a resolved scope to a query with the linked row aliased as `request`."""

        assert self.as_of_commit_seq is not None and self.provider is not None
        predicates = ["request.commit_cursor <= ?"]
        parameters: list[int | str] = [self.as_of_commit_seq]
        if self.provider != "all":
            predicates.append("request.provider = ?")
            parameters.append(self.provider)
        if self.run_id is not None:
            predicates.append("request.run_id = ?")
            parameters.append(self.run_id)
        if self.from_ts is not None:
            predicates.append("saved_utc(request.analyzed_at) >= saved_utc(?)")
            parameters.append(self.from_ts)
        if self.to_ts is not None:
            predicates.append("saved_utc(request.analyzed_at) < saved_utc(?)")
            parameters.append(self.to_ts)
        return predicates, parameters

    def public_scope(self) -> dict[str, object]:
        return {"from_ts": self.from_ts, "to_ts": self.to_ts, "provider": self.provider, "run_id": self.run_id}


@dataclass(frozen=True)
class SavedPage:
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE

    def __post_init__(self) -> None:
        if self.page < 1 or not 1 <= self.page_size <= MAX_PAGE_SIZE or self.offset > SQLITE_MAX_INTEGER:
            raise InvalidSavedScope("Invalid saved-record page.")

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

    def payload(self, rows: list[dict[str, object]], matching_count: int, scope: SavedScope) -> dict[str, object]:
        return {
            "rows": rows,
            "matching_count": matching_count,
            "page": self.page,
            "page_size": self.page_size,
            "total_pages": (matching_count + self.page_size - 1) // self.page_size,
            "scope": scope.public_scope(),
            "as_of_commit_seq": scope.as_of_commit_seq,
        }
