"""Qualify the largest measured training subset and verify its handoff."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from typing import Any

from .baseline_jobs import BASELINES, MeasurementRuntime, fit_resource_status, resource_limit_exceeded
from .data_prep.prepare import _publish
from .data_prep.wamm import PreparationError, SourceSpec, WAMM_SOURCE
from .frozen_split import VerifiedSplit, _identity, _json_bytes, verify_split
from .measure_baselines import MEASUREMENT_REPORT, measure_candidate, measurement_context, save_evidence
from .training_pilot import (
    CANDIDATE_MANIFEST, ResolvedCandidate, _publish_candidate, _select_candidate, resolve_split_candidate,
)

_LOG = "training_budget_log.json"
_SELECTED = "selected"
_HANDOFF = "selected_subset.json"
_BASELINES = [asdict(baseline) for baseline in BASELINES]
_STAGING = {
    "version": 1,
    "start": "verified_pilot",
    "grow": "double_pilot_actual_rows_then_double_target_capped_at_train_capacity",
    "reduce": "halve_pilot_actual_rows_then_halve_target_rounded_down_to_one",
    "progress": "skip_repeated_membership_or_actual_rows_outside_stage_direction",
    "stop": "grow_until_capacity_or_ineligible_reduce_while_over_limit",
    "selection": "largest_passing_actual_rows_first_measured_if_tied",
}


@dataclass(frozen=True)
class VerifiedSelectedSubset:
    """Qualified handoff and the candidate that supplies the frozen model inputs."""

    candidate: ResolvedCandidate
    handoff: dict[str, Any]
    split: VerifiedSplit


def _attempt(stage: str, target: int) -> dict[str, Any]:
    return {
        "stage": stage, "target_rows": target, "actual_rows": None,
        "candidate_id": None, "candidate": None, "fits": [],
        "status": "preparing", "reason": None,
    }


def _fits_pass(attempt: dict[str, Any]) -> bool:
    fits = attempt["fits"]
    if attempt["status"] != "complete" or len(fits) != len(_BASELINES):
        return False
    for fit, baseline in zip(fits, _BASELINES):
        if not isinstance(fit, dict) or fit.get("status") != "passed":
            return False
        if any(fit.get(key) != value for key, value in baseline.items()):
            return False
        seconds, preprocess, peak = (fit.get(key) for key in ("fit_wall_seconds", "preprocess_wall_seconds", "peak_ram_bytes"))
        if fit_resource_status(seconds, preprocess, peak) != "passed":
            return False
    return True


def _selected_attempt(log: dict[str, Any]) -> int | None:
    eligible = (index for index, attempt in enumerate(log["attempts"]) if _fits_pass(attempt))
    return max(eligible, key=lambda index: log["attempts"][index]["actual_rows"], default=None)


def _selection(attempt: dict[str, Any], index: int) -> dict[str, Any]:
    return {"attempt": index + 1, "candidate_id": attempt["candidate_id"], "actual_rows": attempt["actual_rows"]}


def _attempt_dir(output: Path, index: int) -> Path:
    return output / "attempts" / str(index + 1)


def _measure_attempt(
    attempt: dict[str, Any], candidate: ResolvedCandidate, attempt_dir: Path,
    output: Path, log: dict[str, Any], runtime: MeasurementRuntime | None,
) -> None:
    evidence = candidate.pilot.manifest
    attempt.update(candidate=evidence, candidate_id=evidence["candidate_id"], actual_rows=evidence["rows"], status="measuring")
    measurement_dir = attempt_dir / "measurement"
    attempt["measurement"] = (measurement_dir / MEASUREMENT_REPORT).relative_to(output).as_posix()
    save_evidence(output / _LOG, log)
    report = measure_candidate(candidate, measurement_dir, runtime)
    attempt.update(status=report["status"], reason=report["reason"], fits=report["fits"])


def _over_limit(attempt: dict[str, Any]) -> bool:
    return attempt["status"] == "ineligible" and any(
        resource_limit_exceeded(fit["fit_wall_seconds"], fit["peak_ram_bytes"]) for fit in attempt["fits"]
    )


def _resize(
    split: VerifiedSplit, output: Path, log: dict[str, Any], runtime: MeasurementRuntime | None,
) -> str:
    pilot = log["attempts"][0]
    if _fits_pass(pilot):
        stage = "grow"
    elif _over_limit(pilot):
        stage = "reduce"
    else:
        return pilot["reason"] or "pilot_ineligible"

    capacity = log["train_capacity_rows"]
    last_rows = pilot["actual_rows"]
    target = last_rows
    seen = {pilot["candidate_id"]}
    while (stage == "grow" and target < capacity) or (stage == "reduce" and target > 1):
        target = min(target * 2, capacity) if stage == "grow" else max(target // 2, 1)
        attempt_dir = _attempt_dir(output, len(log["attempts"]))
        attempt = _attempt(stage, target)
        log["attempts"].append(attempt)
        save_evidence(output / _LOG, log)
        selection = _select_candidate(split, target)
        candidate_id = selection.candidate_id(split.split_ids["train"])
        attempt.update(candidate_id=candidate_id, actual_rows=selection.rows)
        progresses = selection.rows > last_rows if stage == "grow" else selection.rows < last_rows
        if candidate_id in seen or not progresses:
            reason = "candidate_already_measured" if candidate_id in seen else "actual_rows_outside_stage_direction"
            attempt.update(status="skipped", reason=reason)
            continue

        candidate = _publish_candidate(split, selection, attempt_dir / "candidate")
        _measure_attempt(attempt, candidate, attempt_dir, output, log, runtime)
        last_rows = selection.rows
        seen.add(candidate_id)
        if attempt["status"] == "interrupted":
            return "interrupted"
        if stage == "grow" and not _fits_pass(attempt):
            return "growth_candidate_ineligible"
        if stage == "reduce" and not _over_limit(attempt):
            return "smaller_candidate_passed" if _fits_pass(attempt) else "reduced_candidate_ineligible"
        if stage == "grow" and last_rows == capacity:
            return "training_capacity_reached"
    return "training_capacity_reached" if stage == "grow" else "reduction_targets_exhausted"


def _handoff(log: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    return {
        "selected_subset_version": 1,
        "budget_log_canonical_sha256": _identity(log),
        "measurement_mode": log["method"]["mode"],
        "pilot": log["pilot"],
        "candidate": candidate,
        "authoritative_preprocessor": candidate["shared"]["preprocessor"],
    }


def _commit_selected(
    output: Path, split: VerifiedSplit, log: dict[str, Any], directory: Path, candidate: dict[str, Any],
) -> None:
    with TemporaryDirectory(prefix=".staging-selected-", dir=output) as scratch:
        staged = Path(scratch) / _SELECTED
        staged.mkdir()
        names = [CANDIDATE_MANIFEST, candidate["membership"]["path"]]
        names.extend(ref["path"] for ref in candidate["shared"].values())
        for name in names:
            shutil.copyfile(directory / name, staged / name)
        actual = resolve_split_candidate(split, staged).pilot.manifest
        if actual != candidate:
            raise PreparationError("budget", "selected_candidate_changed", "The measured candidate changed after measurement.")
        save_evidence(staged / _HANDOFF, _handoff(log, actual))
        published = output / _SELECTED
        _publish(staged, published, stage="budget")
        try:
            save_evidence(output / _LOG, log)
        except (OSError, KeyboardInterrupt):
            published.rename(staged)
            raise


def qualify_training_budget(
    split_dir: Path, handoff_dir: Path, pilot_dir: Path, output: Path, *,
    source: SourceSpec = WAMM_SOURCE, runtime: MeasurementRuntime | None = None,
) -> dict[str, Any]:
    """Measure staged candidates and commit qualification after staging the selected export."""
    try:
        if output.exists() or output.is_symlink():
            raise FileExistsError
        output = output.resolve()
        if any(output.is_relative_to(path.resolve()) for path in (handoff_dir, split_dir, pilot_dir)):
            raise PreparationError("budget", "output_inside_input", "Keep the budget directory outside its inputs.")
        output.mkdir(parents=True)
    except FileExistsError:
        raise PreparationError("budget", "output_dir_exists", "Supply a fresh budget directory.") from None
    except (OSError, RuntimeError):
        raise PreparationError("budget", "filesystem_error", "Cannot create the budget directory.") from None

    log: dict[str, Any] = {
        "budget_log_version": 1, "status": "in_progress", "stop_reason": None,
        "split_verification": "pending", "pilot_verification": "pending",
        "split_run_id": None, "split_ids": None, "train_capacity_rows": None, "pilot": None,
        **measurement_context(runtime), "baselines": _BASELINES, "staging": _STAGING, "test_split_usage": "reserved_for_m6",
        "attempts": [], "selected": None,
    }
    log_path = output / _LOG
    split: VerifiedSplit | None = None
    try:
        save_evidence(log_path, log)
        try:
            split = verify_split(split_dir, handoff_dir, source=source)
            log.update(
                split_verification="verified", split_run_id=split.manifest["run_id"], split_ids=split.split_ids,
                train_capacity_rows=split.manifest["partitions"]["train"]["rows"],
            )
            save_evidence(log_path, log)
            pilot = resolve_split_candidate(split, pilot_dir)
            pilot.read_rows()
            log.update(pilot_verification="verified", pilot=pilot.pilot.manifest)
            attempt = _attempt("pilot", log["pilot"]["target_rows"])
            log["attempts"].append(attempt)
            _measure_attempt(attempt, pilot, _attempt_dir(output, 0), output, log, runtime)
            log["stop_reason"] = _resize(split, output, log, runtime)
        except (PreparationError, KeyboardInterrupt) as exc:
            reason = exc.reason if isinstance(exc, PreparationError) else "interrupted"
            log["stop_reason"] = reason
            for key in ("split_verification", "pilot_verification"):
                if log[key] == "pending":
                    log[key] = "interrupted" if reason == "interrupted" else "failed"
                    break
            if log["attempts"] and log["attempts"][-1]["status"] in ("preparing", "measuring"):
                log["attempts"][-1].update(status="interrupted" if reason == "interrupted" else "failed", reason=reason)

        save_evidence(log_path, log)
        best = _selected_attempt(log)
        if best is not None and split is not None:
            attempt = log["attempts"][best]
            chosen = dict(log, status="qualified", selected=_selection(attempt, best))
            try:
                directory = pilot_dir if best == 0 else _attempt_dir(output, best) / "candidate"
                _commit_selected(output, split, chosen, directory, attempt["candidate"])
                return chosen
            except (OSError, PreparationError, KeyboardInterrupt) as exc:
                log["publication_failure"] = exc.reason if isinstance(exc, PreparationError) else (
                    "interrupted" if isinstance(exc, KeyboardInterrupt) else "filesystem_error"
                )
        log["status"] = "unqualified"
        save_evidence(log_path, log)
        return log
    except OSError:
        raise PreparationError("budget", "filesystem_error", "Cannot save the training budget evidence.") from None


def _read_evidence(path: Path) -> dict[str, Any]:
    if path.is_symlink():
        raise ValueError
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError
    return data


def verify_selected_subset(
    split_dir: Path, handoff_dir: Path, pilot_dir: Path, budget_dir: Path, *,
    source: SourceSpec = WAMM_SOURCE, allow_controlled_fixture: bool = False,
) -> VerifiedSelectedSubset:
    """Load the authoritative frozen representation after checking budget and data provenance."""
    try:
        log = _read_evidence(budget_dir / _LOG)
        if log.get("status") != "qualified":
            raise PreparationError("budget", "unqualified_budget", "A qualified budget is required to load a selected subset.")
        mode = log["method"]["mode"]
        if mode not in ("os_process_peak", "controlled_fixture"):
            raise ValueError
        if mode == "controlled_fixture" and not allow_controlled_fixture:
            raise PreparationError("budget", "fixture_measurement", "The selected subset requires measured trainer evidence.")
        selected_dir = budget_dir / _SELECTED
        if selected_dir.is_symlink():
            raise ValueError
        handoff = _read_evidence(selected_dir / _HANDOFF)
        if handoff.get("budget_log_canonical_sha256") != _identity(log):
            raise ValueError
        best = _selected_attempt(log)
        if best is None or log.get("budget_log_version") != 1 or log["baselines"] != _BASELINES:
            raise ValueError
        attempt = log["attempts"][best]
        split = verify_split(split_dir, handoff_dir, source=source)
        pilot = resolve_split_candidate(split, pilot_dir)
        selected = resolve_split_candidate(split, selected_dir)
        candidate = selected.pilot.manifest
        if (
            log["split_verification"] != "verified" or log["pilot_verification"] != "verified"
            or log["split_run_id"] != split.manifest["run_id"] or log["split_ids"] != split.split_ids
            or log["pilot"] != pilot.pilot.manifest or log["attempts"][0]["candidate"] != log["pilot"]
            or attempt["candidate"] != candidate or attempt["actual_rows"] != candidate["rows"]
            or attempt["candidate_id"] != candidate["candidate_id"] or log["selected"] != _selection(attempt, best)
            or _json_bytes(handoff) != _json_bytes(_handoff(log, candidate))
        ):
            raise ValueError
        selected.read_rows()
        return VerifiedSelectedSubset(selected, handoff, split)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        raise PreparationError("budget", "invalid_selected_subset", "The selected subset and budget evidence do not match.") from None
