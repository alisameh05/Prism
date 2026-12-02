"""Verify one candidate and persist aggregate evidence from its three fits."""

from dataclasses import asdict
import json
import os
from pathlib import Path
import platform
from tempfile import NamedTemporaryFile
from typing import Any

import numpy as np

from .baseline_jobs import (
    BASELINES, FIT_LIMIT_SECONDS, PEAK_LIMIT_BYTES, PEAK_METHODS, TRAINER_MODULE,
    JobMeasurement, MeasurementRuntime, measure_job,
)
from .data_prep.wamm import PreparationError, SourceSpec, WAMM_SOURCE
from .training_pilot import resolve_candidate

_REPORT = "measurement.json"
_THREAD_SETTINGS = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "BLIS_NUM_THREADS")


def _save_report(output: Path, report: dict[str, Any]) -> None:
    with NamedTemporaryFile(dir=output, prefix=".measurement-", suffix=".tmp", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write((json.dumps(report, indent=2, allow_nan=False) + "\n").encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(output / _REPORT)
    finally:
        temporary.unlink(missing_ok=True)


def _environment() -> dict[str, Any]:
    return {
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "logical_cpus": os.cpu_count(),
        "python": platform.python_version(),
        "numpy": np.__version__,
        "thread_settings": {
            name: value for name in _THREAD_SETTINGS
            if (value := os.environ.get(name, "")).isascii() and value.isdecimal()
        },
    }


def measure_baselines(
    handoff_dir: Path, split_dir: Path, candidate_dir: Path, output: Path, *,
    source: SourceSpec = WAMM_SOURCE, runtime: MeasurementRuntime | None = None,
) -> dict[str, Any]:
    """Measure one verified candidate, preserving completed records if a later fit fails."""
    try:
        if output.is_symlink():
            raise FileExistsError
        output = output.resolve()
        if any(output.is_relative_to(path.resolve()) for path in (handoff_dir, split_dir, candidate_dir)):
            raise PreparationError("measurement", "output_inside_input", "Keep the measurement directory outside its inputs.")
        output.mkdir(parents=True)
    except FileExistsError:
        raise PreparationError("measurement", "output_dir_exists", "Supply a fresh measurement directory.") from None
    except PreparationError:
        raise
    except (OSError, RuntimeError):
        raise PreparationError("measurement", "filesystem_error", "Cannot create the local measurement directory.") from None

    fits = [
        {**asdict(baseline), **asdict(JobMeasurement())} for baseline in BASELINES
    ]
    report: dict[str, Any] = {
        "measurement_version": 1,
        "status": "in_progress",
        "within_budget": False,
        "stage": "candidate",
        "reason": None,
        "environment": _environment(),
        "method": {
            "mode": "os_process_peak" if runtime is None else "controlled_fixture",
            "clock": "perf_counter" if runtime is None else "controlled",
            "wall_time_unit": "seconds",
            "peak_ram": PEAK_METHODS.get(platform.system(), "unavailable") if runtime is None else "controlled",
            "peak_ram_unit": "bytes",
            "scope": "one_fresh_process_including_transform_and_native_threads",
            "trainer_module": TRAINER_MODULE if runtime is None else None,
        },
        "limits": {"fit_wall_seconds": FIT_LIMIT_SECONDS, "peak_ram_bytes": PEAK_LIMIT_BYTES},
        "candidate": None,
        "fits": fits,
    }
    try:
        _save_report(output, report)
        try:
            candidate = resolve_candidate(split_dir, handoff_dir, candidate_dir, source=source)
        except PreparationError as exc:
            report.update(status="failed", stage=exc.stage, reason=exc.reason)
            _save_report(output, report)
            raise

        report.update(stage="training", candidate=candidate.pilot.manifest)
        for baseline, item in zip(BASELINES, fits):
            item.update(status="running", stage="worker")
            _save_report(output, report)
            measured = measure_job(candidate, baseline, runtime)
            item.update(asdict(measured))
            if measured.status == "interrupted":
                report.update(status="interrupted", stage=measured.stage, reason="interrupted")
                break
            if measured.status == "failed" and measured.stage == "candidate":
                report.update(status="failed", stage=measured.stage, reason=measured.reason)
                break
            _save_report(output, report)
        else:
            within_budget = all(item["status"] == "passed" for item in fits)
            report.update(
                status="complete" if within_budget else "ineligible",
                within_budget=within_budget,
                stage=None if within_budget else "training",
                reason=None if within_budget else "one_or_more_fits_ineligible",
            )
        _save_report(output, report)
    except KeyboardInterrupt:
        for item in fits:
            if item["status"] == "running":
                item.update(status="interrupted", reason="interrupted")
        report.update(status="interrupted", reason="interrupted")
        _save_report(output, report)
    except OSError:
        raise PreparationError("measurement", "filesystem_error", "Cannot write the local measurement evidence.") from None
    return report
