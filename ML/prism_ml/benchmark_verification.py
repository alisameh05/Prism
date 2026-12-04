"""Verify the M6 exports and publish the evidence M7 needs to assemble a bundle."""

from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from typing import Any

from core.bundle_loader import resolve_contained_file
from core.contracts import ArtifactValidationError, require_non_empty_str, require_sha256_hex

from .benchmark_classification import STAGE, rebuild_held_out
from .benchmark_measurements import rebuild_measurements
from .data_prep.prepare import _publish
from .data_prep.wamm import PreparationError, SourceSpec
from .held_out import (
    HELD_OUT, PREDICTIONS, SCORING_REPORT, _load_preprocessor, _load_winner, _read_freeze, _verify_evaluation_split,
)
from .measure_baselines import save_evidence
from .validation_selection import FREEZE_REPORT, SELECTION_REPORT, _sha256
from .winner_costs import COMPUTATIONAL, FIT_JOURNAL_FIELDS, VALIDATION, WINNER_COSTS, _fit_record

BENCHMARK = "benchmark.json"
VERIFICATION = "verification.json"


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field.")
        result[key] = value
    return result


def _invalid_constant(_: str) -> Any:
    raise ValueError("Nonfinite JSON number.")


def _read_object(data: bytes | str, *, exact: bool = False) -> dict[str, Any]:
    result = json.loads(
        data.decode("utf-8") if isinstance(data, bytes) else data,
        object_pairs_hook=_unique_object, parse_constant=_invalid_constant, parse_float=Decimal if exact else float,
    )
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object.")
    return result


def _same_json(left: Any, right: Any) -> bool:
    if isinstance(right, Decimal) and type(left) is int:
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_same_json(value, right[key]) for key, value in left.items())
    if isinstance(left, list):
        return len(left) == len(right) and all(_same_json(a, b) for a, b in zip(left, right, strict=True))
    return bool(left == right)


def _exact_record(expected: dict[str, Any]) -> dict[str, Any]:
    return _read_object(json.dumps(expected, allow_nan=False), exact=True)


def _expect_json(path: Path, expected: dict[str, Any], *, reason: str) -> None:
    # Decode decimals without first rounding them to binary floats. The expected
    # values use the numeric representations the v1 JSON exporter actually writes.
    try:
        matches = _same_json(_read_object(path.read_bytes(), exact=True), _exact_record(expected))
    except (ValueError, InvalidOperation):
        matches = False
    if not matches:
        raise PreparationError(STAGE, reason, "Exported evidence differs from the independently rebuilt record.")


def _copy_component(source: Path, destination: Path, name: str, *, digest: str | None = None) -> Path:
    original = resolve_contained_file(source.resolve(strict=True), name, missing_code="EVIDENCE_MISSING")
    copied = destination / name
    copied.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(original, copied)
    if digest is not None and _sha256(copied) != digest:
        raise PreparationError(STAGE, "evidence_digest_mismatch", "An exported file differs from its recorded SHA-256.")
    return copied


def _stage_export(
    source: Path, destination: Path, report_name: str, version_key: str,
    binding: dict[str, Any], expected_files: tuple[str, ...], *, report_digest: str | None = None, exact: bool = False,
) -> dict[str, Any]:
    report_path = _copy_component(source, destination, report_name, digest=report_digest)
    report = _read_object(report_path.read_bytes(), exact=exact)
    if (
        type(report[version_key]) is not int or report[version_key] != 1 or report["status"] != "complete"
        or any(not _same_json(report[key], value) for key, value in binding.items())
        or report["files"].keys() != set(expected_files)
    ):
        raise PreparationError(STAGE, "export_mismatch", "An incomplete export or mismatched run cannot enter the handoff.")
    for name in expected_files:
        digest = require_sha256_hex(report["files"][name], "EVIDENCE_DIGEST_INVALID", "Invalid evidence digest.")
        _copy_component(source, destination, name, digest=digest)
    return report


def _replay(report: dict[str, Any]) -> dict[str, Any]:
    command = report["command"]
    directory = report["working_directory"]
    if not isinstance(command, list) or not command or any(not isinstance(arg, str) for arg in command):
        raise ValueError("Invalid recorded command.")
    if not isinstance(directory, str) or not directory:
        raise ValueError("Invalid recorded working directory.")
    return {"command": command, "working_directory": directory}


