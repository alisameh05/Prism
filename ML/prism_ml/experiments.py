"""Run and publish controlled comparisons through the offline ML CLI."""

from contextlib import closing
from dataclasses import asdict, replace
import hashlib
import json
import math
import multiprocessing
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile
import time
from typing import Any, Sequence

import numpy as np

from core import metrics
from core.models import ann as inference

from .baseline_jobs import BASELINES, process_peak_ram_bytes, resource_limit_exceeded
from .data_prep.wamm import PreparationError
from .experiment_inputs import COHORTS, ExperimentInputs, open_experiment_inputs
from .measure_baselines import measurement_context, save_evidence
from .trainers import train_ann
from .trainers.train_ann import ANNSettings

REPORT = "experiment.json"
PLOT = "loss.svg"
OPTIMIZERS = ("gradient_descent", "adam")
REPLAY_TOLERANCE = {"absolute": 1e-12, "relative": 1e-10}
_ANN_BASELINE = next(baseline for baseline in BASELINES if baseline.model_id == "ann")
DEFAULT_ANN_SETTINGS = ANNSettings(
    hidden_width=int(_ANN_BASELINE.settings["hidden_units"]),
    epochs=int(_ANN_BASELINE.settings["epochs"]),
    batch_size=int(_ANN_BASELINE.settings["batch_size"]),
    learning_rate=float(_ANN_BASELINE.settings["learning_rate"]),
    l2=float(_ANN_BASELINE.settings["l2"]),
    seed=_ANN_BASELINE.seed,
)


