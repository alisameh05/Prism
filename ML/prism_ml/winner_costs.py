"""Measure and export computational and validation evidence for frozen M6 winners."""

from collections.abc import Sequence
import ctypes
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import platform
from statistics import mean, median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from typing import Any, TypedDict

import numpy as np

from core.bundle_loader import resolve_contained_file
from core.features import Preprocessor

from .baseline_jobs import fit_resource_status
from .data_prep.handoff import GroupedRows
from .data_prep.prepare import _publish
from .data_prep.wamm import PreparationError, SourceSpec
from .held_out import Predict, _load_preprocessor, _load_winner, _read_freeze, _verify_evaluation_split
from .measure_baselines import measurement_context, save_evidence
from .validation_selection import SCORING_PROTOCOL, TIMING_PLAN, _sha256

STAGE = "winner_costs"
VALIDATION = "validation.json"
COMPUTATIONAL = "computational.json"
WINNER_COSTS = "winner_costs.json"
FIT_JOURNAL_FIELDS = ("status", "reason", "resources", "validation", "model_revision", "artifact")


class Sample(TypedDict):
    duration_ns: int
    request_count: int


class Timing(TypedDict):
    warmups: list[Sample]
    measured: list[Sample]


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("length", ctypes.c_ulong), ("memory_load", ctypes.c_ulong),
        ("total_phys", ctypes.c_ulonglong), ("avail_phys", ctypes.c_ulonglong),
        ("total_page_file", ctypes.c_ulonglong), ("avail_page_file", ctypes.c_ulonglong),
        ("total_virtual", ctypes.c_ulonglong), ("avail_virtual", ctypes.c_ulonglong),
        ("avail_extended_virtual", ctypes.c_ulonglong),
    ]


def _physical_ram(system: str) -> tuple[int, str, bool]:
    if system == "Windows":
        kernel = ctypes.WinDLL("kernel32")
        memory_kib = ctypes.c_ulonglong()
        read_memory = kernel.GetPhysicallyInstalledSystemMemory
        read_memory.argtypes = [ctypes.POINTER(ctypes.c_ulonglong)]
        read_memory.restype = ctypes.c_int
        if read_memory(ctypes.byref(memory_kib)) and memory_kib.value:
            return memory_kib.value * 1024, "GetPhysicallyInstalledSystemMemory", True
        status = _MemoryStatus(length=ctypes.sizeof(_MemoryStatus))
        read_status = kernel.GlobalMemoryStatusEx
        read_status.argtypes = [ctypes.POINTER(_MemoryStatus)]
        read_status.restype = ctypes.c_int
        if read_status(ctypes.byref(status)):
            return int(status.total_phys), "GlobalMemoryStatusEx", False
    elif system == "Linux":
        with Path("/proc/meminfo").open(encoding="ascii") as entries:
            for entry in entries:
                if entry.startswith("MemTotal:"):
                    return int(entry.split()[1]) * 1024, "MemTotal", False
    elif system == "Darwin":
        return int(subprocess.check_output(["sysctl", "-n", "hw.memsize"])), "hw.memsize", True
    raise PreparationError(STAGE, "hardware_unavailable", "Could not identify physical RAM for timing evidence.")


def _timing_conditions() -> tuple[dict[str, Any], dict[str, Any]]:
    environment = measurement_context(None)["environment"]
    if environment["thread_settings"] != TIMING_PLAN["thread_settings"]:
        raise PreparationError(STAGE, "thread_settings_mismatch", "The timing worker did not start with the frozen thread settings.")
    system = environment["system"]
    ram, ram_source, installed = _physical_ram(system)
    if ram <= 0:
        raise PreparationError(STAGE, "hardware_unavailable", "Could not identify physical RAM for timing evidence.")
    if system == "Windows":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                environment["processor"] = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass  # The platform CPU identifier is also available in restricted environments.
    processor = environment["processor"] or environment["machine"]
    environment.update(processor=processor, platform=platform.platform(), physical_ram_bytes=ram, physical_ram_source=ram_source,
                       installed_ram_bytes=ram if installed else None)
    ram_kind = "installed RAM" if installed else "OS-visible physical RAM"
    conditions = {
        "hardware": f"{processor}, {ram} bytes {ram_kind}",
        "software_versions": {
            "os": environment["platform"], "python": environment["python"], "numpy": environment["numpy"],
        },
        "timing_protocol": json.dumps(TIMING_PLAN, sort_keys=True),
    }
    return conditions, environment