def verify_m6_benchmark(
    freeze_dir: Path, freeze_id: str, handoff_dir: Path, split_dir: Path, selected_dir: Path, output: Path,
    *, held_out_dir: Path, scoring_id: str, costs_dir: Path, bundle_id: str, benchmark: Path | None, source: SourceSpec,
) -> None:
    """Publish only after frozen identities, predictions, measurements and the v1 benchmark agree."""
    try:
        if output.exists() or output.is_symlink():
            raise PreparationError(STAGE, "output_dir_exists", "Supply a fresh M7 handoff directory.")
        output = output.resolve()
        inputs = (freeze_dir, handoff_dir, split_dir, selected_dir, held_out_dir, costs_dir)
        if any(output.is_relative_to(directory.resolve()) for directory in inputs):
            raise PreparationError(STAGE, "output_inside_input", "Keep the M7 handoff outside the input directories.")
        require_non_empty_str(bundle_id, "BUNDLE_ID_INVALID", "A bundle ID is required.").encode("utf-8")
        require_sha256_hex(scoring_id, "SCORING_ID_INVALID", "A scoring SHA-256 is required.")
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".m6-verification-", dir=output.parent) as scratch:
            staged = Path(scratch) / "publish"
            _verify_and_stage(
                staged, output, freeze_dir, freeze_id, handoff_dir, split_dir, selected_dir,
                held_out_dir, scoring_id, costs_dir, bundle_id, benchmark, source,
            )
            _publish(staged, output, stage=STAGE)
    except OSError:
        raise PreparationError(STAGE, "filesystem_error", "Could not read or publish the M6 handoff.") from None
    except (ArtifactValidationError, KeyError, TypeError, ValueError, IndexError, OverflowError, RecursionError,
            AttributeError, InvalidOperation):
        raise PreparationError(STAGE, "invalid_verification_input", "Could not verify the supplied M6 evidence.") from None