def _code_identity() -> dict[str, Any]:
    try:
        revision = subprocess.run(
            ("git", "rev-parse", "HEAD"), cwd=Path(__file__).parent, check=True, capture_output=True,
            text=True, timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        revision = None
    return {
        "git_revision": revision,
        "source_sha256": {
            name: hashlib.sha256(path.read_bytes()).hexdigest()
            for name, path in (
                (__name__, Path(__file__)),
                (train_ann.__name__, Path(train_ann.__file__)),
                (inference.__name__, Path(inference.__file__)),
                (metrics.__name__, Path(metrics.__file__)),
            )
        },
    }


def _fit_variant(inputs: ExperimentInputs, settings: ANNSettings, journal: Path) -> None:
    """Checkpoint both losses together for each completed epoch in an isolated fit."""
    points: list[dict[str, Any]] = []
    result: dict[str, Any] = {
        "status": "failed",
        "reason": None,
        "epochs": points,
        "validation": None,
        "resources": {"fit_wall_seconds": None, "peak_ram_bytes": None, "status": "unavailable"},
    }
    started = None
    fit_seconds = None

    def record_epoch(epoch: int, training_loss: float, validation_loss: float | None) -> None:
        points.append({"epoch": epoch, "training_loss": training_loss, "validation_loss": validation_loss})
        save_evidence(journal, {**result, "status": "running"})

    try:
        train, validation = (inputs.load_cohort(name) for name in COHORTS)
        order = tuple(inputs.manifest["class_order"])
        started = time.perf_counter()
        fitted = train_ann.fit(*train, order, settings, validation=validation, on_epoch=record_epoch)
        fit_seconds = time.perf_counter() - started
        predictions = fitted.predict_proba(validation[0]).argmax(axis=1)
        class_count = len(order)
        confusion = np.bincount(
            class_count * validation[1] + predictions, minlength=class_count**2,
        ).reshape(class_count, class_count)
        scores = metrics.classification_metrics(
            [(order[actual], order[predicted]) for actual, predicted in zip(validation[1], predictions, strict=True)],
            order, include_unrepresented=True,
        )
        result.update(status="complete", validation={
            "macro_f1": scores.macro_f1,
            "confusion_matrix": confusion.tolist(),
        })
    except KeyboardInterrupt:
        result.update(status="interrupted", reason="interrupted")
    except Exception:
        result.update(status="failed", reason="fit_or_scoring_failed" if started is not None else "input_load_failed")

    if started is not None and fit_seconds is None:
        fit_seconds = time.perf_counter() - started
    try:
        peak = process_peak_ram_bytes()
    except OSError:
        peak = None
    resources = result["resources"]
    resources.update(fit_wall_seconds=fit_seconds, peak_ram_bytes=peak)
    if resource_limit_exceeded(fit_seconds, peak):
        resources["status"] = "limit_exceeded"
        if result["status"] == "complete":
            result.update(status="limit_exceeded", reason="budget_exceeded")
    elif peak is not None and fit_seconds is not None:
        resources["status"] = "within_limits"
    else:
        resources["reason"] = "fit_not_started" if fit_seconds is None else "peak_measurement_unavailable"
        if result["status"] == "complete":
            result.update(status="incomplete", reason=resources["reason"])
    save_evidence(journal, result)


def _run_variant(
    inputs: ExperimentInputs, settings: ANNSettings, target: float, journal: Path,
) -> tuple[dict[str, Any], bool]:
    worker = multiprocessing.get_context("spawn").Process(target=_fit_variant, args=(inputs, settings, journal))
    stop_reason = None
    with closing(worker):
        try:
            worker.start()
            worker.join()
            if worker.exitcode != 0:
                stop_reason = "worker_exited"
        except KeyboardInterrupt:
            stop_reason = "interrupted"
        except OSError:
            stop_reason = "worker_unavailable"
        finally:
            if worker.is_alive():
                worker.terminate()
                worker.join()
    result = json.loads(journal.read_bytes()) if journal.is_file() else {"epochs": []}
    # A coordinator interrupt can arrive after the child commits its result.
    # Keep the terminal journal and report the interruption at the study level.
    if result.get("status") in (None, "running"):
        result.update(
            status="interrupted" if stop_reason == "interrupted" else "failed",
            reason=stop_reason or "worker_exited",
            validation=None,
            resources={
                "fit_wall_seconds": None, "peak_ram_bytes": None, "status": "unavailable",
                "reason": "worker_did_not_report",
            },
        )
    epochs = result["epochs"]
    first = next((point["epoch"] for point in epochs if point["validation_loss"] <= target), None)
    status = "incomplete"
    if first is not None:
        status = "reached"
    elif len(epochs) == settings.epochs:
        status = "unreached"
    result["convergence"] = {"first_epoch": first, "status": status}
    return result, stop_reason == "interrupted" or result["status"] == "interrupted"


def _make_plot(output: Path, report: dict[str, Any]) -> None:
    from matplotlib.backends.backend_svg import FigureCanvasSVG
    from matplotlib.figure import Figure
    from matplotlib.ticker import MaxNLocator

    figure = Figure(figsize=(10, 5), layout="constrained")
    FigureCanvasSVG(figure)
    axes = figure.subplots()
    colors = {"gradient_descent": "#19558A", "adam": "#A43D18"}
    for optimizer, variant in report["variants"].items():
        epochs = variant["epochs"]
        if not epochs:
            continue
        label = "Gradient descent" if optimizer == "gradient_descent" else "Adam"
        for cohort, style in (("training", "-"), ("validation", "--")):
            axes.plot(
                [point["epoch"] for point in epochs], [point[f"{cohort}_loss"] for point in epochs],
                label=f"{label} · {cohort}", color=colors[optimizer], linestyle=style, marker=".",
            )
    target = report["protocol"]["convergence"]["target"]
    axes.axhline(target, label=f"Validation target ({target:g})", color="#555555", linestyle=":")
    status = "" if report["status"] == "complete" else " (incomplete comparison)"
    axes.set(title=f"ANN optimizer comparison{status}", xlabel="Epoch", ylabel="Mean cross-entropy + L2 penalty (nats)")
    axes.set_xlim(0.75, report["fixed_settings"]["epochs"] + 0.25)
    axes.xaxis.set_major_locator(MaxNLocator(integer=True))
    axes.grid(alpha=0.2)
    axes.legend(loc="upper left", bbox_to_anchor=(1.01, 1))
    with NamedTemporaryFile(dir=output.parent, suffix=".svg", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        figure.savefig(temporary)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)


def run_ann_optimizer_study(
    inputs_dir: Path, inputs_id: str, output: Path, settings: ANNSettings, target: float, command: Sequence[str],
) -> dict[str, Any]:
    """Compare optimizers with the same predeclared inputs and effective controls."""
    if not math.isfinite(target) or target <= 0:
        raise PreparationError("experiment", "invalid_target", "Supply a finite positive validation-loss target.")
    inputs = open_experiment_inputs(inputs_dir, inputs_id)
    for name in COHORTS:
        inputs.load_cohort(name)

    fixed = asdict(settings)
    del fixed["optimizer"]
    effective_batch_size = min(settings.batch_size or inputs.manifest["cohorts"]["train"]["rows"],
                               inputs.manifest["cohorts"]["train"]["rows"])
    conditions = measurement_context(None)
    conditions["method"].update(
        scope="fresh_process_per_variant_peak_includes_input_loading_and_scoring",
        trainer_module=train_ann.__name__,
        fit_time_includes="training, epoch loss evaluation and checkpoint writes",
    )
    report: dict[str, Any] = {
        "experiment_version": 1,
        "study": "ann-optimizers",
        "model_id": "ann",
        "status": "incomplete",
        "reason": "study_in_progress",
        "command": list(command),
        "working_directory": str(Path.cwd()),
        "inputs_id": inputs.identity,
        "inputs": inputs.manifest,
        "code": _code_identity(),
        "changed_variable": "optimizer",
        "fixed_settings": {**fixed, "effective_batch_size": effective_batch_size, "hidden_activation": "relu"},
        "protocol": {
            "initialization": "Same NumPy PCG64 seed, normal weights with He hidden and fan-in output scaling, zero biases.",
            "batch_order": "Same source order for full batches, same seeded permutation each epoch for mini-batches.",
            "loss": "Mean cohort cross-entropy plus L2 times squared weight norm divided by twice the training row count.",
            "convergence": {"target": target, "rule": "First completed epoch with validation loss <= target."},
            "macro_f1": "Mean per-class F1 in class_order. Use 0 when actual plus predicted support is 0.",
            "prediction": "Argmax in class_order, with ties going to the first class.",
            "confusion_matrix": "Actual rows and predicted columns, both in class_order.",
            "replay_tolerance": REPLAY_TOLERANCE,
        },
        "measurement": conditions,
        "variants": {
            optimizer: {
                "status": "pending",
                "optimizer_settings": train_ann.optimizer_settings(optimizer),
                "checkpoint": f"{optimizer}.json",
                "epochs": [],
            }
            for optimizer in OPTIMIZERS
        },
        "plot": None,
    }

    try:
        from matplotlib import __version__ as matplotlib_version
    except ImportError:
        raise PreparationError("experiment", "plotter_unavailable", "Install Prism with the notebooks extra for plotting.") from None
    conditions["environment"]["matplotlib"] = matplotlib_version
    try:
        output.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise PreparationError("experiment", "output_dir_exists", "Supply a fresh output directory.") from None
    except OSError:
        raise PreparationError("experiment", "output_unavailable", "Cannot create the experiment output directory.") from None

    try:
        save_evidence(output / REPORT, report)
        interrupted = False
        for optimizer, variant in report["variants"].items():
            variant["status"] = "running"
            save_evidence(output / REPORT, report)
            journal = output / variant["checkpoint"]
            result, interrupted = _run_variant(inputs, replace(settings, optimizer=optimizer), target, journal)
            variant.update(result)
            save_evidence(journal, {key: value for key, value in variant.items() if key != "checkpoint"})
            save_evidence(output / REPORT, report)
            if interrupted:
                break
        for variant in report["variants"].values():
            if variant["status"] == "pending":
                variant.update(status="skipped", reason="study_interrupted")
        complete = not interrupted and all(variant["status"] == "complete" for variant in report["variants"].values())
        report["status"] = "complete" if complete else "incomplete"
        report["reason"] = "study_interrupted" if interrupted else None if complete else "variant_incomplete"
        if any(variant["epochs"] for variant in report["variants"].values()):
            try:
                _make_plot(output / PLOT, report)
                report["plot"] = PLOT
            except (OSError, RuntimeError, ValueError, KeyboardInterrupt):
                report.update(status="incomplete", reason="plot_failed")
        save_evidence(output / REPORT, report)
    except OSError:
        raise PreparationError("experiment", "publication_failed", "Cannot publish experiment evidence.") from None
    return report