def _ordered_cohort(rows: GroupedRows, expected_count: int, limit: int) -> tuple[list[str], list[str]]:
    if not rows.row_ids or len(rows.row_ids) != expected_count or len(set(rows.row_ids)) != expected_count:
        raise PreparationError(STAGE, "cohort_mismatch", "Could not verify unique timing cohort members.")
    order = sorted(range(len(rows.row_ids)), key=lambda i: (
        hashlib.sha256(rows.row_ids[i].encode("utf-8")).digest(), rows.row_ids[i],
    ))[:limit]
    return [rows.row_ids[i] for i in order], [rows.request_texts[i] for i in order]


def _time_batches(
    requests: Sequence[str], batch_size: int, preprocessor: Preprocessor, predict: Predict,
    *, warmups: int, repetitions: int,
) -> Timing:
    batches = [requests[start:start + batch_size] for start in range(0, len(requests), batch_size)]
    timings: Timing = {"warmups": [], "measured": []}
    for samples, passes in ((timings["warmups"], warmups), (timings["measured"], repetitions)):
        for _ in range(passes):
            for batch in batches:
                started = perf_counter_ns()
                probabilities = predict(preprocessor.transform(batch))
                probabilities.argmax(axis=1)
                elapsed = perf_counter_ns() - started
                if elapsed <= 0 or len(probabilities) != len(batch) or not np.isfinite(probabilities).all():
                    raise PreparationError(STAGE, "timing_failed", "A timed prediction did not produce a valid observation.")
                samples.append({"duration_ns": elapsed, "request_count": len(batch)})
    return timings


def _fit_record(directory: Path, winner: dict[str, Any], conditions: dict[str, Any]) -> dict[str, Any]:
    journal = Path(winner["artifact"]["path"]).with_name("fit.json")
    try:
        payload = resolve_contained_file(directory, journal.as_posix(), missing_code="FIT_JOURNAL_MISSING").read_bytes()
        fit = json.loads(payload)
    except (OSError, ValueError):
        raise PreparationError(STAGE, "fit_mismatch", "Cannot verify the frozen winning fit journal.") from None
    resources = winner["resources"]
    if (
        fit != {key: winner[key] for key in FIT_JOURNAL_FIELDS}
        or resources["status"] != "passed"
        or fit_resource_status(resources["fit_wall_seconds"], 0, resources["peak_ram_bytes"]) != "passed"
    ):
        raise PreparationError(STAGE, "fit_mismatch", "Fit evidence differs from the winning fit recorded at selection.")
    return {
        "candidate_id": winner["candidate_id"], "model_version": winner["model_revision"],
        "settings": winner["settings"], "resources": resources, "conditions": conditions,
        "journal": {"path": journal.as_posix(), "sha256": hashlib.sha256(payload).hexdigest()},
    }


def _validation_record(
    winner: dict[str, Any], class_ids: list[str], validation: dict[str, Any], cohort: dict[str, Any],
    conditions: dict[str, Any], samples: list[Sample],
) -> dict[str, Any]:
    matrix = winner["validation"]["confusion_matrix"]
    score = winner["validation"]["macro_f1"]
    supports = [sum(row) for row in matrix]
    if (
        len(matrix) != len(class_ids)
        or any(len(row) != len(class_ids) or any(type(cell) is not int or cell < 0 for cell in row) for row in matrix)
        or supports != [validation["class_rows"][class_id] for class_id in class_ids]
        or sum(supports) != cohort["sample_count"]
        or type(score) not in (float, int) or not 0 <= score <= 1
    ):
        raise PreparationError(STAGE, "validation_mismatch", "Winning scores do not match the frozen validation cohort.")
    normal = class_ids.index("normal")
    normal_count = supports[normal]
    attack_count = sum(supports) - normal_count
    true_normals = matrix[normal][normal]
    missed_attacks = sum(row[normal] for row in matrix) - true_normals
    reasons = {}
    if not normal_count:
        reasons["false_positive_rate"] = "NO_NORMAL_SAMPLES"
    if not attack_count:
        reasons["attack_recall"] = "NO_ATTACK_SAMPLES"
    return {
        "dataset_revision": cohort["dataset_revision"], "split_id": cohort["split_id"],
        "sample_count": cohort["sample_count"], "model_version": winner["model_revision"],
        "protocol": {"class_ids": class_ids, "averaging": "macro", "undefined_class": "zero"},
        "measurement_conditions": {**conditions, "timing_sample_count": len(samples)},
        "macro_f1": score,
        "false_positive_rate": (normal_count - true_normals) / normal_count if normal_count else None,
        "attack_recall": (attack_count - missed_attacks) / attack_count if attack_count else None,
        "inference_latency_ms": mean(sample["duration_ns"] for sample in samples) / 1e6,
        "metric_reasons": reasons,
    }


