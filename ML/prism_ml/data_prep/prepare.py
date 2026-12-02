"""M1 WAMM archive verification, cleaning, grouping, and staged publication."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import tempfile
from typing import AbstractSet, Any, Mapping

from core.contracts import LabelMap
from core.request_parser import parse_http_request

from .grouping import group_rows
from .handoff import MINIMUM_GROUPS_PER_CLASS, write_handoff
from .wamm import (
    ArchiveHashes,
    PreparationError,
    SourceSpec,
    WAMM_SOURCE,
    WammSourceLayout,
    build_label_map,
    extract_xz_to_sqlite,
    open_sqlite_readonly,
    resolve_wamm_layout,
    stage_and_verify_archive,
    stream_wamm_rows,
)

LENGTH_BIN_STARTS = (0, 128, 256, 512, 1024, 2048, 4096, 8192)


@dataclass(frozen=True)
class PrepareResult:
    """Summary returned after a complete M1 handoff is published."""

    output_dir: Path
    input_rows: int
    retained_rows: int
    rejected_rows: int
    archive_sha256: str
    observed_git_blob: str


@dataclass
class _ScanMetrics:
    """Aggregated counts and request statistics collected during one SQLite scan."""

    input_rows: int = 0
    retained_rows: int = 0
    rejected_rows: int = 0
    missing_label_observations: int = 0
    unverified_label_observations: int = 0
    length_min: int | None = None
    length_max: int = 0
    length_sum: int = 0
    rejection_counts: Counter[str] = None  # type: ignore[assignment]
    source_label_counts: Counter[str] = None  # type: ignore[assignment]
    retained_class_counts: Counter[str] = None  # type: ignore[assignment]
    method_counts: Counter[str] = None  # type: ignore[assignment]
    length_counts: Counter[tuple[str, int]] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        self.rejection_counts = Counter()
        self.source_label_counts = Counter()
        self.retained_class_counts = Counter()
        self.method_counts = Counter()
        self.length_counts = Counter()


def _is_missing_label(label: Any) -> bool:
    """Return True only when label is null or blank text."""
    return label is None or (isinstance(label, str) and not label.strip())


def rejection_reason(
    request: Any,
    label: Any,
    verified_labels: AbstractSet[str],
) -> str | None:
    """Return the first matching primary rejection reason for a row, or None if valid."""
    if request is None:
        return "null_request"
    if not isinstance(request, str):
        return "non_text_request"
    if not request.strip():
        return "blank_request"
    if _is_missing_label(label):
        return "missing_label"
    if not isinstance(label, str) or label not in verified_labels:
        return "unverified_label"
    return None


def make_row_id(archive_sha256: str, table_name: str, source_rowid: int) -> str:
    """Compute a deterministic SHA-256 row_id from [archive_sha256, table_name, source_rowid]."""
    encoded = json.dumps(
        [archive_sha256, table_name, source_rowid],
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _write_failure_record(
    output_dir: Path,
    *,
    stage: str,
    reason: str,
    safe_message: str,
    source: SourceSpec,
    archive_name: str,
) -> None:
    try:
        record: dict[str, Any] = {
            "status": "failed",
            "stage": stage,
            "reason": reason,
            "message": safe_message,
            "source_identity": {
                "revision": source.revision,
                "expected_git_blob": source.expected_git_blob,
                "archive_name": archive_name,
            },
        }
        if stage == "handoff" and reason == "insufficient_groups":
            record["minimum_groups_per_class"] = MINIMUM_GROUPS_PER_CLASS
        with tempfile.TemporaryDirectory(prefix=".staging-failed-", dir=output_dir.parent) as scratch:
            failure_dir = Path(scratch) / "failed"
            failure_dir.mkdir()
            _write_json(failure_dir / "failure_report.json", record)
            _publish(failure_dir, output_dir)
    except (OSError, PreparationError):
        return


def _publish(staged_dir: Path, output_dir: Path, *, stage: str = "prepare_output") -> None:
    if output_dir.exists() or output_dir.is_symlink():
        raise PreparationError(stage, "output_dir_exists", "Supply a fresh output directory.")
    # Windows refuses existing destinations. On POSIX, competing published
    # outputs are non-empty directories, which rename also refuses to replace.
    try:
        staged_dir.rename(output_dir)
    except OSError:
        if output_dir.exists() or output_dir.is_symlink():
            raise PreparationError(stage, "output_dir_exists", "Supply a fresh output directory.") from None
        raise PreparationError(stage, "publication_failed", "Cannot publish the staged output.") from None


def _shares(counts: dict[str, int], total: int) -> dict[str, float]:
    if total <= 0:
        return {key: 0.0 for key in counts}
    return {key: round(value / total, 6) for key, value in counts.items()}


def _scan_and_clean_rows(
    scratch_db: Path,
    cleaned_path: Path,
    *,
    source: SourceSpec,
    archive_sha256: str,
    source_to_class_id: Mapping[str, str],
) -> tuple[WammSourceLayout, _ScanMetrics]:
    """Stream SQLite rows once, write retained cleaned_rows.jsonl, and collect metrics."""
    verified_labels = set(source.label_mapping.keys())
    metrics = _ScanMetrics()

    with closing(open_sqlite_readonly(scratch_db)) as connection:
        layout = resolve_wamm_layout(connection, schema_policy=source.schema_policy)

        with cleaned_path.open("w", encoding="utf-8", newline="\n") as cleaned_f:
            for source_rowid, request_value, label_value in stream_wamm_rows(connection, layout):
                metrics.input_rows += 1

                if _is_missing_label(label_value):
                    metrics.missing_label_observations += 1
                elif isinstance(label_value, str) and label_value in verified_labels:
                    metrics.source_label_counts[label_value] += 1
                else:
                    metrics.unverified_label_observations += 1

                reason = rejection_reason(request_value, label_value, verified_labels)
                if reason is not None:
                    metrics.rejected_rows += 1
                    metrics.rejection_counts[reason] += 1
                    continue

                assert isinstance(request_value, str)
                assert isinstance(label_value, str)

                metrics.retained_rows += 1
                class_id = source_to_class_id[label_value]
                metrics.retained_class_counts[class_id] += 1

                row_id = make_row_id(archive_sha256, layout.table_name, source_rowid)
                cleaned_f.write(
                    json.dumps(
                        {
                            "row_id": row_id,
                            "request_text": request_value,
                            "source_label": label_value,
                            "class_id": class_id,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )

                req_len = len(request_value)
                metrics.length_min = req_len if metrics.length_min is None else min(metrics.length_min, req_len)
                metrics.length_max = max(metrics.length_max, req_len)
                metrics.length_sum += req_len
                length_bin = bisect_right(LENGTH_BIN_STARTS, req_len) - 1
                metrics.length_counts[class_id, length_bin] += 1

                parsed = parse_http_request(request_value)
                metrics.method_counts[parsed.method] += 1

    return layout, metrics


def _validate_metrics(metrics: _ScanMetrics, label_map: LabelMap) -> None:
    if metrics.unverified_label_observations > 0:
        raise PreparationError(
            "reconcile_labels",
            "unverified_labels_observed",
            f"Observed {metrics.unverified_label_observations} unverified label value(s).",
        )

    if (
        metrics.input_rows != metrics.retained_rows + metrics.rejected_rows
        or sum(metrics.rejection_counts.values()) != metrics.rejected_rows
    ):
        raise PreparationError(
            "reconcile_counts",
            "count_reconciliation_failed",
            "Input, retained, and rejected row counts failed to reconcile.",
        )

    missing_classes = [
        c.class_id for c in label_map.classes if metrics.retained_class_counts[c.class_id] == 0
    ]
    if missing_classes:
        raise PreparationError(
            "reconcile_labels",
            "missing_expected_class",
            f"Expected class(es) have zero retained rows: {', '.join(missing_classes)}",
        )


def _readme_reconciliation(
    source: SourceSpec,
    ordered_source_counts: dict[str, int],
) -> dict[str, Any]:
    if source.publisher_reported_counts is None:
        return {
            "status": "sqlite_baseline_only",
            "note": "Verified SQLite counts serve as the measured baseline; publisher README counts were not supplied offline.",
        }

    differences = {
        label: {
            "publisher_readme": source.publisher_reported_counts.get(label),
            "sqlite_observed": observed,
            "delta": (
                observed - source.publisher_reported_counts[label]
                if label in source.publisher_reported_counts
                else None
            ),
        }
        for label, observed in ordered_source_counts.items()
    }
    return {
        "status": "reconciled",
        "per_label": differences,
    }


def _write_reports(
    publish_dir: Path,
    *,
    source: SourceSpec,
    archive_name: str,
    hashes: ArchiveHashes,
    layout: WammSourceLayout,
    metrics: _ScanMetrics,
    label_map: LabelMap,
    grouping: dict,
) -> None:
    ordered_source_counts = {
        src: metrics.source_label_counts[src] for src in sorted(source.label_mapping.keys())
    }
    ordered_retained_counts = {
        c.class_id: metrics.retained_class_counts[c.class_id] for c in label_map.classes
    }
    source_class_counts = {
        c.class_id: sum(metrics.source_label_counts[src] for src in c.source_labels)
        for c in label_map.classes
    }
    length_counts = {
        class_id: [metrics.length_counts[class_id, i] for i in range(len(LENGTH_BIN_STARTS))]
        for class_id in ordered_retained_counts
    }
    source_identity = {
        "wamm_revision": source.revision,
        "expected_git_blob": source.expected_git_blob,
        "observed_git_blob": hashes.git_blob_sha1,
        "archive_sha256": hashes.sha256,
    }

    _write_json(
        publish_dir / "dataset_receipt.json",
        {
            **source_identity,
            "publisher_url": source.publisher_url,
            "archive_size_bytes": hashes.size_bytes,
            "archive_name": archive_name,
            "source_schema": {
                "table_name": layout.table_name,
                "physical_columns": [layout.request_column, layout.label_column],
                "logical_mapping": layout.logical_mapping(),
                "mapping_kind": layout.mapping_kind,
            },
            "input_rows": metrics.input_rows,
            "original_label_counts": ordered_source_counts,
            "missing_label_observations": metrics.missing_label_observations,
            "unverified_label_observations": metrics.unverified_label_observations,
            "readme_count_reconciliation": _readme_reconciliation(source, ordered_source_counts),
        },
    )
    _write_json(
        publish_dir / "data_profile.json",
        {
            "source_identity": source_identity,
            "input_rows": metrics.input_rows,
            "retained_rows": metrics.retained_rows,
            "rejected_rows": metrics.rejected_rows,
            "source_class_counts": source_class_counts,
            "source_class_shares": _shares(source_class_counts, sum(source_class_counts.values())),
            "retained_class_counts": ordered_retained_counts,
            "retained_class_shares": _shares(ordered_retained_counts, metrics.retained_rows),
            "request_length_chars": {
                "min": metrics.length_min or 0,
                "max": metrics.length_max,
                "mean": round(metrics.length_sum / metrics.retained_rows, 2)
                if metrics.retained_rows
                else 0.0,
            },
            "recognized_methods": dict(sorted(metrics.method_counts.items())),
            "request_length_histogram": {
                "bin_starts_chars": LENGTH_BIN_STARTS,
                "overall_counts": [sum(counts) for counts in zip(*length_counts.values())],
                "class_counts": length_counts,
            },
            "partial_requests": grouping["exact_only_rows"],
        },
    )
    _write_json(
        publish_dir / "cleaning_report.json",
        {
            "source_identity": source_identity,
            "input_rows": metrics.input_rows,
            "retained_rows": metrics.retained_rows,
            "rejected_rows": metrics.rejected_rows,
            "rejection_reasons": dict(sorted(metrics.rejection_counts.items())),
            "missing_label_observations": metrics.missing_label_observations,
            "unverified_label_observations": metrics.unverified_label_observations,
            "unresolved_vocabulary": metrics.unverified_label_observations > 0,
            "grouping": grouping,
        },
    )
    _write_json(publish_dir / "labels.json", label_map.to_dict())


def prepare(
    archive_path: Path,
    output_dir: Path,
    *,
    source: SourceSpec = WAMM_SOURCE,
) -> PrepareResult:
    """Verify a compressed WAMM archive and publish a complete M1 handoff."""
    archive_path = archive_path.resolve()
    output_dir = output_dir.absolute()

    if output_dir.exists() or output_dir.is_symlink():
        raise PreparationError(
            "prepare_output",
            "output_dir_exists",
            "Output directory already exists; supply a fresh output directory.",
        )

    try:
        output_dir.parent.mkdir(parents=True, exist_ok=True)
        staging_ctx = tempfile.TemporaryDirectory(
            prefix=f".staging-{output_dir.name}-",
            dir=output_dir.parent,
        )
    except OSError as exc:
        raise PreparationError(
            "prepare_output",
            "unusable_output_path",
            f"Cannot reserve staging beside output directory: {type(exc).__name__}",
        ) from exc

    stage = "prepare_output"
    try:
        with staging_ctx as staging_root_str:
            staging_root = Path(staging_root_str)
            scratch_dir = staging_root / "scratch"
            publish_dir = staging_root / "publish"
            scratch_dir.mkdir()
            publish_dir.mkdir()

            staged_archive = scratch_dir / "archive.db.xz"
            hashes = stage_and_verify_archive(
                archive_path,
                staged_archive,
                expected_git_blob=source.expected_git_blob,
            )

            scratch_db = scratch_dir / "source.db"
            extract_xz_to_sqlite(staged_archive, scratch_db)

            stage = "clean_rows"
            label_map, source_to_class_id = build_label_map(source.label_mapping)
            layout, metrics = _scan_and_clean_rows(
                scratch_db,
                publish_dir / "cleaned_rows.jsonl",
                source=source,
                archive_sha256=hashes.sha256,
                source_to_class_id=source_to_class_id,
            )
            _validate_metrics(metrics, label_map)
            stage = "group_rows"
            grouping = group_rows(
                publish_dir / "cleaned_rows.jsonl",
                publish_dir / "grouped_rows.jsonl",
                tuple(entry.class_id for entry in label_map.classes),
                metrics.retained_rows,
            )
            stage = "write_reports"
            _write_reports(
                publish_dir,
                source=source,
                archive_name=archive_path.name,
                hashes=hashes,
                layout=layout,
                metrics=metrics,
                label_map=label_map,
                grouping=grouping,
            )
            stage = "handoff"
            write_handoff(publish_dir, source=source)
            stage = "prepare_output"
            # Close and remove scratch inputs before making the result visible.
            scratch_db.unlink()
            staged_archive.unlink()
            _publish(publish_dir, output_dir)

        return PrepareResult(
            output_dir=output_dir,
            input_rows=metrics.input_rows,
            retained_rows=metrics.retained_rows,
            rejected_rows=metrics.rejected_rows,
            archive_sha256=hashes.sha256,
            observed_git_blob=hashes.git_blob_sha1,
        )
    except (PreparationError, OSError) as exc:
        if isinstance(exc, OSError):
            exc = PreparationError(stage, "filesystem_error", "Could not read or write local preparation files.")
        _write_failure_record(
            output_dir,
            stage=exc.stage,
            reason=exc.reason,
            safe_message=exc.safe_message,
            source=source,
            archive_name=archive_path.name,
        )
        raise exc from None
