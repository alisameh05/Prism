"""Fit, rank and freeze one model per family using only validation scores."""

from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from functools import partial
import hashlib
import json
import multiprocessing
from pathlib import Path
import time
from typing import Any

import numpy as np

from core.bundle_loader import load_shared_artifacts
from core.contracts import ComponentRef
from core.models import decision_tree, logistic_regression

from . import experiment_inputs
from .augmentation import AugmentationSpec, load_synthetic_arrays, publish_synthetic_arrays
from .baseline_jobs import fit_resource_status, process_peak_ram_bytes, resource_limit_exceeded
from .data_prep.wamm import PreparationError
from .experiment_inputs import ExperimentInputs, open_experiment_inputs, verify_selection_inputs
from .experiments import (
    DEFAULT_ANN_SETTINGS, DEFAULT_LR_SETTINGS, DEFAULT_TREE_SETTINGS, FitSettings, _classification_scores,
    _code_identity, _model_revision,
)
from .measure_baselines import THREAD_SETTINGS, measurement_context, save_evidence
from .trainers import train_ann, train_lr, train_tree
from .trainers.train_ann import ANNSettings
from .trainers.train_lr import LogisticRegressionSettings

SELECTION_REPORT = "selection.json"
FREEZE_REPORT = "freeze.json"
HELD_OUT_SCORING_PROTOCOL = {
    "id": "m6-held-out-v1",
    "averaging": {
        "precision": "macro", "recall": "macro", "f1": "macro", "macro_f1": "macro", "weighted_f1": "weighted",
    },
    "undefined_class": "zero",
}
SCORING_PROTOCOL = {
    "score": "macro_f1",
    "reference": "frozen_validation_labels",
    "averaging": "Equal weight per class. Use 0 when actual plus predicted support is 0.",
    "prediction": "Argmax in class_order, with ties going to the first class.",
    "confusion_matrix": "Actual rows and predicted columns, both in class_order.",
    "ranking": "Highest eligible macro F1 at stored precision; first plan entry on exact ties.",
    "held_out": HELD_OUT_SCORING_PROTOCOL,
}
TIMING_PLAN: dict[str, Any] = {
    "scope": "Fitted preprocessing and prediction, excluding input loading, HTTP and storage.",
    "cohort": {
        "splits": ["validation", "test"],
        "order": "Sort M1 row IDs by SHA-256 of their UTF-8 bytes, then row ID, within each split.",
        "first_rows": 256,
    },
    "timer": "perf_counter_ns",
    "warmup_passes": 2,
    "measured_passes": 5,
    "warmups_in_aggregates": False,
    "single_request_batch_size": 1,
    "throughput_batch_size": 64,
    "percentile_method": "numpy.percentile(method='linear')",
    "thread_settings": dict.fromkeys(THREAD_SETTINGS, "1"),
}


@dataclass(frozen=True)
class Candidate:
    family: str
    variant: str
    settings: FitSettings

    @property
    def candidate_id(self) -> str:
        return f"{self.family}/{self.variant}"

    def evidence(self) -> dict[str, Any]:
        settings = asdict(self.settings)
        if isinstance(self.settings, ANNSettings):
            settings["hidden_activation"] = "relu"
            settings["batch_order_seed"] = self.settings.seed
            settings["optimizer_settings"] = train_ann.optimizer_settings(self.settings.optimizer)
        return {"candidate_id": self.candidate_id, "family": self.family, "settings": settings}


ANN_BASELINE = replace(DEFAULT_ANN_SETTINGS, optimizer="adam")
CANDIDATE_PLAN = (
    Candidate("logistic_regression", "baseline", DEFAULT_LR_SETTINGS),
    Candidate("logistic_regression", "stronger_l2", replace(DEFAULT_LR_SETTINGS, l2=1.0)),
    # The m8-v5 stronger_l2 and baseline fits scored identically, so its Logistic Regression was limited by
    # optimisation (100 full-batch epochs), not regularisation. A longer fit is the single change that tests that.
    Candidate("logistic_regression", "longer", replace(DEFAULT_LR_SETTINGS, epochs=1000)),
    Candidate("logistic_regression", "longest", replace(DEFAULT_LR_SETTINGS, epochs=3000)),
    Candidate("logistic_regression", "balanced", replace(DEFAULT_LR_SETTINGS, imbalance_treatment="balanced")),
    Candidate("decision_tree", "baseline", DEFAULT_TREE_SETTINGS),
    Candidate("decision_tree", "deeper", replace(DEFAULT_TREE_SETTINGS, max_depth=12)),
    Candidate("decision_tree", "deepest", replace(DEFAULT_TREE_SETTINGS, max_depth=16)),
    Candidate("decision_tree", "balanced", replace(DEFAULT_TREE_SETTINGS, imbalance_treatment="balanced")),
    Candidate("ann", "baseline", ANN_BASELINE),
    Candidate("ann", "narrower", replace(ANN_BASELINE, hidden_width=16)),
    Candidate("ann", "balanced", replace(ANN_BASELINE, imbalance_treatment="balanced")),
)
FAMILIES = tuple(dict.fromkeys(candidate.family for candidate in CANDIDATE_PLAN))


