"""Run one synchronous baseline fit in an isolated, measured process."""

from collections.abc import Callable
from contextlib import closing, redirect_stderr, redirect_stdout
import ctypes
from ctypes import wintypes
from dataclasses import dataclass, replace
import importlib
import math
import multiprocessing
from multiprocessing.connection import Connection
import os
import platform
import time

import numpy as np
from numpy.typing import NDArray

from .data_prep.wamm import PreparationError
from .training_pilot import ResolvedCandidate

FIT_LIMIT_SECONDS = 1_800
PEAK_LIMIT_BYTES = 4 * 1024**3
TRAINER_MODULE = "prism_ml.baseline_trainers"
PEAK_METHODS = {
    "Windows": "GetProcessMemoryInfo.PeakWorkingSetSize",
    "Linux": "getrusage(RUSAGE_SELF).ru_maxrss_kib",
    "Darwin": "getrusage(RUSAGE_SELF).ru_maxrss_bytes",
}


@dataclass(frozen=True)
class Baseline:
    model_id: str
    seed: int
    settings: dict[str, int | float | str]
    imbalance_treatment: str = "unweighted"


BASELINES = (
    Baseline("logistic_regression", 116, {
        "optimizer": "gradient_descent", "epochs": 100, "learning_rate": 0.1, "l2": 0.01,
    }),
    Baseline("decision_tree", 116, {
        "criterion": "entropy", "max_depth": 8, "min_samples_split": 10, "min_samples_leaf": 5,
    }),
    Baseline("ann", 116, {
        "hidden_units": 32, "hidden_activation": "relu", "optimizer": "adam",
        "epochs": 30, "batch_size": 256, "learning_rate": 0.001, "l2": 0.0,
    }),
)


@dataclass(frozen=True)
class FitInput:
    candidate_id: str
    artifact_id: str
    row_ids: tuple[str, ...]
    feature_names: tuple[str, ...]
    class_order: tuple[str, ...]
    features: NDArray[np.float64]
    label_indices: NDArray[np.int64]


Fit = Callable[[FitInput, Baseline], None]


@dataclass(frozen=True)
class MeasurementRuntime:
    """Pickleable controls for a CLI fixture run through the spawned jobs."""

    fit: Fit
    clock: Callable[[], float]
    peak_ram_bytes: Callable[[Baseline], int | None]


@dataclass(frozen=True)
class JobMeasurement:
    status: str = "pending"
    stage: str | None = None
    reason: str | None = None
    preprocess_wall_seconds: float | None = None
    fit_wall_seconds: float | None = None
    peak_ram_bytes: int | None = None
    worker_pid: int | None = None


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def process_peak_ram_bytes() -> int | None:
    """Return the OS-reported peak for the current process."""
    system = platform.system()
    if system == "Windows":
        memory = _ProcessMemoryCounters()
        memory.cb = ctypes.sizeof(memory)
        current_process = ctypes.WinDLL("kernel32").GetCurrentProcess
        current_process.argtypes = []
        current_process.restype = wintypes.HANDLE
        get_memory_info = ctypes.WinDLL("psapi").GetProcessMemoryInfo
        get_memory_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessMemoryCounters), wintypes.DWORD]
        get_memory_info.restype = wintypes.BOOL
        if get_memory_info(current_process(), ctypes.byref(memory), memory.cb):
            return int(memory.PeakWorkingSetSize)
    elif system in ("Linux", "Darwin"):
        resource = importlib.import_module("resource")
        peak = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        return peak * 1024 if system == "Linux" else peak
    return None


def _load_fit(baseline: Baseline) -> Fit | None:
    try:
        module = importlib.import_module(TRAINER_MODULE)
    except ModuleNotFoundError as exc:
        if exc.name != TRAINER_MODULE:
            raise
        return None
    fit = getattr(module, f"fit_{baseline.model_id}", None)
    return fit if callable(fit) else None


def _clock_reading(clock: Callable[[], float]) -> float | None:
    try:
        value = clock()
        return value if math.isfinite(value) else None
    except Exception:
        return None


def _elapsed(clock: Callable[[], float], started: float | None) -> float | None:
    ended = _clock_reading(clock)
    if started is None or ended is None:
        return None
    seconds = ended - started
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


