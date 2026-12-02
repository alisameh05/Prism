"""UTC bins shared by saved traffic and alert timelines."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from backend.saved_records import next_saved_scope_bound


_EPOCH = datetime(1970, 1, 1)
_MAX_BINS = 120
_WEEK_MINUTES = 7 * 24 * 60
_INTERVALS = (1, 5, 15, 60, 360, 1440, _WEEK_MINUTES)


def _epoch_minute(utc: str) -> int:
    # An inserted leap second belongs to the same UTC minute as 23:59:59.
    delta = datetime.fromisoformat(utc[:16]) - _EPOCH
    return delta.days * 1440 + delta.seconds // 60


def _minute_timestamp(minute: int) -> str:
    return (_EPOCH + timedelta(minutes=minute)).isoformat(timespec="milliseconds") + "Z"


def _bin_count(first: int, last: int, interval: int) -> int:
    return last // interval - first // interval + 1


def _bin_interval(first: int, last: int) -> int:
    for interval in _INTERVALS:
        if _bin_count(first, last, interval) <= _MAX_BINS:
            return interval
    capacity_per_week = _MAX_BINS * _WEEK_MINUTES
    weeks = (last - first + capacity_per_week) // capacity_per_week
    while _bin_count(first, last, weeks * _WEEK_MINUTES) > _MAX_BINS:
        weeks += 1
    return weeks * _WEEK_MINUTES


@dataclass(frozen=True)
class TimeBin:
    from_ts: str
    to_ts: str | None
    count: int


@dataclass(frozen=True)
class Timeline:
    from_ts: str | None
    to_ts: str | None
    interval_minutes: int | None
    bins: tuple[TimeBin, ...] = ()

    def payload(self, scope_filter: dict[str, object], filter_key: Literal["history_filter", "alert_filter"]) -> dict[str, object]:
        return {
            "from_ts": self.from_ts, "to_ts": self.to_ts, "interval_minutes": self.interval_minutes, "zone": "UTC",
            "bins": [
                {"from_ts": bucket.from_ts, "to_ts": bucket.to_ts, "count": bucket.count,
                 filter_key: {**scope_filter, "from_ts": bucket.from_ts}
                 | ({"to_ts": bucket.to_ts} if bucket.to_ts is not None else {})}
                for bucket in self.bins
            ],
        }


class SavedTimeline:
    """Accumulate matching rows and build their epoch-aligned timeline."""

    def __init__(self) -> None:
        self._minutes: Counter[str] = Counter()
        self._oldest: str | None = None
        self._newest: str | None = None

    def record(self, analyzed_at: str) -> None:
        """Add a normalized, fixed-width UTC timestamp from `saved_utc`."""
        self._minutes[analyzed_at[:16]] += 1
        self._oldest = min(self._oldest, analyzed_at) if self._oldest is not None else analyzed_at
        self._newest = max(self._newest, analyzed_at) if self._newest is not None else analyzed_at

    def build(self, from_ts: str | None, to_ts: str | None) -> Timeline:
        if self._oldest is None or self._newest is None:
            if from_ts is None or to_ts is None:
                return Timeline(from_ts, to_ts, None)
        else:
            from_ts = from_ts or f"{self._oldest[:23]}Z"
            to_ts = to_ts or next_saved_scope_bound(self._newest)

        assert from_ts is not None
        first = _epoch_minute(from_ts)
        if to_ts is None:
            assert self._newest is not None
            last = _epoch_minute(self._newest)
        else:
            last = _epoch_minute(to_ts) - int(to_ts.endswith(":00.000Z"))

        interval = _bin_interval(first, last)
        first_bin, last_bin = first // interval, last // interval
        counts: Counter[int] = Counter()
        for minute, count in self._minutes.items():
            counts[_epoch_minute(minute) // interval] += count

        bins = tuple(
            TimeBin(
                from_ts if index == first_bin else _minute_timestamp(index * interval),
                to_ts if index == last_bin else _minute_timestamp((index + 1) * interval),
                counts[index],
            )
            for index in range(first_bin, last_bin + 1)
        )
        return Timeline(from_ts, to_ts, interval, bins)