@dataclass(frozen=True)
class SelectionMeasurement:
    """Controlled clock and peak readings for CLI fixtures using the real trainers."""

    clock: Callable[[], float]
    peak_ram_bytes: Callable[[str], int | None]


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


SYNTHETIC_ARRAYS = "augmentation/synthetic.npz"


def _fit_candidate(
    inputs: ExperimentInputs, candidate: Candidate, directory: Path, measurement: SelectionMeasurement | None,
    synthetic: tuple[Path, dict[str, Any]] | None = None,
) -> None:
    """Measure one fit before scoring and exporting it in the same process."""
    clock = time.perf_counter if measurement is None else measurement.clock
    peak_ram = process_peak_ram_bytes if measurement is None else partial(measurement.peak_ram_bytes, candidate.candidate_id)
    resources: dict[str, Any] = {"fit_wall_seconds": None, "peak_ram_bytes": None, "status": "incomplete"}
    result: dict[str, Any] = {"status": "incomplete", "reason": None, "resources": resources}
    stage = "input_load"
    try:
        train = inputs.load_cohort("train")
        order = tuple(inputs.manifest["class_order"])
        if synthetic is not None:
            extra = load_synthetic_arrays(synthetic[0], synthetic[1], order, train[0].shape[1])
            train = (np.vstack([train[0], extra[0]]), np.concatenate([train[1], extra[1]]))
            del extra
        settings = candidate.settings
        stage = "fit"
        started = clock()
        try:
            if isinstance(settings, ANNSettings):
                fitted: train_ann.ANNFit | train_lr.LogisticRegressionFit | train_tree.DecisionTreeFit = train_ann.fit(
                    *train, order, settings, batch_order_seed=settings.seed,
                )
            elif isinstance(settings, LogisticRegressionSettings):
                fitted = train_lr.fit(*train, order, settings)
            else:
                fitted = train_tree.fit(*train, order, settings)
        finally:
            try:
                elapsed = clock() - started
                if 0 <= elapsed < float("inf"):
                    resources["fit_wall_seconds"] = elapsed
                peak = peak_ram()
                if type(peak) is int and peak > 0:
                    resources["peak_ram_bytes"] = peak
            except (OSError, ValueError):
                pass
        fit_seconds, peak_bytes = resources["fit_wall_seconds"], resources["peak_ram_bytes"]
        status = (
            "limit_exceeded" if resource_limit_exceeded(fit_seconds, peak_bytes)
            else fit_resource_status(fit_seconds, 0.0, peak_bytes)
        )
        resources["status"] = status
        if status == "passed":
            stage = "validation"
            del train
            features, labels = inputs.load_cohort("validation")
            validation = _classification_scores(fitted.predict_proba(features), labels, order)
            stage = "artifact_export"
            artifact = directory / "model.npz"
            fitted.export(artifact)
            result.update(
                status="eligible", validation=validation, model_revision=_model_revision(fitted.params),
                artifact={
                    "path": f"candidates/{candidate.candidate_id}/model.npz",
                    "sha256": _sha256(artifact),
                    "bytes": artifact.stat().st_size,
                },
            )
        elif status == "limit_exceeded":
            result.update(status="excluded", reason="budget_exceeded")
        else:
            result["reason"] = "missing_measurement"
    except KeyboardInterrupt:
        result.update(status="interrupted", reason="interrupted")
    except Exception:
        result["reason"] = f"{stage}_failed"
    save_evidence(directory / "fit.json", result)


