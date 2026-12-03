"""Prepare verified cohorts and evaluate models for the binary learning milestone."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import tempfile
from typing import Any

import numpy as np
from numpy.typing import NDArray

from core.contracts import ArtifactValidationError
from core.features import Preprocessor

from .binary_ann import evaluate_binary_ann
from .binary_metrics import BINARY_CLASS_ORDER as BINARY_CLASS_ORDER
from .binary_metrics import binary_validation_metrics
from .data_prep.handoff import GroupedRows
from .data_prep.prepare import _publish
from .data_prep.wamm import PreparationError, SourceSpec, WAMM_SOURCE
from .frozen_split import verify_split
from .trainers.train_binary_lr import (
    BinaryLogisticSettings,
    check_binary_logistic_gradient,
    fit_binary_logistic,
)
from .trainers.train_tree import DecisionTreeFit, DecisionTreeSettings, fit as fit_tree
from .training_pilot import resolve_split_candidate

BINARY_INPUTS_REPORT = "binary_inputs.json"
BINARY_LOGISTIC_REPORT = "binary_logistic_regression.json"
BINARY_DECISION_TREE_REPORT = "binary_decision_tree.json"
BINARY_MILESTONE_REPORT = "binary_milestone_evidence.json"
BINARY_DECISION_TREE_SETTINGS = DecisionTreeSettings(max_depth=8, min_samples_split=10, min_samples_leaf=5, seed=116)
_STAGE = "binary_milestone"
# M2 qualification records this candidate ID. It binds the pilot groups and the entire frozen split.
_QUALIFIED_WAMM_PILOT_ID = "c4639a2192b013ba1ee6cb117ff8995cb710fb1a89cd869c25f4586d85f9462c"


@dataclass(frozen=True)
class BinaryCohort:
    """Features and per-row binary targets in the same M1 source order."""

    features: NDArray[np.float64]
    targets: NDArray[np.int64]

    def class_rows(self) -> dict[str, int]:
        counts = np.bincount(self.targets, minlength=len(BINARY_CLASS_ORDER))
        return dict(zip(BINARY_CLASS_ORDER, map(int, counts), strict=True))


@dataclass(frozen=True)
class BinaryInputs:
    """In-memory train and validation arrays and their aggregate provenance."""

    train: BinaryCohort
    validation: BinaryCohort
    evidence: dict[str, Any]


def _binary_cohort(
    rows: GroupedRows, preprocessor: Preprocessor, targets_by_index: NDArray[np.int64],
) -> BinaryCohort:
    targets = targets_by_index[np.asarray(rows.label_indices, dtype=np.intp)]
    try:
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            features = preprocessor.transform(rows.request_texts)
    except (ValueError, FloatingPointError, OverflowError):
        raise PreparationError(_STAGE, "invalid_features", "Could not transform a verified cohort.") from None
    if not np.isfinite(features).all():
        raise PreparationError(_STAGE, "invalid_features", "Transformed cohort features must be finite.")
    return BinaryCohort(features, targets)


def load_binary_inputs(
    handoff_dir: Path, split_dir: Path, pilot_dir: Path, *, source: SourceSpec = WAMM_SOURCE,
) -> BinaryInputs:
    """Bind binary targets and the saved feature transform to the verified M2 cohorts."""
    split = verify_split(split_dir, handoff_dir, source=source)
    candidate = resolve_split_candidate(split, pilot_dir)
    pilot = candidate.pilot
    if source == WAMM_SOURCE and pilot.manifest["candidate_id"] != _QUALIFIED_WAMM_PILOT_ID:
        raise PreparationError(_STAGE, "wamm_pilot_mismatch", "Supply the qualified M2 WAMM pilot and its frozen split.")
    source_order = [entry.class_id for entry in pilot.label_map.classes]
    target_by_class = {class_id: int(class_id != "normal") for class_id in source_order}
    if set(target_by_class.values()) != {0, 1}:
        raise PreparationError(_STAGE, "missing_binary_class", "Expected normal and at least one attack class.")
    targets_by_index = np.asarray(list(target_by_class.values()), dtype=np.int64)

    validation = split.manifest["partitions"]["validation"]
    train = _binary_cohort(candidate.read_rows(), pilot.preprocessor, targets_by_index)
    valid = _binary_cohort(split.read_validation_rows(), pilot.preprocessor, targets_by_index)

    evidence = {
        "binary_inputs_version": 1,
        "source_identity": split.handoff.source_identity,
        "split_run_id": split.manifest["run_id"],
        "split_seed": split.manifest["seed"],
        "class_order": list(BINARY_CLASS_ORDER),
        "source_class_order": source_order,
        "target_by_class_id": target_by_class,
        "shared": pilot.manifest["shared"],
        "feature_schema_version": pilot.manifest["feature_schema_version"],
        "feature_dimension": pilot.manifest["feature_dimension"],
        "label_schema_version": pilot.manifest["label_schema_version"],
        "pilot": {
            "candidate_id": pilot.manifest["candidate_id"],
            "artifact_id": pilot.manifest["artifact_id"],
            "rows": pilot.manifest["rows"],
            "groups": pilot.manifest["groups"],
            "class_rows": train.class_rows(),
        },
        "validation": {
            "split_id": validation["split_id"],
            "rows": validation["rows"],
            "groups": validation["groups"],
            "class_rows": valid.class_rows(),
        },
    }
    return BinaryInputs(train, valid, evidence)


def run_binary_logistic_regression(
    inputs: BinaryInputs, settings: BinaryLogisticSettings = BinaryLogisticSettings(),
) -> dict[str, Any]:
    """Check the objective, fit on the pilot and score the frozen validation cohort."""
    try:
        gradient_check = check_binary_logistic_gradient()
    except (ValueError, FloatingPointError, OverflowError):
        raise PreparationError(
            _STAGE, "gradient_check_failed", "Could not check binary Logistic Regression gradients.",
        ) from None
    if not gradient_check.passed:
        raise PreparationError(_STAGE, "gradient_check_failed", "Central-difference error must be below 1e-5.")

    try:
        fit = fit_binary_logistic(inputs.train.features, inputs.train.targets, settings)
    except (ValueError, FloatingPointError, OverflowError):
        raise PreparationError(
            _STAGE, "logistic_fit_failed", "Could not fit binary Logistic Regression on the pilot.",
        ) from None
    try:
        predictions = fit.predict(inputs.validation.features)
        metrics = binary_validation_metrics(inputs.validation.targets, predictions)
    except (ValueError, FloatingPointError, OverflowError):
        raise PreparationError(
            _STAGE, "logistic_validation_failed", "Could not score binary Logistic Regression on validation.",
        ) from None

    validation = inputs.evidence["validation"]
    if metrics["support"] != validation["class_rows"] or sum(metrics["confusion_counts"].values()) != validation["rows"]:
        raise PreparationError(_STAGE, "validation_counts_mismatch", "Binary validation counts did not reconcile.")

    return {
        "binary_logistic_regression_version": 1,
        "model_id": "logistic_regression",
        "inputs": inputs.evidence,
        "decision_rule": "Predict malicious when sigmoid(logit) >= 0.5.",
        "settings": {
            **asdict(settings),
            "optimizer": "full_batch_gradient_descent",
            "initialization": "PCG64 normal weights and zero bias",
            "objective": "Mean binary cross-entropy + L2 * squared weight norm / (2 * train rows).",
        },
        "loss_history": fit.loss_history,
        "gradient_check": {**asdict(gradient_check), "passed": gradient_check.passed},
        "validation_metrics": metrics,
    }


def fit_binary_decision_tree(
    train: BinaryCohort, settings: DecisionTreeSettings = BINARY_DECISION_TREE_SETTINGS,
) -> DecisionTreeFit:
    """Fit the shared entropy tree on the pilot's already-derived binary targets."""
    return fit_tree(train.features, train.targets, BINARY_CLASS_ORDER, settings)


