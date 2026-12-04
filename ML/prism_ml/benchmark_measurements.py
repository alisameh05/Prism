"""Verify v1 measurement scope and independently reduce the recorded samples."""

import hashlib
import json
from typing import Any

from .benchmark_classification import STAGE, rebuild_classification
from .data_prep.wamm import PreparationError
from .validation_selection import TIMING_PLAN

RAM_SOURCES = {
    "Windows": {"GetPhysicallyInstalledSystemMemory": True, "GlobalMemoryStatusEx": False},
    "Linux": {"MemTotal": False},
    "Darwin": {"hw.memsize": True},
}


def _checked_samples(
    timing: dict[str, Any], sample_count: int, batch_size: int, plan: dict[str, Any],
) -> list[dict[str, int]]:
    per_pass = [min(batch_size, sample_count - start) for start in range(0, sample_count, batch_size)]
    for phase, repeat in (("warmups", plan["warmup_passes"]), ("measured", plan["measured_passes"])):
        expected = per_pass * repeat
        observations = timing[phase]
        if not expected or len(observations) != len(expected) or any(
            entry.keys() != {"duration_ns", "request_count"}
            or type(entry["duration_ns"]) is not int or entry["duration_ns"] <= 0
            or type(entry["request_count"]) is not int or entry["request_count"] != count
            for entry, count in zip(observations, expected, strict=True)
        ):
            raise PreparationError(STAGE, "timing_samples_mismatch", "Raw timings do not match the frozen sampling protocol.")
    return timing["measured"]


def _latency(samples: list[dict[str, int]]) -> dict[str, dict[str, float]]:
    durations = sorted(sample["duration_ns"] for sample in samples)
    middle = len(durations) // 2
    median_ns = durations[middle] if len(durations) % 2 else (durations[middle - 1] + durations[middle]) / 2
    # Linear interpolation uses the nearer endpoint to preserve the v1 floating-point result.
    rank = (len(durations) - 1) * 0.95
    lower_index = int(rank)
    lower = durations[lower_index]
    upper = durations[min(lower_index + 1, len(durations) - 1)]
    fraction = rank - lower_index
    gap = upper - lower
    p95_ns = lower + gap * fraction if fraction < 0.5 else upper - gap * (1 - fraction)
    return {
        "mean": {"value": (sum(durations) / len(durations)) / 1e6},
        "median": {"value": median_ns / 1e6},
        "p95": {"value": p95_ns / 1e6},
    }