def _run_candidate(
    inputs: ExperimentInputs, candidate: Candidate, directory: Path, measurement: SelectionMeasurement | None,
    synthetic: tuple[Path, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    worker = multiprocessing.get_context("spawn").Process(
        target=_fit_candidate, args=(inputs, candidate, directory, measurement, synthetic),
    )
    with closing(worker):
        try:
            worker.start()
            worker.join()
        except KeyboardInterrupt:
            return {"status": "interrupted", "reason": "interrupted"}
        except OSError:
            return {"status": "incomplete", "reason": "worker_unavailable"}
        finally:
            if worker.is_alive():
                worker.terminate()
                worker.join()
        if worker.exitcode != 0:
            return {"status": "incomplete", "reason": "worker_exited"}
    try:
        return json.loads((directory / "fit.json").read_bytes())
    except (OSError, ValueError):
        return {"status": "incomplete", "reason": "fit_evidence_unavailable"}


def _pick_winners(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    winners = []
    for family in FAMILIES:
        eligible = [fit for fit in results if fit["family"] == family and fit["status"] == "eligible"]
        if eligible:
            score = max(fit["validation"]["macro_f1"] for fit in eligible)
            tied = [fit for fit in eligible if fit["validation"]["macro_f1"] == score]
            winners.append({**tied[0], "tied_candidate_ids": [fit["candidate_id"] for fit in tied]})
    return winners


def select_validation_winners(
    inputs_dir: Path, inputs_id: str, split_dir: Path, selected_dir: Path, output: Path, command: Sequence[str],
    *, measurement: SelectionMeasurement | None = None, augmentation: AugmentationSpec | None = None,
) -> dict[str, Any]:
    """Publish a freeze only after all three families have a scored, eligible artifact.

    With ``augmentation`` every candidate also trains on generated rows. Validation and held-out data are untouched.
    """
    inputs = open_experiment_inputs(inputs_dir.resolve(), inputs_id)
    verified_inputs = verify_selection_inputs(inputs, split_dir, selected_dir)
    try:
        destination = output.resolve()
        if any(destination.is_relative_to(directory.resolve()) for directory in (inputs_dir, split_dir, selected_dir)):
            raise PreparationError("selection", "output_inside_input", "Keep selection evidence outside the input snapshot.")
        output.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise PreparationError("selection", "output_dir_exists", "Supply a fresh selection output directory.") from None
    except OSError:
        raise PreparationError("selection", "filesystem_error", "Cannot create the selection output directory.") from None

    conditions = measurement_context(None)
    conditions["method"].update(
        scope="fresh_process_per_candidate_through_fit_return_including_input_loading",
        fit_time_includes="M4 trainer call with training arrays only",
        trainer_module="prism_ml.trainers",
    )
    if measurement is not None:
        conditions["method"].update(mode="controlled_fixture", clock="controlled", peak_ram="controlled")
    code = _code_identity(
        (__name__, __file__),
        (experiment_inputs.__name__, experiment_inputs.__file__),
        (train_lr.__name__, train_lr.__file__),
        (train_tree.__name__, train_tree.__file__),
        (logistic_regression.__name__, logistic_regression.__file__),
        (decision_tree.__name__, decision_tree.__file__),
    )
    synthetic: tuple[Path, dict[str, Any]] | None = None
    if augmentation is not None:
        try:
            shared = verified_inputs["shared"]
            preprocessor, _ = load_shared_artifacts(
                selected_dir.resolve(strict=True), ComponentRef(**shared["preprocessor"]), ComponentRef(**shared["labels"]),
                feature_schema_version=verified_inputs["feature_schema_version"],
                label_schema_version=verified_inputs["label_schema_version"],
            )
            (output / "augmentation").mkdir()
            evidence = publish_synthetic_arrays(
                augmentation, preprocessor, verified_inputs["class_order"], output / SYNTHETIC_ARRAYS,
            )
            synthetic = (output / SYNTHETIC_ARRAYS, evidence)
        except (OSError, ValueError, KeyError, TypeError):
            raise PreparationError("selection", "augmentation_failed", "Could not generate the synthetic training rows.") from None
    binding = {
        "inputs_id": inputs.identity,
        "inputs": verified_inputs,
        "code": code,
        "scoring_protocol": SCORING_PROTOCOL,
        "timing_plan": TIMING_PLAN,
    }
    if synthetic is not None:
        binding["augmentation"] = synthetic[1]
    results: list[dict[str, Any]] = []
    report = {
        **binding,
        "selection_version": 1,
        "status": "incomplete",
        "reason": "selection_in_progress",
        "command": list(command),
        "working_directory": str(Path.cwd()),
        "measurement": conditions,
        "candidate_plan": [candidate.evidence() for candidate in CANDIDATE_PLAN],
        "results": results,
    }
    report_path = output / SELECTION_REPORT
    save_evidence(report_path, report)
    for candidate in CANDIDATE_PLAN:
        directory = output / "candidates" / candidate.candidate_id
        directory.mkdir(parents=True)
        fit = _run_candidate(inputs, candidate, directory, measurement, synthetic)
        results.append({**candidate.evidence(), **fit})
        if fit["status"] == "interrupted":
            report["reason"] = "selection_interrupted"
            save_evidence(report_path, report)
            return report
        save_evidence(report_path, report)

    winners = _pick_winners(results)
    missing = [family for family in FAMILIES if not any(winner["family"] == family for winner in winners)]
    if missing:
        report.update(reason="missing_eligible_family", missing_families=missing)
        save_evidence(report_path, report)
        return report

    for winner in winners:
        artifact = winner["artifact"]
        path = output / artifact["path"]
        if path.is_symlink() or not path.is_file() or _sha256(path) != artifact["sha256"]:
            report.update(reason="winner_artifact_mismatch", candidate_id=winner["candidate_id"])
            save_evidence(report_path, report)
            return report

    # A scored report remains valid evidence even if the final freeze cannot be written.
    report.update(status="scored", reason=None)
    save_evidence(report_path, report)
    freeze = {
        **binding,
        "freeze_version": 1,
        "status": "complete",
        "selection_sha256": _sha256(report_path),
        "measurement": conditions,
        "winners": winners,
    }
    save_evidence(output / FREEZE_REPORT, freeze)
    return freeze