def _computational_record(
    fit: dict[str, Any], model_bytes: int, conditions: dict[str, Any], cohorts: dict[str, dict[str, Any]],
    latency_samples: list[Sample], throughput_samples: list[Sample],
) -> dict[str, Any]:
    latency_ns = [sample["duration_ns"] for sample in latency_samples]
    mean_ms = mean(latency_ns) / 1e6
    elapsed_ns = sum(sample["duration_ns"] for sample in throughput_samples)
    request_count = sum(sample["request_count"] for sample in throughput_samples)
    fit_environment = fit["conditions"]["environment"]
    fit_cpu = fit_environment["processor"] or fit_environment["machine"]
    computational_conditions = {
        "hardware": f"Training fit ({fit_cpu}) and inference timing ({conditions['hardware']})",
        "software_versions": {
            "training_os": f"{fit_environment['system']} {fit_environment['release']}",
            "training_python": fit_environment["python"],
            "training_numpy": fit_environment["numpy"],
            **{f"inference_{name}": version for name, version in conditions["software_versions"].items()},
        },
        "timing_protocol": json.dumps({
            "training_fit": fit["conditions"]["method"], "training_thread_settings": fit_environment["thread_settings"],
            "inference_timing": TIMING_PLAN,
        }, sort_keys=True),
    }
    return {
        "dataset_revision": cohorts["test"]["dataset_revision"], "model_version": fit["model_version"],
        "measurement_conditions": computational_conditions,
        "metrics": {
            "training_wall_time": {
                "value": fit["resources"]["fit_wall_seconds"], "unit": "s", "cohort": cohorts["train"],
                "scope": fit["conditions"]["method"]["fit_time_includes"],
            },
            "peak_training_ram": {
                "value": fit["resources"]["peak_ram_bytes"], "unit": "bytes", "cohort": cohorts["train"],
                "scope": fit["conditions"]["method"]["scope"],
            },
            "serialized_model_size": {"value": model_bytes, "unit": "bytes"},
            "inference_latency": {
                "value": mean_ms, "unit": "ms", "cohort": cohorts["test"], "scope": TIMING_PLAN["scope"],
                "aggregates": {"mean": {"value": mean_ms}, "median": {"value": median(latency_ns) / 1e6},
                               "p95": {"value": float(np.percentile(latency_ns, 95, method="linear")) / 1e6}},
            },
            "throughput": {
                "value": request_count * 1e9 / elapsed_ns, "unit": "requests/s", "cohort": cohorts["test"],
                "scope": TIMING_PLAN["scope"],
            },
        },
    }