def _run_fit(
    sender: Connection, candidate: ResolvedCandidate, baseline: Baseline, runtime: MeasurementRuntime | None,
) -> None:
    clock = runtime.clock if runtime else time.perf_counter
    measurement = JobMeasurement("running", "candidate", worker_pid=os.getpid())
    fit_seconds: float | None = None
    fit_started: float | None = None
    preprocess_started = _clock_reading(clock)
    try:
        rows = candidate.read_rows()
        pilot = candidate.pilot
        measurement = replace(measurement, stage="preprocess")
        features = pilot.preprocessor.transform(rows.request_texts)
        labels = np.asarray(rows.label_indices, dtype=np.int64)
        features.setflags(write=False)
        labels.setflags(write=False)
        inputs = FitInput(
            pilot.manifest["candidate_id"], pilot.manifest["artifact_id"], rows.row_ids,
            pilot.preprocessor.feature_names, tuple(entry.class_id for entry in pilot.label_map.classes),
            features, labels,
        )
        measurement = replace(measurement, stage="trainer", preprocess_wall_seconds=_elapsed(clock, preprocess_started))
        del rows
        fit = runtime.fit if runtime else _load_fit(baseline)
        if fit is None:
            measurement = replace(measurement, status="incomplete", reason="trainer_unavailable")
        else:
            measurement = replace(measurement, stage="fit")
            sender.send(measurement)
            fit_started = _clock_reading(clock)
            fit(inputs, baseline)
            fit_seconds = _elapsed(clock, fit_started)
            measurement = replace(measurement, status="completed")
    except (Exception, KeyboardInterrupt, SystemExit) as exc:
        if measurement.stage == "fit":
            fit_seconds = _elapsed(clock, fit_started)
        elif measurement.stage in ("candidate", "preprocess"):
            measurement = replace(measurement, preprocess_wall_seconds=_elapsed(clock, preprocess_started))
        status, reason = (
            ("interrupted", "interrupted") if isinstance(exc, KeyboardInterrupt)
            else ("failed", f"{measurement.stage}_failed")
        )
        if measurement.stage == "candidate" and isinstance(exc, PreparationError):
            reason = exc.reason
        measurement = replace(measurement, status=status, reason=reason)

    try:
        peak = runtime.peak_ram_bytes(baseline) if runtime else process_peak_ram_bytes()
    except Exception:
        peak = None
    measured = replace(
        measurement, fit_wall_seconds=fit_seconds, peak_ram_bytes=peak if type(peak) is int and peak > 0 else None,
    )
    sender.send(_check_budget(measured))


def _check_budget(measurement: JobMeasurement) -> JobMeasurement:
    if measurement.status != "completed":
        return measurement
    status = fit_resource_status(
        measurement.fit_wall_seconds, measurement.preprocess_wall_seconds, measurement.peak_ram_bytes,
    )
    if status == "incomplete":
        return replace(measurement, status="incomplete", stage="measurement", reason="missing_measurement")
    if status == "limit_exceeded":
        return replace(measurement, status="limit_exceeded", stage="measurement", reason="budget_exceeded")
    return replace(measurement, status="passed", stage=None)


def fit_resource_status(fit: object, preprocess: object, peak: object) -> str:
    """Check resource evidence consistently for fresh jobs and saved reports."""
    if not (
        (type(fit) is int or type(fit) is float) and 0 <= fit < math.inf
        and (type(preprocess) is int or type(preprocess) is float) and 0 <= preprocess < math.inf
        and type(peak) is int and peak > 0
    ):
        return "incomplete"
    return "limit_exceeded" if resource_limit_exceeded(fit, peak) else "passed"


def resource_limit_exceeded(fit: object, peak: object) -> bool:
    """Recognize a measured overage even when another reading is unavailable."""
    return (
        ((type(fit) is int or type(fit) is float) and FIT_LIMIT_SECONDS < fit < math.inf)
        or (type(peak) is int and peak > PEAK_LIMIT_BYTES)
    )


def _quiet_worker(
    sender: Connection, candidate: ResolvedCandidate, baseline: Baseline, runtime: MeasurementRuntime | None,
) -> None:
    with sender, open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink), redirect_stderr(sink):
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)
        try:
            _run_fit(sender, candidate, baseline, runtime)
        except (EOFError, BrokenPipeError):
            pass


def measure_job(
    candidate: ResolvedCandidate, baseline: Baseline, runtime: MeasurementRuntime | None,
) -> JobMeasurement:
    """Use a fresh process so peak memory belongs to exactly one model job."""
    spawn = multiprocessing.get_context("spawn")
    receiver, sender = spawn.Pipe(duplex=False)
    worker = spawn.Process(target=_quiet_worker, args=(sender, candidate, baseline, runtime), daemon=True)
    with receiver, sender, closing(worker):
        measurement = JobMeasurement("running", "worker")
        interrupted = False
        try:
            worker.start()
            sender.close()
            measurement = replace(measurement, worker_pid=worker.pid)
            worker.join()
        except KeyboardInterrupt:
            interrupted = True
        except OSError:
            return replace(measurement, status="incomplete", reason="worker_unavailable")
        finally:
            if worker.is_alive():
                worker.terminate()
                worker.join()

        # The child sends at most two small records. Keep preprocessing evidence
        # if the process exits before it can send its final measurement.
        try:
            while receiver.poll():
                measurement = receiver.recv()
        except (EOFError, BrokenPipeError):
            pass
        if interrupted:
            return replace(measurement, status="interrupted", reason="interrupted", stage=measurement.stage or "worker")
        if worker.exitcode != 0 or measurement.status == "running":
            return replace(measurement, status="incomplete", reason="worker_exited", stage=measurement.stage or "worker")
        return measurement
