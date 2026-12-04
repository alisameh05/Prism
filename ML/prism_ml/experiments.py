"""Run and publish controlled comparisons through the offline ML CLI."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import asdict, fields, replace
import hashlib
import json
import math
import multiprocessing
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile
import time
from typing import TYPE_CHECKING, Any, Sequence

import numpy as np
from numpy.typing import NDArray

from core import metrics
from core.models import ann as inference, decision_tree, logistic_regression

from .baseline_jobs import BASELINES, process_peak_ram_bytes, resource_limit_exceeded
from .data_prep.wamm import PreparationError
from .experiment_inputs import COHORTS, ExperimentInputs, open_experiment_inputs
from .measure_baselines import measurement_context, save_evidence
from .trainers import train_ann, train_lr, train_tree
from .trainers.train_ann import ANNSettings
from .trainers.train_lr import LogisticRegressionSettings
from .trainers.train_tree import DecisionTreeSettings

if TYPE_CHECKING:
    from matplotlib.figure import Figure

REPORT = "experiment.json"
PLOT = "loss.svg"
TREE_PLOT = "complexity.svg"
OPTIMIZERS = ("gradient_descent", "adam")
REPLAY_TOLERANCE = {"absolute": 1e-12, "relative": 1e-10}
LOSS_CONVENTION = "Mean cohort cross-entropy plus L2 times squared weight norm divided by twice the training row count."
SCORING_PROTOCOL = {
    "macro_f1": "Mean per-class F1 in class_order. Use 0 when actual plus predicted support is 0.",
    "prediction": "Argmax in class_order, with ties going to the first class.",
    "confusion_matrix": "Actual rows and predicted columns, both in class_order.",
    "replay_tolerance": REPLAY_TOLERANCE,
}
FitSettings = ANNSettings | LogisticRegressionSettings | DecisionTreeSettings
_ANN_BASELINE = next(baseline for baseline in BASELINES if baseline.model_id == "ann")
_LR_BASELINE = next(baseline for baseline in BASELINES if baseline.model_id == "logistic_regression")
_TREE_BASELINE = next(baseline for baseline in BASELINES if baseline.model_id == "decision_tree")
DEFAULT_ANN_SETTINGS = ANNSettings(
    hidden_width=int(_ANN_BASELINE.settings["hidden_units"]),
    epochs=int(_ANN_BASELINE.settings["epochs"]),
    batch_size=int(_ANN_BASELINE.settings["batch_size"]),
    learning_rate=float(_ANN_BASELINE.settings["learning_rate"]),
    l2=float(_ANN_BASELINE.settings["l2"]),
    seed=_ANN_BASELINE.seed,
)
DEFAULT_ANN_WIDTHS = (DEFAULT_ANN_SETTINGS.hidden_width // 2, DEFAULT_ANN_SETTINGS.hidden_width)
DEFAULT_LR_SETTINGS = LogisticRegressionSettings(
    epochs=int(_LR_BASELINE.settings["epochs"]),
    learning_rate=float(_LR_BASELINE.settings["learning_rate"]),
    l2=float(_LR_BASELINE.settings["l2"]),
    seed=_LR_BASELINE.seed,
)
DEFAULT_TREE_SETTINGS = DecisionTreeSettings(
    max_depth=int(_TREE_BASELINE.settings["max_depth"]),
    min_samples_split=int(_TREE_BASELINE.settings["min_samples_split"]),
    min_samples_leaf=int(_TREE_BASELINE.settings["min_samples_leaf"]),
    seed=_TREE_BASELINE.seed,
)
DEFAULT_TREE_DEPTHS = (4, DEFAULT_TREE_SETTINGS.max_depth, 12, 16, 20)
DEFAULT_TREE_SPLITS = (DEFAULT_TREE_SETTINGS.min_samples_split, 25, 50, 100)


def _code_identity(*sources: tuple[str, str]) -> dict[str, Any]:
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
            name: hashlib.sha256(Path(path).read_bytes()).hexdigest()
            for name, path in (
                (__name__, __file__),
                (train_ann.__name__, train_ann.__file__),
                (inference.__name__, inference.__file__),
                (metrics.__name__, metrics.__file__),
                *sources,
            )
        },
    }


def _model_revision(
    params: inference.ANNParams | logistic_regression.LogisticRegressionParams | decision_tree.DecisionTreeParams,
) -> str:
    digest = hashlib.sha256()
    for field in fields(params):
        values = np.asarray(getattr(params, field.name))
        array = values.astype("<i8" if values.dtype.kind == "i" else "<f8", copy=False)
        digest.update(json.dumps([field.name, array.shape], separators=(",", ":")).encode("utf-8"))
        digest.update(array.tobytes(order="C"))
    return f"sha256:{digest.hexdigest()}"


def _classification_scores(
    probabilities: NDArray[np.float64], labels: NDArray[np.int64], order: tuple[str, ...],
) -> dict[str, Any]:
    predictions = probabilities.argmax(axis=1)
    class_count = len(order)
    confusion = np.bincount(class_count * labels + predictions, minlength=class_count**2).reshape(
        class_count, class_count,
    )
    scores = metrics.classification_metrics(
        [(order[actual], order[predicted]) for actual, predicted in zip(labels, predictions, strict=True)],
        order, include_unrepresented=True,
    )
    return {"macro_f1": scores.macro_f1, "confusion_matrix": confusion.tolist()}


def _fit_variant(inputs: ExperimentInputs, settings: FitSettings, journal: Path, batch_order_seed: int | None) -> None:
    """Fit in isolation and checkpoint available measurements."""
    points: list[dict[str, Any]] = []
    result: dict[str, Any] = {
        "status": "failed",
        "reason": None,
        "validation": None,
        "resources": {"fit_wall_seconds": None, "peak_ram_bytes": None, "status": "unavailable"},
    }
    if not isinstance(settings, DecisionTreeSettings):
        result["epochs"] = points
    started = None
    fit_seconds = None

    def record_epoch(epoch: int, training_loss: float, validation_loss: float | None) -> None:
        points.append({"epoch": epoch, "training_loss": training_loss, "validation_loss": validation_loss})
        save_evidence(journal, {**result, "status": "running"})

    try:
        train, validation = (inputs.load_cohort(name) for name in COHORTS)
        order = tuple(inputs.manifest["class_order"])
        started = time.perf_counter()
        if isinstance(settings, ANNSettings):
            fitted: train_ann.ANNFit | train_lr.LogisticRegressionFit | train_tree.DecisionTreeFit = train_ann.fit(
                *train, order, settings, validation=validation, on_epoch=record_epoch, batch_order_seed=batch_order_seed,
            )
        elif isinstance(settings, LogisticRegressionSettings):
            fitted = train_lr.fit(*train, order, settings, validation=validation, on_epoch=record_epoch)
        else:
            fitted = train_tree.fit(*train, order, settings)
        fit_seconds = time.perf_counter() - started
        validation_scores = _classification_scores(fitted.predict_proba(validation[0]), validation[1], order)
        model_revision = _model_revision(fitted.params)
        if isinstance(fitted, train_tree.DecisionTreeFit):
            training_scores = _classification_scores(fitted.predict_proba(train[0]), train[1], order)
            result.update(training=training_scores, structure={
                "depth": fitted.depth,
                "node_count": fitted.node_count,
                "leaf_count": int(np.count_nonzero(fitted.params.left_child == -1)),
            })
        result.update(
            status="complete", model_revision=model_revision, validation=validation_scores,
        )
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
    inputs: ExperimentInputs, settings: FitSettings, journal: Path, batch_order_seed: int | None,
) -> tuple[dict[str, Any], bool]:
    worker = multiprocessing.get_context("spawn").Process(
        target=_fit_variant, args=(inputs, settings, journal, batch_order_seed),
    )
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
    result = json.loads(journal.read_bytes()) if journal.is_file() else {}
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
    return result, stop_reason == "interrupted" or result["status"] == "interrupted"


def _convergence(epochs: list[dict[str, Any]], planned_epochs: int, target: float) -> dict[str, Any]:
    first = next((point["epoch"] for point in epochs if point["validation_loss"] <= target), None)
    status = "incomplete"
    if first is not None:
        status = "reached"
    elif len(epochs) == planned_epochs:
        status = "unreached"
    return {"first_epoch": first, "status": status}


def _plot_losses(
    output: Path, series: Sequence[tuple[str, list[dict[str, Any]]]], *,
    title: str, planned_epochs: int, target: float | None = None,
) -> None:
    from matplotlib.backends.backend_svg import FigureCanvasSVG
    from matplotlib.figure import Figure
    from matplotlib.ticker import MaxNLocator

    figure = Figure(figsize=(10, 5), layout="constrained")
    FigureCanvasSVG(figure)
    axes = figure.subplots()
    for (label, epochs), color in zip(series, ("#19558A", "#A43D18"), strict=True):
        if not epochs:
            continue
        for cohort, style in (("training", "-"), ("validation", "--")):
            axes.plot(
                [point["epoch"] for point in epochs], [point[f"{cohort}_loss"] for point in epochs],
                label=f"{label} · {cohort}", color=color, linestyle=style, marker=".",
            )
    if target is not None:
        axes.axhline(target, label=f"Validation target ({target:g})", color="#555555", linestyle=":")
    axes.set(title=title, xlabel="Epoch", ylabel="Mean cross-entropy + L2 penalty (nats)")
    axes.set_xlim(0.75, planned_epochs + 0.25)
    axes.xaxis.set_major_locator(MaxNLocator(integer=True))
    axes.grid(alpha=0.2)
    axes.legend(loc="upper left", bbox_to_anchor=(1.01, 1))
    _save_svg(figure, output)


def _save_svg(figure: Figure, output: Path) -> None:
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

    fixed = asdict(settings)
    del fixed["optimizer"]
    train_rows = inputs.manifest["cohorts"]["train"]["rows"]
    effective_batch_size = min(settings.batch_size or train_rows, train_rows)
    report: dict[str, Any] = {
        **_study_context(inputs, command),
        "study": "ann-optimizers",
        "model_id": "ann",
        "code": _code_identity(),
        "changed_variable": "optimizer",
        "fixed_settings": {**fixed, "effective_batch_size": effective_batch_size, "hidden_activation": "relu"},
        "protocol": {
            "initialization": "Same NumPy PCG64 seed, normal weights with He hidden and fan-in output scaling, zero biases.",
            "batch_order": "Same source order for full batches, same seeded permutation each epoch for mini-batches.",
            "loss": LOSS_CONVENTION,
            "convergence": {"target": target, "rule": "First completed epoch with validation loss <= target."},
            **SCORING_PROTOCOL,
        },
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
    report["measurement"]["method"]["trainer_module"] = train_ann.__name__
    variants = {optimizer: replace(settings, optimizer=optimizer) for optimizer in OPTIMIZERS}
    return _publish_study(inputs, output, report, variants, _plot_optimizers, convergence_target=target)


def run_l2_study(
    inputs_dir: Path, inputs_id: str, output: Path, positive_l2: float, lr_epochs: int, ann_epochs: int,
    command: Sequence[str],
) -> dict[str, Any]:
    """Compare zero and one declared positive weight penalty within each model."""
    if not math.isfinite(positive_l2) or positive_l2 <= 0:
        raise PreparationError("experiment", "invalid_l2", "Supply a finite positive L2 coefficient.")
    try:
        lr_settings = replace(DEFAULT_LR_SETTINGS, epochs=lr_epochs, l2=0.0)
        ann_settings = replace(
            DEFAULT_ANN_SETTINGS, epochs=ann_epochs, l2=0.0, optimizer=str(_ANN_BASELINE.settings["optimizer"]),
        )
    except ValueError as exc:
        raise PreparationError("experiment", "invalid_settings", str(exc)) from None

    inputs = open_experiment_inputs(inputs_dir, inputs_id)
    report: dict[str, Any] = {
        **_study_context(inputs, command),
        "study": "l2-regularization",
        "code": _code_identity(
            (train_lr.__name__, train_lr.__file__), (logistic_regression.__name__, logistic_regression.__file__),
        ),
        "changed_variable": "l2",
        "protocol": {
            "l2_values": [0.0, positive_l2],
            "controls": "Within each model, use the same inputs, optimizer, seed, starting parameters and batch order.",
            "loss": LOSS_CONVENTION,
            "penalty": "Weight matrices only. Both cohorts add the same penalty at a given epoch. Biases are excluded.",
            "gap": "Validation loss minus training loss after the final completed epoch. The common penalty cancels.",
            "delta": "Positive L2 minus zero L2 for each final metric within the same model.",
            **SCORING_PROTOCOL,
        },
        "comparisons": {},
        "variants": {},
    }
    variants: dict[str, FitSettings] = {}
    train_rows = inputs.manifest["cohorts"]["train"]["rows"]
    for model, title, settings, batch_size, optimizer_settings, trainer in (
        ("logistic_regression", "Logistic Regression", lr_settings, train_rows, {}, train_lr),
        ("ann", "ANN", ann_settings, min(ann_settings.batch_size or train_rows, train_rows),
         train_ann.optimizer_settings(ann_settings.optimizer), train_ann),
    ):
        pair = {level: f"{model}-{level}" for level in ("zero", "positive")}
        report["comparisons"][model] = {
            "title": title, "variants": pair, "trainer_module": trainer.__name__, "plot": None, "final": None,
        }
        for level, coefficient in (("zero", 0.0), ("positive", positive_l2)):
            name = pair[level]
            variant = replace(settings, l2=coefficient)
            variants[name] = variant
            effective_settings = {**asdict(variant), "effective_batch_size": batch_size}
            if isinstance(variant, ANNSettings):
                effective_settings["hidden_activation"] = "relu"
            report["variants"][name] = {
                "status": "pending", "settings": effective_settings, "optimizer_settings": optimizer_settings,
                "checkpoint": f"{name}.json", "epochs": [],
            }
    return _publish_study(inputs, output, report, variants, _publish_l2_results)


def run_ann_width_study(
    inputs_dir: Path, inputs_id: str, output: Path, widths: Sequence[int], epochs: int, batch_size: int,
    command: Sequence[str],
) -> dict[str, Any]:
    """Compare two declared ANN widths using the same epoch budget and batch order."""
    if len(widths) != 2 or len(set(widths)) != 2 or any(type(width) is not int or width < 1 for width in widths):
        raise PreparationError("experiment", "invalid_widths", "Supply two distinct positive hidden widths.")
    try:
        base = replace(
            DEFAULT_ANN_SETTINGS, epochs=epochs, batch_size=batch_size, optimizer=str(_ANN_BASELINE.settings["optimizer"]),
        )
    except ValueError as exc:
        raise PreparationError("experiment", "invalid_settings", str(exc)) from None
    variants = {f"width-{width}": replace(base, hidden_width=width) for width in widths}
    inputs = open_experiment_inputs(inputs_dir, inputs_id)
    train_rows = inputs.manifest["cohorts"]["train"]["rows"]
    fixed = asdict(base)
    del fixed["hidden_width"]
    fixed.update(
        effective_batch_size=min(base.batch_size or train_rows, train_rows),
        hidden_activation="relu",
        batch_order_seed=base.seed,
    )
    report: dict[str, Any] = {
        **_study_context(inputs, command),
        "study": "ann-widths",
        "model_id": "ann",
        "code": _code_identity(),
        "changed_variable": "hidden_width",
        "fixed_settings": fixed,
        "protocol": {
            "hidden_widths": list(widths),
            "initialization": "Same NumPy PCG64 seed and initialization rule for each shape. "
                              "Normal weights with He hidden and fan-in output scaling, zero biases.",
            "batch_order": "Source order for full batches. For mini-batches, identical per-epoch permutations from "
                           "a separate NumPy PCG64 stream using batch_order_seed with SeedSequence spawn key [0].",
            "stopping": "Run each width for the declared number of epochs with no early stopping.",
            "loss": LOSS_CONVENTION,
            **SCORING_PROTOCOL,
        },
        "variants": {
            name: {
                "status": "pending",
                "settings": {**fixed, "hidden_width": settings.hidden_width},
                "optimizer_settings": train_ann.optimizer_settings(settings.optimizer),
                "checkpoint": f"{name}.json",
                "epochs": [],
            }
            for name, settings in variants.items()
        },
        "plot": None,
    }
    report["measurement"]["method"]["trainer_module"] = train_ann.__name__
    return _publish_study(inputs, output, report, variants, _plot_ann_widths, batch_order_seed=base.seed)


def run_tree_complexity_study(
    inputs_dir: Path, inputs_id: str, output: Path, depths: Sequence[int], split_sizes: Sequence[int],
    command: Sequence[str],
) -> dict[str, Any]:
    """Vary one configured tree limit at a time from the M2 baseline."""
    base = DEFAULT_TREE_SETTINGS
    fixed = asdict(base)
    sweeps = {}
    variants: dict[str, DecisionTreeSettings] = {}
    for field, prefix, candidates, minimum in (
        ("max_depth", "depth", depths, 0),
        ("min_samples_split", "split", split_sizes, 2),
    ):
        if (
            len(candidates) < 2
            or any(type(value) is not int or value < minimum for value in candidates)
            or len(set(candidates)) != len(candidates)
        ):
            raise PreparationError(
                "experiment", "invalid_tree_candidates",
                f"Supply at least two distinct {field} integers >= {minimum}.",
            )
        del fixed[field]
        names = [f"{prefix}-{value}" for value in candidates]
        sweeps[field] = {
            "candidates": list(candidates),
            "fixed_limits": {"min_samples_split": base.min_samples_split} if field == "max_depth" else {
                "max_depth": base.max_depth,
            },
            "variants": names,
        }
        for name, value in zip(names, candidates, strict=True):
            variants[name] = (
                replace(base, max_depth=value) if field == "max_depth" else replace(base, min_samples_split=value)
            )

    inputs = open_experiment_inputs(inputs_dir, inputs_id)
    report: dict[str, Any] = {
        **_study_context(inputs, command),
        "study": "tree-complexity",
        "model_id": "decision_tree",
        "code": _code_identity(
            (train_tree.__name__, train_tree.__file__), (decision_tree.__name__, decision_tree.__file__),
        ),
        "changed_variable": ["max_depth", "min_samples_split"],
        "fixed_settings": fixed,
        "sweeps": sweeps,
        "protocol": {
            "split_ties": "Equal positive information gain favors the lowest feature index, then lowest threshold.",
            "depth": "Longest path from root to leaf in edges. A root-only tree has depth zero.",
            "controls": "Use the same training features, labels and frozen validation cohort for every fit.",
            "plot_x": "Realized node count. Coincident points represent separate variants.",
            **SCORING_PROTOCOL,
        },
        "variants": {
            name: {"status": "pending", "settings": asdict(settings), "checkpoint": f"{name}.json"}
            for name, settings in variants.items()
        },
        "plot": None,
    }
    report["measurement"]["method"].update(trainer_module=train_tree.__name__, fit_time_includes="training only")
    return _publish_study(inputs, output, report, variants, _plot_tree_complexity)


def _study_context(inputs: ExperimentInputs, command: Sequence[str]) -> dict[str, Any]:
    conditions = measurement_context(None)
    conditions["method"].update(
        scope="fresh_process_per_variant_peak_includes_input_loading_and_scoring",
        fit_time_includes="training, epoch loss evaluation and checkpoint writes",
    )
    return {
        "experiment_version": 1,
        "status": "incomplete",
        "reason": "study_in_progress",
        "command": list(command),
        "working_directory": str(Path.cwd()),
        "inputs_id": inputs.identity,
        "inputs": inputs.manifest,
        "measurement": conditions,
    }


def _title(title: str, complete: bool) -> str:
    return title if complete else f"{title} (incomplete comparison)"


def _plot_optimizers(output: Path, report: dict[str, Any]) -> None:
    _plot_losses(
        output / PLOT,
        [("Gradient descent", report["variants"]["gradient_descent"]["epochs"]),
         ("Adam", report["variants"]["adam"]["epochs"])],
        title=_title("ANN optimizer comparison", report["status"] == "complete"),
        planned_epochs=report["fixed_settings"]["epochs"], target=report["protocol"]["convergence"]["target"],
    )
    report["plot"] = PLOT


def _plot_ann_widths(output: Path, report: dict[str, Any]) -> None:
    _plot_losses(
        output / PLOT,
        [(f"Width {variant['settings']['hidden_width']}", variant["epochs"]) for variant in report["variants"].values()],
        title=_title("ANN loss by hidden width", report["status"] == "complete"),
        planned_epochs=report["fixed_settings"]["epochs"],
    )
    report["plot"] = PLOT


def _plot_tree_complexity(output: Path, report: dict[str, Any]) -> None:
    from matplotlib.backends.backend_svg import FigureCanvasSVG
    from matplotlib.figure import Figure
    from matplotlib.ticker import MaxNLocator

    figure = Figure(figsize=(10, 4.5), layout="constrained")
    FigureCanvasSVG(figure)
    figure.suptitle(_title("Decision Tree depth and complexity", report["status"] == "complete"))
    for axes, field, title in zip(
        figure.subplots(1, 2, sharey=True),
        ("max_depth", "min_samples_split"),
        ("Maximum depth sweep", "Minimum split size sweep"),
        strict=True,
    ):
        sweep = report["sweeps"][field]
        variants = [report["variants"][name] for name in sweep["variants"] if "structure" in report["variants"][name]]
        nodes = [variant["structure"]["node_count"] for variant in variants]
        for cohort, label, marker, color in (
            ("training", "Training", "o", "#19558A"),
            ("validation", "Validation", "x", "#A43D18"),
        ):
            axes.plot(
                nodes, [variant[cohort]["macro_f1"] for variant in variants],
                label=label, marker=marker, markerfacecolor="none", color=color, linestyle="none",
                gid=f"{field}-{cohort}",
            )
        axes.set(title=title, xlabel="Realized node count", ylim=(-0.04, 1.04))
        axes.xaxis.set_major_locator(MaxNLocator(integer=True))
        axes.grid(alpha=0.2)
        axes.legend()
    figure.axes[0].set_ylabel("Macro F1")
    _save_svg(figure, output / TREE_PLOT)
    report["plot"] = TREE_PLOT


def _publish_l2_results(output: Path, report: dict[str, Any]) -> None:
    variants = report["variants"]
    pairs = {
        model: tuple(variants[comparison["variants"][level]] for level in ("zero", "positive"))
        for model, comparison in report["comparisons"].items()
    }
    for model, comparison in report["comparisons"].items():
        zero, positive = pairs[model]
        if zero["status"] == positive["status"] == "complete":
            final = {}
            for level, variant in (("zero", zero), ("positive", positive)):
                point = variant["epochs"][-1]
                final[level] = {
                    "loss_gap": point["validation_loss"] - point["training_loss"],
                    "validation_macro_f1": variant["validation"]["macro_f1"],
                }
            delta = {metric: final["positive"][metric] - value for metric, value in final["zero"].items()}
            comparison["final"] = {"epoch": zero["epochs"][-1]["epoch"], **final, "positive_minus_zero": delta}

    for model, comparison in report["comparisons"].items():
        pair = pairs[model]
        if not any(variant["epochs"] for variant in pair):
            continue
        plot = f"{model}-loss.svg"
        _plot_losses(
            output / plot,
            [(f"L2 = {variant['settings']['l2']}", variant["epochs"]) for variant in pair],
            title=_title(f"{comparison['title']} L2 comparison", comparison["final"] is not None),
            planned_epochs=pair[0]["settings"]["epochs"],
        )
        comparison["plot"] = plot


def _publish_study(
    inputs: ExperimentInputs, output: Path, report: dict[str, Any], settings: Mapping[str, FitSettings],
    publish_results: Callable[[Path, dict[str, Any]], None], *,
    convergence_target: float | None = None, batch_order_seed: int | None = None,
) -> dict[str, Any]:
    for name in COHORTS:
        inputs.load_cohort(name)

    try:
        from matplotlib import __version__ as matplotlib_version
    except ImportError:
        raise PreparationError("experiment", "plotter_unavailable", "Install Prism with the notebooks extra for plotting.") from None
    report["measurement"]["environment"]["matplotlib"] = matplotlib_version
    try:
        output.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise PreparationError("experiment", "output_dir_exists", "Supply a fresh output directory.") from None
    except OSError:
        raise PreparationError("experiment", "output_unavailable", "Cannot create the experiment output directory.") from None

    try:
        save_evidence(output / REPORT, report)
        interrupted = False
        for name, variant in report["variants"].items():
            variant["status"] = "running"
            save_evidence(output / REPORT, report)
            journal = output / variant["checkpoint"]
            result, interrupted = _run_variant(inputs, settings[name], journal, batch_order_seed)
            if convergence_target is not None:
                planned_epochs = report["fixed_settings"]["epochs"]
                result["convergence"] = _convergence(result.get("epochs", []), planned_epochs, convergence_target)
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
        if any(variant.get("epochs") or variant.get("structure") for variant in report["variants"].values()):
            try:
                publish_results(output, report)
            except (OSError, RuntimeError, ValueError, KeyboardInterrupt):
                report.update(status="incomplete", reason="plot_failed")
        save_evidence(output / REPORT, report)
    except OSError:
        raise PreparationError("experiment", "publication_failed", "Cannot publish experiment evidence.") from None
    return report
