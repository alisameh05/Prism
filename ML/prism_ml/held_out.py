"""Score the reserved M2 cohort with the exact M6 validation winners."""

from collections.abc import Callable, Mapping, Sequence
from functools import partial
import hashlib
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, NamedTuple
from zipfile import BadZipFile

import numpy as np

from core.bundle_loader import load_shared_artifacts, read_verified_component
from core.contracts import ArtifactValidationError, ComponentRef, LabelMap
from core.features import Preprocessor
from core.metrics import classification_breakdown
from core.models import ann, decision_tree, logistic_regression

from .data_prep.prepare import _publish
from .data_prep.wamm import PreparationError, SourceSpec
from .experiments import _model_revision
from .frozen_split import VerifiedSplit, verify_split, verify_split_membership
from .measure_baselines import save_evidence
from .validation_selection import (
    FAMILIES, FREEZE_REPORT, HELD_OUT_SCORING_PROTOCOL, SELECTION_REPORT, _pick_winners, _sha256,
)

PREDICTIONS = "predictions.jsonl"
HELD_OUT = "held_out.json"
SCORING_REPORT = "scoring.json"
Predict = Callable[[np.ndarray], np.ndarray]
WinnerParams = logistic_regression.LogisticRegressionParams | decision_tree.DecisionTreeParams | ann.ANNParams
WINNER_VALIDATORS: dict[str, Callable[[Mapping[str, np.ndarray], int, int], WinnerParams]] = {
    "logistic_regression": logistic_regression.validate_logistic_regression_arrays,
    "decision_tree": decision_tree.validate_decision_tree_arrays,
    "ann": ann.validate_ann_arrays,
}


class LoadedWinner(NamedTuple):
    predict: Predict
    serialized_bytes: int


def _read_freeze(directory: Path, freeze_id: str, *, stage: str) -> dict[str, Any]:
    try:
        payload = read_verified_component(directory, ComponentRef(FREEZE_REPORT, freeze_id), missing_code="FREEZE_MISSING")
        freeze = json.loads(payload)
        selection = json.loads(read_verified_component(
            directory, ComponentRef(SELECTION_REPORT, freeze["selection_sha256"]), missing_code="SELECTION_MISSING",
        ))
        binding = ("inputs_id", "inputs", "code", "scoring_protocol", "timing_plan", "measurement")
        # The first v1 freezes predate an explicit held-out protocol field.
        scoring = freeze["scoring_protocol"]
        if (
            freeze["freeze_version"] != 1 or freeze["status"] != "complete"
            or selection["selection_version"] != 1 or selection["status"] != "scored"
            or any(freeze[key] != selection[key] for key in binding)
            or not isinstance(scoring, dict)
            or scoring.get("held_out", HELD_OUT_SCORING_PROTOCOL) != HELD_OUT_SCORING_PROTOCOL
            or freeze["winners"] != _pick_winners(selection["results"])
            or tuple(winner["family"] for winner in freeze["winners"]) != FAMILIES
        ):
            raise ValueError
    except (ArtifactValidationError, KeyError, TypeError, ValueError, RecursionError):
        raise PreparationError(stage, "freeze_mismatch", "Cannot verify the completed validation freeze.") from None
    return freeze


def _load_winner(directory: Path, winner: dict[str, Any], features: int, classes: int, *, stage: str) -> LoadedWinner:
    try:
        artifact = winner["artifact"]
        payload = read_verified_component(
            directory, ComponentRef(artifact["path"], artifact["sha256"]), missing_code="MODEL_ARTIFACT_MISSING",
        )
        if len(payload) != artifact["bytes"]:
            raise ValueError
        archive = np.load(BytesIO(payload), allow_pickle=False)
        if not isinstance(archive, np.lib.npyio.NpzFile):
            raise ValueError
        with archive:
            arrays = {name: archive[name] for name in archive.files}
        params = WINNER_VALIDATORS[winner["family"]](arrays, features, classes)
        if _model_revision(params) != winner["model_revision"]:
            raise ValueError
        if isinstance(params, logistic_regression.LogisticRegressionParams):
            predict = partial(logistic_regression.predict_proba, params=params)
        elif isinstance(params, decision_tree.DecisionTreeParams):
            predict = partial(decision_tree.predict_proba, params=params)
        else:
            predict = partial(ann.predict_proba, params=params)
        return LoadedWinner(predict, len(payload))
    except (ArtifactValidationError, OSError, KeyError, TypeError, ValueError, OverflowError, BadZipFile, EOFError):
        raise PreparationError(stage, "winner_mismatch", "Cannot verify the frozen model artifact.") from None