def run_binary_decision_tree(
    inputs: BinaryInputs, settings: DecisionTreeSettings = BINARY_DECISION_TREE_SETTINGS,
) -> tuple[DecisionTreeFit, dict[str, Any]]:
    """Score frozen validation and attach the verified cohort identities and settings."""
    try:
        tree = fit_binary_decision_tree(inputs.train, settings)
        predictions = tree.predict_proba(inputs.validation.features).argmax(axis=1)
        metrics = binary_validation_metrics(inputs.validation.targets, predictions)
    except (ArtifactValidationError, FloatingPointError, OverflowError, ValueError):
        raise PreparationError(_STAGE, "decision_tree_failed", "Could not fit or score the binary Decision Tree.") from None
    if metrics["support"] != inputs.evidence["validation"]["class_rows"]:
        raise PreparationError(_STAGE, "validation_counts_mismatch", "Binary validation counts did not reconcile.")

    return tree, {
        "binary_decision_tree_version": 1,
        "model_id": "decision_tree",
        "inputs": inputs.evidence,
        "settings": asdict(settings),
        "tree": {"depth": tree.depth, "node_count": tree.node_count},
        "decision_rule": {
            "routing": "Go left for feature <= threshold and right otherwise.",
            "leaf": "Predict the class with the largest training count. A tie predicts normal (class index 0).",
            "split_ties": "Equal positive gains favor the lowest feature index and then the lowest threshold.",
            "stopping": "Stop at maximum depth, a pure node, too few rows for a split or its leaves, "
                        "or when no eligible split has positive information gain. Root depth is zero.",
            "seed": "Recorded for provenance. Split search is deterministic and does not use randomness.",
        },
        "validation_metrics": metrics,
    }