def rebuild_measurements(
    raw: dict[str, Any], freeze: dict[str, Any], member_keys: dict[str, tuple[str, ...]],
    fits: dict[str, dict[str, Any]], models: dict[str, dict[str, Any]], inference_os: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Check the raw measurement journals against the freeze, then rebuild v1 records."""
    inputs = freeze["inputs"]
    plan = freeze["timing_plan"]
    environment = raw["timing_conditions"]
    system = environment["system"]
    release = environment["release"]
    os_prefix = "macOS-" if system == "Darwin" else f"{system}-{release}-"
    # Earlier v1 journals only retained system and release. They can still
    # corroborate the OS built into the export, except for the Darwin version.
    actual_os = environment.get("platform", inference_os)
    if (
        plan != TIMING_PLAN or raw["timing_plan"] != plan or raw["duration_unit"] != "ns"
        or environment["thread_settings"] != plan["thread_settings"]
        or type(environment["physical_ram_bytes"]) is not int or environment["physical_ram_bytes"] <= 0
        or not isinstance(actual_os, str) or not actual_os.startswith(os_prefix) or actual_os != inference_os
        or any(not isinstance(environment[key], str) or not environment[key].strip()
               for key in ("processor", "python", "numpy", "release"))
    ):
        raise PreparationError(STAGE, "timing_conditions_mismatch", "Raw timing conditions differ from the frozen protocol.")
    ram = environment["physical_ram_bytes"]
    installed = RAM_SOURCES.get(system, {}).get(environment["physical_ram_source"])
    if installed is None or environment["installed_ram_bytes"] != (ram if installed else None):
        raise PreparationError(STAGE, "timing_conditions_mismatch", "Recorded physical RAM readings are inconsistent.")
    ram_kind = "installed RAM" if installed else "OS-visible physical RAM"
    conditions = {
        "hardware": f"{environment['processor']}, {ram} bytes {ram_kind}",
        "software_versions": {"os": actual_os, "python": environment["python"], "numpy": environment["numpy"]},
        "timing_protocol": json.dumps(plan, sort_keys=True),
    }
    split_ids = inputs["split_ids"]
    dataset_revision = inputs["source_identity"]["wamm_revision"]
    timed_counts = {}
    if raw["cohorts"].keys() != member_keys.keys() or raw["models"].keys() != fits.keys():
        raise PreparationError(STAGE, "measurement_mismatch", "Measurement records do not cover the frozen cohorts and winners.")
    for split, members in member_keys.items():
        ordered = sorted(members, key=lambda key: (hashlib.sha256(key.encode()).digest(), key))
        expected_keys = ordered[:plan["cohort"]["first_rows"]]
        timed_counts[split] = len(expected_keys)
        if raw["cohorts"][split] != {
            "split_id": split_ids[split], "sample_count": len(expected_keys), "member_keys": expected_keys,
        }:
            raise PreparationError(STAGE, "timing_cohort_mismatch", "Timed members differ from the frozen ordered cohort.")
    cohorts = {
        split: {"split": split, "split_id": split_ids[split], "sample_count": count, "dataset_revision": dataset_revision}
        for split, count in (
            ("train", inputs["cohorts"]["train"]["rows"]),
            ("validation", len(member_keys["validation"])),
            ("test", timed_counts["test"]),
        )
    }
    validation = {}
    computational = {}
    for winner in freeze["winners"]:
        family = winner["family"]
        measurements = raw["models"][family]
        fit = fits[family]
        model_bytes = models[family]["bytes"]
        timings = measurements["timings"]
        validation_samples = _checked_samples(
            timings["validation_latency"], timed_counts["validation"], plan["single_request_batch_size"], plan,
        )
        latency_samples = _checked_samples(
            timings["test_latency"], timed_counts["test"], plan["single_request_batch_size"], plan,
        )
        throughput_samples = _checked_samples(
            timings["test_throughput"], timed_counts["test"], plan["throughput_batch_size"], plan,
        )
        identity = {"dataset_revision": dataset_revision, "model_version": winner["model_revision"]}
        class_ids = inputs["class_order"]
        matrix = winner["validation"]["confusion_matrix"]
        validation_support = inputs["cohorts"]["validation"]["class_rows"]
        if (
            len(matrix) != len(class_ids)
            or any(len(row) != len(class_ids) or any(type(cell) is not int or cell < 0 for cell in row) for row in matrix)
            or [sum(row) for row in matrix] != [validation_support[class_id] for class_id in class_ids]
        ):
            raise PreparationError(STAGE, "validation_mismatch", "Winning validation scores do not match the frozen cohort.")
        validation_scores, validation_detail = rebuild_classification(matrix, class_ids)
        if (
            validation_scores["metrics"]["macro_f1"] != winner["validation"]["macro_f1"]
            or validation_scores["sample_count"] != cohorts["validation"]["sample_count"]
        ):
            raise PreparationError(STAGE, "validation_mismatch", "Recorded validation scores differ from the winning fits.")
        validation_metrics = validation_scores["metrics"]
        attack_recall = validation_detail["attack_recall"]
        reasons = {}
        if validation_metrics["attack_false_positive_rate"] is None:
            reasons["false_positive_rate"] = "NO_NORMAL_SAMPLES"
        if attack_recall is None:
            reasons["attack_recall"] = "NO_ATTACK_SAMPLES"
        validation[family] = {
            **identity, "split_id": split_ids["validation"], "sample_count": cohorts["validation"]["sample_count"],
            "protocol": {"class_ids": class_ids, "averaging": "macro", "undefined_class": "zero"},
            "measurement_conditions": {**conditions, "timing_sample_count": len(validation_samples)},
            "macro_f1": validation_metrics["macro_f1"], "false_positive_rate": validation_metrics["attack_false_positive_rate"],
            "attack_recall": attack_recall, "inference_latency_ms": _latency(validation_samples)["mean"]["value"],
            "metric_reasons": reasons,
        }
        computational[family] = {
            **identity,
            **_computational(fit, model_bytes, conditions, cohorts, plan, latency_samples, throughput_samples),
        }
    return validation, computational


def _computational(
    fit: dict[str, Any], model_bytes: int, conditions: dict[str, Any],
    cohorts: dict[str, dict[str, Any]], plan: dict[str, Any],
    latency_samples: list[dict[str, int]], throughput_samples: list[dict[str, int]],
) -> dict[str, Any]:
    fit_environment = fit["conditions"]["environment"]
    fit_method = fit["conditions"]["method"]
    fit_cpu = fit_environment["processor"] or fit_environment["machine"]
    fit_resources = fit["resources"]
    latency = _latency(latency_samples)
    processed = sum(sample["request_count"] for sample in throughput_samples)
    elapsed_ns = sum(sample["duration_ns"] for sample in throughput_samples)
    return {
        "measurement_conditions": {
            "hardware": f"Training fit ({fit_cpu}) and inference timing ({conditions['hardware']})",
            "software_versions": {
                "training_os": f"{fit_environment['system']} {fit_environment['release']}",
                "training_python": fit_environment["python"], "training_numpy": fit_environment["numpy"],
                **{f"inference_{name}": version for name, version in conditions["software_versions"].items()},
            },
            "timing_protocol": json.dumps({
                "training_fit": fit_method, "training_thread_settings": fit_environment["thread_settings"],
                "inference_timing": plan,
            }, sort_keys=True),
        },
        "metrics": {
            "training_wall_time": {
                "unit": "s", "value": fit_resources["fit_wall_seconds"], "cohort": cohorts["train"],
                "scope": fit_method["fit_time_includes"],
            },
            "peak_training_ram": {
                "unit": "bytes", "value": fit_resources["peak_ram_bytes"], "cohort": cohorts["train"], "scope": fit_method["scope"],
            },
            "serialized_model_size": {"unit": "bytes", "value": model_bytes},
            "inference_latency": {
                "unit": "ms", "value": latency["mean"]["value"], "aggregates": latency,
                "cohort": cohorts["test"], "scope": plan["scope"],
            },
            "throughput": {
                "unit": "requests/s", "value": processed * 1e9 / elapsed_ns, "cohort": cohorts["test"], "scope": plan["scope"],
            },
        },
    }