def _load_frozen_shared_state(directory: Path, inputs: dict[str, Any], *, stage: str) -> tuple[Preprocessor, LabelMap]:
    try:
        shared = inputs["shared"]
        preprocessor, labels = load_shared_artifacts(
            directory, ComponentRef(**shared["preprocessor"]), ComponentRef(**shared["labels"]),
            feature_schema_version=inputs["feature_schema_version"], label_schema_version=inputs["label_schema_version"],
        )
        if (
            list(preprocessor.feature_names) != inputs["feature_order"]
            or [label.class_id for label in labels.classes] != inputs["class_order"]
            or "normal" not in inputs["class_order"]
        ):
            raise ValueError
    except (ArtifactValidationError, KeyError, TypeError, ValueError):
        raise PreparationError(stage, "shared_state_mismatch", "Cannot verify the frozen preprocessing and classes.") from None
    return preprocessor, labels


def _load_preprocessor(directory: Path, inputs: dict[str, Any], *, stage: str) -> Preprocessor:
    preprocessor, _ = _load_frozen_shared_state(directory, inputs, stage=stage)
    return preprocessor


def _verify_evaluation_split(
    split_dir: Path, handoff_dir: Path, inputs: dict[str, Any], source: SourceSpec, *, stage: str,
) -> VerifiedSplit:
    split_manifest, _ = verify_split_membership(split_dir, inputs["split_run_id"])
    if (
        split_manifest["membership"] != inputs["split_membership"]
        or split_manifest["source_identity"] != inputs["source_identity"]
        or split_manifest["classes"] != inputs["class_order"]
        or {name: entry["split_id"] for name, entry in split_manifest["partitions"].items()} != inputs["split_ids"]
    ):
        raise PreparationError(stage, "split_mismatch", "The evaluation split differs from the validation freeze.")
    split = verify_split(split_dir, handoff_dir, source=source)
    if split.manifest != split_manifest:
        raise PreparationError(stage, "split_mismatch", "The evaluation split changed during verification.")
    return split


def held_out_record(
    pairs: Sequence[tuple[str, str]], class_ids: Sequence[str], *,
    dataset_revision: str, split_id: str, model_version: str,
) -> dict[str, Any]:
    """Build a v1 held-out record from one verified reference and prediction per member."""
    scores = classification_breakdown(pairs, class_ids)
    normal = class_ids.index("normal")
    counts = scores.confusion_counts
    normal_support = scores.per_class[normal].support
    attack_support = len(pairs) - normal_support
    false_alarms = normal_support - counts[normal][normal]
    missed_attacks = sum(row[normal] for row in counts) - counts[normal][normal]
    metrics = {
        "accuracy": scores.accuracy,
        "precision": scores.macro_precision,
        "recall": scores.macro_recall,
        "f1": scores.macro_f1,
        "macro_f1": scores.macro_f1,
        "weighted_f1": scores.weighted_f1,
        "attack_false_positive_rate": false_alarms / normal_support if normal_support else None,
        "attack_false_negative_rate": missed_attacks / attack_support if attack_support else None,
    }
    undefined_reasons = {
        "attack_false_positive_rate": "NO_NORMAL_SAMPLES",
        "attack_false_negative_rate": "NO_ATTACK_SAMPLES",
    }
    per_class = []
    for class_id, score in zip(class_ids, scores.per_class, strict=True):
        class_metrics = {"precision": score.precision, "recall": score.recall, "f1": score.f1}
        per_class.append({
            "class_id": class_id,
            "support": score.support,
            "metrics": class_metrics,
            "metric_reasons": {name: "UNDEFINED_METRIC" for name, value in class_metrics.items() if value is None},
        })
    return {
        "dataset_revision": dataset_revision,
        "split_id": split_id,
        "sample_count": len(pairs),
        "model_version": model_version,
        "protocol": {
            "id": HELD_OUT_SCORING_PROTOCOL["id"],
            "class_ids": list(class_ids),
            "averaging": HELD_OUT_SCORING_PROTOCOL["averaging"],
            "undefined_class": HELD_OUT_SCORING_PROTOCOL["undefined_class"],
        },
        "metrics": metrics,
        "metric_reasons": {name: undefined_reasons.get(name, "UNDEFINED_METRIC") for name, value in metrics.items() if value is None},
        "per_class": per_class,
        "confusion_matrix": {
            "class_ids": list(class_ids), "counts": [list(row) for row in counts],
            "row_shares": [list(row) for row in scores.row_shares],
        },
    }


