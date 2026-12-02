"""M1 WAMM archive verification, cleaning, profiling, and staged publication."""

from __future__ import annotations

from collections import Counter
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import AbstractSet, Any, Mapping

from core.contracts import LabelMap
from core.request_parser import parse_http_request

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


@dataclass(frozen=True)
class PrepareResult:
    """Summary returned after M1 archive verification and cleaning succeed."""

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
    partial_requests: int = 0
    length_min: int | None = None
    length_max: int = 0
    length_sum: int = 0
    rejection_counts: Counter[str] = None  # type: ignore[assignment]
    source_label_counts: Counter[str] = None  # type: ignore[assignment]
    retained_class_counts: Counter[str] = None  # type: ignore[assignment]
    method_counts: Counter[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        self.rejection_counts = Counter()
        self.source_label_counts = Counter()
        self.retained_class_counts = Counter()
        self.method_counts = Counter()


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
        if output_dir.exists():
            return
        output_dir.mkdir(parents=True, exist_ok=False)
        _write_json(
            output_dir / "failure_report.json",
            {
                "status": "failed",
                "stage": stage,
                "reason": reason,
                "message": safe_message,
                "source_identity": {
                    "revision": source.revision,
                    "expected_git_blob": source.expected_git_blob,
                    "archive_name": archive_name,
                },
            },
        )
    except OSError:
        return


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

                parsed = parse_http_request(request_value)
                metrics.method_counts[parsed.method] += 1
                if parsed.method == "UNKNOWN" or parsed.endpoint is None:
                    metrics.partial_requests += 1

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

    _write_json(
        publish_dir / "dataset_receipt.json",
        {
            "wamm_revision": source.revision,
            "publisher_url": source.publisher_url,
            "expected_git_blob": source.expected_git_blob,
            "observed_git_blob": hashes.git_blob_sha1,
            "archive_sha256": hashes.sha256,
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
            "partial_requests": metrics.partial_requests,
        },
    )
    _write_json(
        publish_dir / "cleaning_report.json",
        {
            "input_rows": metrics.input_rows,
            "retained_rows": metrics.retained_rows,
            "rejected_rows": metrics.rejected_rows,
            "rejection_reasons": dict(sorted(metrics.rejection_counts.items())),
            "missing_label_observations": metrics.missing_label_observations,
            "unverified_label_observations": metrics.unverified_label_observations,
            "unresolved_vocabulary": metrics.unverified_label_observations > 0,
        },
    )
    _write_json(publish_dir / "labels.json", label_map.to_dict())


def prepare(
    archive_path: Path,
    output_dir: Path,
    *,
    source: SourceSpec = WAMM_SOURCE,
) -> PrepareResult:
    """Verify a compressed WAMM archive, clean rows, profile data, and publish outputs."""
    archive_path = archive_path.resolve()
    output_dir = output_dir.resolve()

    if output_dir.exists():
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

            label_map, source_to_class_id = build_label_map(source.label_mapping)
            layout, metrics = _scan_and_clean_rows(
                scratch_db,
                publish_dir / "cleaned_rows.jsonl",
                source=source,
                archive_sha256=hashes.sha256,
                source_to_class_id=source_to_class_id,
            )
            _validate_metrics(metrics, label_map)
            _write_reports(
                publish_dir,
                source=source,
                archive_name=archive_path.name,
                hashes=hashes,
                layout=layout,
                metrics=metrics,
                label_map=label_map,
            )

            try:
                os.replace(publish_dir, output_dir)
            except OSError:
                shutil.move(str(publish_dir), str(output_dir))

        return PrepareResult(
            output_dir=output_dir,
            input_rows=metrics.input_rows,
            retained_rows=metrics.retained_rows,
            rejected_rows=metrics.rejected_rows,
            archive_sha256=hashes.sha256,
            observed_git_blob=hashes.git_blob_sha1,
        )
    except PreparationError as exc:
        _write_failure_record(
            output_dir,
            stage=exc.stage,
            reason=exc.reason,
            safe_message=exc.safe_message,
            source=source,
            archive_name=archive_path.name,
        )
        raise