def run_binary_milestone(inputs: BinaryInputs) -> dict[str, Any]:
    """Fit all three classifiers and reconcile their scores against the same verified cohort."""
    logistic = run_binary_logistic_regression(inputs)
    _, tree = run_binary_decision_tree(inputs)
    ann = evaluate_binary_ann(inputs)
    models = {
        "logistic_regression": {
            "settings": logistic["settings"],
            "decision_rule": logistic["decision_rule"],
            "training_loss": logistic["loss_history"],
            "validation_metrics": logistic["validation_metrics"],
        },
        "decision_tree": {
            "settings": tree["settings"],
            "decision_rule": tree["decision_rule"],
            "tree": tree["tree"],
            "validation_metrics": tree["validation_metrics"],
        },
        "ann": {
            "settings": {**ann.evidence["settings"], "regularization": ann.evidence["regularization"]},
            "decision_rule": ann.evidence["decision_rule"],
            "training_loss": ann.evidence["training_loss"],
            "validation_metrics": ann.validation_metrics,
        },
    }
    validation = inputs.evidence["validation"]
    for model in models.values():
        metrics = model["validation_metrics"]
        counts = metrics["confusion_counts"]
        actual_support = {"normal": counts["tn"] + counts["fp"], "malicious": counts["fn"] + counts["tp"]}
        if actual_support != validation["class_rows"] or sum(counts.values()) != validation["rows"]:
            raise PreparationError(_STAGE, "validation_counts_mismatch", "Binary validation counts did not reconcile.")

    return {
        "binary_milestone_version": 1,
        "inputs": inputs.evidence,
        "gradient_check": logistic["gradient_check"],
        "models": models,
        "multiclass_transition": {
            "logistic_regression": "Replace the single sigmoid logit with one logit per class and use softmax.",
            "decision_tree": "Count each original class at a leaf and use all classes when calculating entropy.",
            "ann": "Use one output score per original class and train against the ordered multiclass targets.",
        },
    }


def publish_binary_inputs(
    handoff_dir: Path, split_dir: Path, pilot_dir: Path, output_dir: Path, *,
    source: SourceSpec = WAMM_SOURCE, logistic_regression: bool = False, decision_tree: bool = False,
    all_models: bool = False,
) -> dict[str, Any]:
    """Publish aggregate evidence after verification and any requested fit succeeds."""
    output_dir = output_dir.absolute()
    if output_dir.exists() or output_dir.is_symlink():
        raise PreparationError(_STAGE, "output_dir_exists", "Supply a fresh output directory.")
    inputs = load_binary_inputs(handoff_dir, split_dir, pilot_dir, source=source)
    if all_models:
        reports = {BINARY_MILESTONE_REPORT: run_binary_milestone(inputs)}
    else:
        reports = {BINARY_INPUTS_REPORT: inputs.evidence}
        if logistic_regression:
            reports[BINARY_LOGISTIC_REPORT] = run_binary_logistic_regression(inputs)
        if decision_tree:
            _, reports[BINARY_DECISION_TREE_REPORT] = run_binary_decision_tree(inputs)
    try:
        output_dir.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".staging-binary-", dir=output_dir.parent) as scratch:
            staged = Path(scratch) / "publish"
            staged.mkdir()
            for filename, report in reports.items():
                payload = json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False)
                (staged / filename).write_bytes(payload.encode("ascii") + b"\n")
            _publish(staged, output_dir, stage=_STAGE)
    except (TypeError, ValueError):
        raise PreparationError(_STAGE, "invalid_evidence", "Expected finite, JSON-compatible binary evidence.") from None
    except OSError:
        raise PreparationError(_STAGE, "filesystem_error", "Could not write the binary milestone evidence.") from None
    return inputs.evidence