def score_held_out(
    freeze_dir: Path, freeze_id: str, handoff_dir: Path, split_dir: Path, selected_dir: Path, output: Path,
    command: Sequence[str], *, source: SourceSpec,
) -> str:
    """Verify all identities before inference and publish the ledger and records together."""
    stage = "held_out"
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise PreparationError(stage, "output_dir_exists", "Supply a fresh held-out output directory.")
    try:
        if any(output.resolve().is_relative_to(path.resolve()) for path in (freeze_dir, handoff_dir, split_dir, selected_dir)):
            raise PreparationError(stage, "output_inside_input", "Keep held-out evidence outside the frozen inputs.")

        freeze_dir = freeze_dir.resolve(strict=True)
        freeze = _read_freeze(freeze_dir, freeze_id, stage=stage)
        inputs = freeze["inputs"]
        class_ids = inputs["class_order"]
        preprocessor = _load_preprocessor(selected_dir.resolve(strict=True), inputs, stage=stage)
        predictors = [
            _load_winner(freeze_dir, winner, len(preprocessor.feature_names), len(class_ids), stage=stage).predict
            for winner in freeze["winners"]
        ]
        split = _verify_evaluation_split(split_dir, handoff_dir, inputs, source, stage=stage)
        rows = split.read_test_rows()
        if len(rows.row_ids) != split.manifest["partitions"]["test"]["rows"] or len(set(rows.row_ids)) != len(rows.row_ids):
            raise PreparationError(stage, "test_membership_mismatch", "Cannot verify unique held-out cohort members.")

        features = preprocessor.transform(rows.request_texts)
        references = [class_ids[index] for index in rows.label_indices]
        split_id = split.split_ids["test"]
        dataset_revision = split.handoff.source_identity["wamm_revision"]
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".held-out-", dir=output.parent) as scratch:
            staged = Path(scratch) / "publish"
            staged.mkdir()
            ledger_path = staged / PREDICTIONS
            records: dict[str, Any] = {}
            with ledger_path.open("w", encoding="utf-8", newline="\n") as ledger:
                for winner, predict in zip(freeze["winners"], predictors, strict=True):
                    family, version = winner["family"], winner["model_revision"]
                    probabilities = predict(features)
                    if probabilities.shape != (len(references), len(class_ids)) or not np.isfinite(probabilities).all():
                        raise PreparationError(stage, "prediction_failed", "Invalid predictions for the frozen test cohort.")
                    pairs = list(zip(references, (class_ids[index] for index in probabilities.argmax(axis=1)), strict=True))
                    for member_key, (reference, prediction) in zip(rows.row_ids, pairs, strict=True):
                        ledger.write(json.dumps({
                            "model_id": family, "model_version": version, "split_id": split_id,
                            "member_key": member_key, "reference_class": reference, "predicted_class": prediction,
                        }, separators=(",", ":")) + "\n")
                    records[family] = held_out_record(
                        pairs, class_ids, dataset_revision=dataset_revision, split_id=split_id, model_version=version,
                    )

            save_evidence(staged / HELD_OUT, {"held_out": records})
            save_evidence(staged / SCORING_REPORT, {
                "scoring_version": 1, "status": "complete", "command": list(command), "working_directory": str(Path.cwd()),
                "freeze_sha256": freeze_id, "selection_sha256": freeze["selection_sha256"],
                "inputs_id": freeze["inputs_id"], "split_run_id": split.manifest["run_id"], "split_id": split_id,
                "source_identity": split.handoff.source_identity, "grouped_rows_sha256": split.handoff.artifact_digests[
                    split.handoff.grouped_rows_path.name
                ],
                "sample_count": len(references), "files": {name: _sha256(staged / name) for name in (PREDICTIONS, HELD_OUT)},
            })
            scoring_id = _sha256(staged / SCORING_REPORT)
            _publish(staged, output, stage=stage)
            return scoring_id
    except OSError:
        raise PreparationError(stage, "filesystem_error", "Could not read or publish held-out evidence.") from None
    except (KeyError, TypeError, ValueError, FloatingPointError, OverflowError, RecursionError, ArtifactValidationError):
        raise PreparationError(stage, "invalid_scoring_input", "Could not score the verified held-out cohort.") from None