def _measure(
    freeze_dir: Path, freeze_id: str, handoff_dir: Path, split_dir: Path, selected_dir: Path, output: Path,
    command: Sequence[str], source: SourceSpec,
) -> None:
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise PreparationError(STAGE, "output_dir_exists", "Supply a fresh winner costs output directory.")
    if any(output.resolve().is_relative_to(path.resolve()) for path in (freeze_dir, handoff_dir, split_dir, selected_dir)):
        raise PreparationError(STAGE, "output_inside_input", "Keep winner costs evidence outside the frozen inputs.")
    freeze_dir = freeze_dir.resolve(strict=True)
    freeze = _read_freeze(freeze_dir, freeze_id, stage=STAGE)
    plan = freeze["timing_plan"]
    if plan != TIMING_PLAN or any(
        freeze["scoring_protocol"].get(key) != value for key, value in SCORING_PROTOCOL.items() if key != "held_out"
    ):
        raise PreparationError(STAGE, "protocol_mismatch", "The frozen evaluation protocols are unsupported.")
    inputs = freeze["inputs"]
    class_ids = inputs["class_order"]
    preprocessor = _load_preprocessor(selected_dir.resolve(strict=True), inputs, stage=STAGE)
    loaded = [
        _load_winner(freeze_dir, winner, len(preprocessor.feature_names), len(class_ids), stage=STAGE)
        for winner in freeze["winners"]
    ]
    fits = [_fit_record(freeze_dir, winner, freeze["measurement"]) for winner in freeze["winners"]]
    split = _verify_evaluation_split(split_dir, handoff_dir, inputs, source, stage=STAGE)
    dataset_revision = split.handoff.source_identity["wamm_revision"]
    partitions = split.manifest["partitions"]
    validation_cohort = inputs["cohorts"]["validation"]
    if any(validation_cohort[key] != partitions["validation"][key] for key in ("split_id", "rows", "class_rows")):
        raise PreparationError(STAGE, "validation_mismatch", "The validation cohort differs from the winning fits.")
    requests = {}
    timing_cohorts = {}
    for partition, reader in (("validation", split.read_validation_rows), ("test", split.read_test_rows)):
        members, texts = _ordered_cohort(reader(), partitions[partition]["rows"], plan["cohort"]["first_rows"])
        requests[partition] = texts
        timing_cohorts[partition] = {
            "split_id": split.split_ids[partition], "sample_count": len(members), "member_keys": members,
        }
    cohorts = {
        name: {"split": name, "split_id": split.split_ids[name], "sample_count": count, "dataset_revision": dataset_revision}
        for name, count in (
            ("train", inputs["cohorts"]["train"]["rows"]), ("validation", validation_cohort["rows"]),
            ("test", timing_cohorts["test"]["sample_count"]),
        )
    }
    conditions, environment = _timing_conditions()
    validation = {}
    computational = {}
    raw = {}
    for winner, model, fit in zip(freeze["winners"], loaded, fits, strict=True):
        timings = {
            name: _time_batches(requests[partition], plan[batch_key], preprocessor, model.predict,
                                warmups=plan["warmup_passes"], repetitions=plan["measured_passes"])
            for name, partition, batch_key in (
                ("validation_latency", "validation", "single_request_batch_size"),
                ("test_latency", "test", "single_request_batch_size"),
                ("test_throughput", "test", "throughput_batch_size"),
            )
        }
        family = winner["family"]
        validation[family] = _validation_record(
            winner, class_ids, validation_cohort, cohorts["validation"], conditions, timings["validation_latency"]["measured"],
        )
        computational[family] = _computational_record(
            fit, model.serialized_bytes, conditions, cohorts, timings["test_latency"]["measured"],
            timings["test_throughput"]["measured"],
        )
        raw[family] = {"fit": fit, "artifact": {**winner["artifact"], "bytes": model.serialized_bytes}, "timings": timings}

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".winner-costs-", dir=output.parent) as scratch:
        staged = Path(scratch) / "publish"
        staged.mkdir()
        save_evidence(staged / VALIDATION, {"validation": validation})
        save_evidence(staged / COMPUTATIONAL, {"computational": computational})
        save_evidence(staged / WINNER_COSTS, {
            "measurement_version": 1, "status": "complete", "command": list(command), "working_directory": str(Path.cwd()),
            "freeze_sha256": freeze_id, "selection_sha256": freeze["selection_sha256"], "inputs_id": freeze["inputs_id"],
            "split_run_id": inputs["split_run_id"], "dataset_revision": dataset_revision, "scoring_protocol": freeze["scoring_protocol"],
            "timing_plan": plan, "timing_conditions": environment, "duration_unit": "ns", "cohorts": timing_cohorts, "models": raw,
            "files": {name: _sha256(staged / name) for name in (VALIDATION, COMPUTATIONAL)},
        })
        _publish(staged, output, stage=STAGE)


def measure_winner_costs(
    freeze_dir: Path, freeze_id: str, handoff_dir: Path, split_dir: Path, selected_dir: Path, output: Path,
    command: Sequence[str], *, source: SourceSpec,
) -> None:
    """Start timing in a fresh interpreter with the frozen thread environment before NumPy loads."""
    job = {
        "paths": [str(path) for path in (freeze_dir, handoff_dir, split_dir, selected_dir, output)],
        "freeze_id": freeze_id, "command": list(command), "source": asdict(source),
    }
    try:
        worker = subprocess.run(
            [sys.executable, "-m", "prism_ml.winner_costs"],
            input=json.dumps(job), text=True, encoding="utf-8", capture_output=True, check=True,
            env={**os.environ, **TIMING_PLAN["thread_settings"], "PYTHONIOENCODING": "utf-8"},
        )
        error = json.loads(worker.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise PreparationError(STAGE, "worker_failed", "The isolated winner timing worker could not complete.") from None
    if error is not None:
        raise PreparationError(*error)


def _run_worker() -> tuple[str, str, str] | None:
    try:
        job = json.load(sys.stdin)
        freeze_dir, handoff_dir, split_dir, selected_dir, output = map(Path, job["paths"])
        source = job["source"]
        source["label_mapping"] = {label: tuple(pair) for label, pair in source["label_mapping"].items()}
        _measure(freeze_dir, job["freeze_id"], handoff_dir, split_dir, selected_dir, output, job["command"], SourceSpec(**source))
    except PreparationError as exc:
        return exc.stage, exc.reason, exc.safe_message
    except OSError:
        return STAGE, "filesystem_error", "Could not read or publish winner costs evidence."
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError, subprocess.SubprocessError):
        return STAGE, "invalid_measurement_input", "Could not measure the verified winners."
    return None


if __name__ == "__main__":
    print(json.dumps(_run_worker()))