def _verify_and_stage(
    staged: Path, output: Path, freeze_dir: Path, freeze_id: str, handoff_dir: Path, split_dir: Path,
    selected_dir: Path, held_out_dir: Path, scoring_id: str, costs_dir: Path, bundle_id: str, benchmark: Path | None,
    source: SourceSpec,
) -> None:
    selection = staged / "selection"
    shared = staged / "shared"
    scoring = staged / "held-out"
    costs = staged / "costs"
    freeze_path = _copy_component(freeze_dir, selection, FREEZE_REPORT, digest=freeze_id)
    selection_digest = require_sha256_hex(
        _read_object(freeze_path.read_bytes())["selection_sha256"], "SELECTION_DIGEST_INVALID", "Invalid selection digest.",
    )
    selection_path = _copy_component(freeze_dir, selection, SELECTION_REPORT, digest=selection_digest)
    freeze = _read_freeze(selection, freeze_id, stage=STAGE)
    inputs = freeze["inputs"]
    for ref in inputs["shared"].values():
        _copy_component(selected_dir, shared, ref["path"], digest=ref["sha256"])
    preprocessor = _load_preprocessor(shared, inputs, stage=STAGE)
    class_ids = inputs["class_order"]
    models, fits = {}, {}
    for winner in freeze["winners"]:
        family, artifact = winner["family"], winner["artifact"]
        _copy_component(freeze_dir, selection, artifact["path"], digest=artifact["sha256"])
        journal = Path(artifact["path"]).with_name("fit.json").as_posix()
        journal_path = _copy_component(freeze_dir, selection, journal)
        _expect_json(journal_path, {key: winner[key] for key in FIT_JOURNAL_FIELDS}, reason="fit_or_artifact_mismatch")
        loaded = _load_winner(selection, winner, len(preprocessor.feature_names), len(class_ids), stage=STAGE)
        fits[family] = _fit_record(selection, winner, freeze["measurement"])
        models[family] = {
            "path": f"selection/{artifact['path']}", "sha256": artifact["sha256"],
            "bytes": loaded.serialized_bytes, "model_version": winner["model_revision"],
        }
    versions = {family: model["model_version"] for family, model in models.items()}

    split = _verify_evaluation_split(split_dir, handoff_dir, inputs, source, stage=STAGE)
    test_rows = split.read_test_rows()
    references = {member: class_ids[label] for member, label in zip(test_rows.row_ids, test_rows.label_indices, strict=True)}
    if len(references) != split.manifest["partitions"]["test"]["rows"]:
        raise PreparationError(STAGE, "test_membership_mismatch", "Cannot verify unique frozen held-out members.")
    validation_members = split.read_validation_rows().row_ids
    validation_partition = split.manifest["partitions"]["validation"]
    if (
        len(set(validation_members)) != validation_partition["rows"]
        or any(inputs["cohorts"]["validation"][key] != validation_partition[key] for key in ("rows", "class_rows", "split_id"))
    ):
        raise PreparationError(STAGE, "validation_mismatch", "Cannot verify the frozen validation cohort.")
    test_split_id = split.split_ids["test"]
    dataset_revision = inputs["source_identity"]["wamm_revision"]
    binding = {
        "freeze_sha256": freeze_id, "selection_sha256": selection_digest,
        "inputs_id": freeze["inputs_id"], "split_run_id": inputs["split_run_id"],
    }
    score_report = _stage_export(held_out_dir, scoring, SCORING_REPORT, "scoring_version", {
        **binding, "split_id": test_split_id, "source_identity": split.handoff.source_identity,
        "grouped_rows_sha256": split.handoff.artifact_digests[split.handoff.grouped_rows_path.name],
        "sample_count": len(references),
    }, (PREDICTIONS, HELD_OUT), report_digest=scoring_id)
    with (scoring / PREDICTIONS).open(encoding="utf-8") as ledger:
        held_out, detail = rebuild_held_out(
            (_read_object(line) for line in ledger), references, class_ids, versions, test_split_id, dataset_revision,
        )
    _expect_json(scoring / HELD_OUT, {"held_out": held_out}, reason="held_out_mismatch")

    raw_costs = _stage_export(costs_dir, costs, WINNER_COSTS, "measurement_version", {
        **binding, "dataset_revision": dataset_revision, "scoring_protocol": freeze["scoring_protocol"],
    }, (VALIDATION, COMPUTATIONAL), exact=True)
    for winner in freeze["winners"]:
        family = winner["family"]
        measurements = raw_costs["models"][family]
        artifact = {**winner["artifact"], "bytes": models[family]["bytes"]}
        if not _same_json(measurements["fit"], _exact_record(fits[family])) or not _same_json(measurements["artifact"], artifact):
            raise PreparationError(STAGE, "fit_or_artifact_mismatch", "Raw measurements differ from the winning fit or model file.")
    old_validation = _read_object((costs / VALIDATION).read_bytes())["validation"]
    inference_os = old_validation[next(iter(versions))]["measurement_conditions"]["software_versions"]["os"]
    validation, computational = rebuild_measurements(
        raw_costs, freeze, {"test": test_rows.row_ids, "validation": validation_members},
        fits, models, inference_os,
    )
    _expect_json(costs / VALIDATION, {"validation": validation}, reason="validation_mismatch")
    _expect_json(costs / COMPUTATIONAL, {"computational": computational}, reason="computational_mismatch")

    label_map = _read_object((shared / inputs["shared"]["labels"]["path"]).read_bytes())
    expected = {
        "benchmark_schema_version": 1, "bundle_id": bundle_id, "dataset_revision": dataset_revision,
        "feature_schema_version": inputs["feature_schema_version"], "feature_names": inputs["feature_order"],
        "label_schema_version": inputs["label_schema_version"], "classes": label_map["classes"],
        "evaluation_split": "test", "split_id": test_split_id,
        "models": {family: {"model_version": version, "source": "trained"} for family, version in versions.items()},
        "validation": validation, "held_out": held_out, "computational": computational,
    }
    if benchmark is None:
        save_evidence(staged / BENCHMARK, expected)
    else:
        shutil.copyfile(benchmark, staged / BENCHMARK)
    _expect_json(staged / BENCHMARK, expected, reason="benchmark_mismatch")

    save_evidence(staged / VERIFICATION, {
        "verification_version": 1, "status": "verified", "bundle_id": bundle_id, "scoring_sha256": scoring_id, **binding,
        "source_identity": inputs["source_identity"], "split_ids": split.split_ids,
        "split_membership": inputs["split_membership"], "models": models, "held_out_details": detail,
        "files": {path.relative_to(staged).as_posix(): _sha256(path) for path in sorted(staged.rglob("*")) if path.is_file()},
        "replay": {
            "selection": _replay(_read_object(selection_path.read_bytes())),
            "held_out": _replay(score_report), "winner_costs": _replay(raw_costs),
            "verify": {
                "working_directory": str(Path.cwd()),
                "command": [
                    sys.executable, "-m", "prism_ml", "verify-m6-benchmark", "--bundle-id", bundle_id,
                    "--freeze-dir", str(output / selection.name), "--freeze-id", freeze_id,
                    "--handoff-dir", str(handoff_dir.resolve()), "--split-dir", str(split_dir.resolve()),
                    "--selected-dir", str(output / shared.name), "--held-out-dir", str(output / scoring.name),
                    "--scoring-id", scoring_id,
                    "--costs-dir", str(output / costs.name), "--benchmark", str(output / BENCHMARK),
                    "--output-dir", str(output.with_name(f"{output.name}-replay")),
                ],
            },
        },
    })
