"""Install the exact D9 artifacts from a verified M6 receipt."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from backend.config import Settings
from backend.services.registry import build_registry
from core.bundle_loader import read_verified_component
from core.calibration import BundleCalibration
from core.contracts import (
    SUPPORTED_BUNDLE_SCHEMA_VERSION, ArtifactValidationError, ComponentRef, require_sha256_hex,
)

from .benchmark_verification import BENCHMARK, VERIFICATION, _read_object, _same_json
from .bundle_evidence import EvidenceInputs, install_benchmark_evidence
from .data_prep.prepare import _publish
from .data_prep.wamm import PreparationError, SourceSpec, WAMM_SOURCE
from .held_out import SCORING_REPORT, _read_freeze
from .measure_baselines import save_evidence
from .parity_fixtures import verify_parity_fixtures, write_parity_fixtures
from .validation_selection import FREEZE_REPORT, SELECTION_REPORT, _sha256

STAGE = "export_bundle"


def _install_component(
    root: Path, files: dict[str, str], source: str, destination: Path, *, expected_digest: str | None = None,
) -> dict[str, str]:
    digest = files[source]
    if expected_digest is not None and digest != expected_digest:
        raise PreparationError(STAGE, "handoff_mismatch", "A handoff digest differs from its frozen reference.")
    destination.write_bytes(read_verified_component(root, ComponentRef(source, digest), missing_code="EVIDENCE_MISSING"))
    installed_digest = _sha256(destination)
    if installed_digest != digest:
        raise PreparationError(STAGE, "installed_digest_mismatch", "An installed file differs from its verified bytes.")
    return {"path": destination.name, "sha256": installed_digest}


def export_bundle(
    handoff_dir: Path, verification_id: str, output: Path, *,
    m5_dir: Path | None = None, m5_qualification_id: str | None = None,
    dataset_dir: Path | None = None, budget_dir: Path | None = None, source: SourceSpec = WAMM_SOURCE,
    calibration_dir: Path | None = None, calibration_id: str | None = None,
) -> None:
    """Publish a fresh bundle only after verifying the receipt and loading the staged installation."""
    try:
        handoff = handoff_dir.resolve(strict=True)
        if output.exists() or output.is_symlink():
            raise PreparationError(STAGE, "output_dir_exists", "Supply a fresh bundle output directory.")
        output = output.resolve()
        if (m5_dir is None) != (m5_qualification_id is None):
            raise PreparationError(STAGE, "m5_input_required", "Supply both the M5 evidence directory and qualification SHA-256.")
        if m5_dir is None and (dataset_dir is not None or budget_dir is not None):
            raise PreparationError(STAGE, "m5_input_required", "Supply M5 evidence when installing dataset preparation records.")
        evidence = None
        if m5_dir is not None and m5_qualification_id is not None:
            evidence = EvidenceInputs(m5_dir.resolve(strict=True), m5_qualification_id, dataset_dir, budget_dir, source)
        if any(output.is_relative_to(directory.resolve()) for directory in (handoff, m5_dir, dataset_dir, budget_dir) if directory is not None):
            raise PreparationError(STAGE, "output_inside_input", "Keep the bundle outside the input evidence directories.")

        digest = require_sha256_hex(verification_id, "VERIFICATION_ID_INVALID", "Invalid verification SHA-256.")
        receipt = _read_object(read_verified_component(
            handoff, ComponentRef(VERIFICATION, digest), missing_code="VERIFICATION_MISSING",
        ))
        if not _same_json(receipt["verification_version"], 1) or receipt["status"] != "verified":
            raise PreparationError(STAGE, "handoff_mismatch", "A verified M6 receipt is required.")

        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".m7-bundle-", dir=output.parent) as scratch:
            staged = Path(scratch) / "bundle"
            staged.mkdir()
            _stage_bundle(handoff, receipt, staged, evidence, _read_calibration_input(calibration_dir, calibration_id))
            _publish(staged, output, stage=STAGE)
    except ArtifactValidationError as exc:
        raise PreparationError(STAGE, exc.code.lower(), exc.safe_message) from None
    except PreparationError:
        raise
    except (OSError, RuntimeError):
        # Python 3.11 and 3.12 can report symlink loops from Path.resolve as RuntimeError.
        raise PreparationError(STAGE, "filesystem_error", "Could not read the verified handoff or publish the bundle.") from None
    except (AttributeError, IndexError, KeyError, OverflowError, RecursionError, TypeError, ValueError):
        raise PreparationError(STAGE, "invalid_handoff", "Could not verify the supplied M6 handoff.") from None


def _read_calibration_input(calibration_dir: Path | None, calibration_id: str | None) -> tuple[Path, BundleCalibration] | None:
    if (calibration_dir is None) != (calibration_id is None):
        raise PreparationError(STAGE, "calibration_input_required", "Supply both the calibration directory and its SHA-256.")
    if calibration_dir is None or calibration_id is None:
        return None
    from .calibration import CALIBRATION_FILE, read_calibration

    digest = require_sha256_hex(calibration_id, "CALIBRATION_ID_INVALID", "Invalid calibration SHA-256.")
    return calibration_dir.resolve(strict=True) / CALIBRATION_FILE, read_calibration(calibration_dir, digest)


def _stage_bundle(
    handoff: Path, receipt: dict[str, Any], staged: Path, evidence: EvidenceInputs | None,
    calibration: tuple[Path, BundleCalibration] | None = None,
) -> None:
    files = receipt["files"]
    selection = staged.parent / "selection"
    selection.mkdir()
    for name, digest in ((FREEZE_REPORT, receipt["freeze_sha256"]), (SELECTION_REPORT, receipt["selection_sha256"])):
        _install_component(handoff, files, f"selection/{name}", selection / name, expected_digest=digest)
    freeze = _read_freeze(selection, receipt["freeze_sha256"], stage=STAGE)
    inputs = freeze["inputs"]
    if (
        freeze["selection_sha256"] != receipt["selection_sha256"] or freeze["inputs_id"] != receipt["inputs_id"]
        or any(not _same_json(inputs[key], receipt[key]) for key in ("source_identity", "split_run_id", "split_ids", "split_membership"))
    ):
        raise PreparationError(STAGE, "handoff_mismatch", "Dataset or split provenance differs from the validation freeze.")

    shared = {}
    for name in ("preprocessor", "labels"):
        ref = inputs["shared"][name]
        shared[name] = _install_component(
            handoff, files, f"shared/{ref['path']}", staged / f"{name}.json", expected_digest=ref["sha256"],
        )

    models = {}
    winners = {winner["family"]: winner for winner in freeze["winners"]}
    if receipt["models"].keys() != winners.keys():
        raise PreparationError(STAGE, "winner_mismatch", "The handoff must record all three frozen winners.")
    for family, winner in winners.items():
        artifact = winner["artifact"]
        version = winner["model_revision"]
        source = f"selection/{artifact['path']}"
        if not _same_json(receipt["models"][family], {
            "path": source, "sha256": artifact["sha256"], "bytes": artifact["bytes"], "model_version": version,
        }):
            raise PreparationError(STAGE, "winner_mismatch", "The handoff model differs from the validation winner.")
        ref = _install_component(handoff, files, source, staged / f"{family}.npz", expected_digest=artifact["sha256"])
        models[family] = {**ref, "model_version": version}

    benchmark = _install_component(handoff, files, BENCHMARK, staged / BENCHMARK)
    attachments = {}
    if evidence is not None:
        grouped_digest = None
        if evidence.dataset_dir is not None:
            scoring_ref = f"held-out/{SCORING_REPORT}"
            scoring = _read_object(read_verified_component(
                handoff, ComponentRef(scoring_ref, receipt["scoring_sha256"]), missing_code="EVIDENCE_MISSING",
            ))
            grouped_digest = scoring["grouped_rows_sha256"]
        attachments = install_benchmark_evidence(staged, selection, freeze, evidence, grouped_digest)
        benchmark["sha256"] = _sha256(staged / BENCHMARK)
    manifest = {
        "bundle_schema_version": SUPPORTED_BUNDLE_SCHEMA_VERSION,
        "bundle_id": receipt["bundle_id"], "dataset_revision": inputs["source_identity"]["wamm_revision"],
        "split_ids": inputs["split_ids"],
        "feature_schema_version": inputs["feature_schema_version"], "label_schema_version": inputs["label_schema_version"],
        "shared": shared, "models": models, "benchmark": benchmark,
    }
    if calibration is not None:
        source_path, parsed = calibration
        if parsed.fit.get("freeze_sha256") != receipt["freeze_sha256"]:
            raise PreparationError(STAGE, "calibration_mismatch", "The calibration was not fitted on this validation freeze.")
        (staged / "calibration.json").write_bytes(source_path.read_bytes())
        manifest["calibration"] = {"path": "calibration.json", "sha256": _sha256(staged / "calibration.json")}
    save_evidence(staged / "manifest.json", manifest)
    write_parity_fixtures(handoff, staged, manifest["bundle_id"], freeze, None if calibration is None else calibration[1])
    _verify_installation(staged, manifest, inputs, attachments)
    verify_parity_fixtures(staged)


def _verify_installation(
    staged: Path, manifest: dict[str, Any], inputs: dict[str, Any], attachments: dict[str, str],
) -> None:
    registry = build_registry(Settings(bundle_dir=staged, samples_dir=staged / "samples"))
    expected_revisions = {family: ref["model_version"] for family, ref in manifest["models"].items()}
    if registry.trained_model_versions() != expected_revisions:
        raise PreparationError(STAGE, "bundle_invalid", "The staged bundle did not load all three trained winners.")
    model = registry.get_model("logistic_regression")
    if (
        model.preprocessor is None or model.label_map is None
        or list(model.preprocessor.feature_names) != inputs["feature_order"]
        or [label.class_id for label in model.label_map.classes] != inputs["class_order"]
    ):
        raise PreparationError(STAGE, "shared_state_mismatch", "The installed feature or class order differs from training.")

    benchmark = registry.benchmark
    if benchmark is None or not benchmark.evidence_is_current:
        raise PreparationError(STAGE, "benchmark_mismatch", "The benchmark identity differs from the staged bundle.")
    if attachments:
        reading = benchmark.to_dict()
        if (
            not reading["current_recommendation_available"]
            or reading["held_out_comparison"] != {"status": "current", "reason": None}
            or benchmark.dataset_preparation["status"] != "current"
            or any(not isinstance(row, dict) or row["status"] != "current" for row in benchmark.computational.values())
            or benchmark.experiments["status"] == "unavailable"
        ):
            raise PreparationError(STAGE, "benchmark_incomplete", "The installed reader could not verify all benchmark sections.")
        for file_id, digest in attachments.items():
            download = benchmark.file_index.download(file_id)
            if download is None or sha256(download.content).hexdigest() != digest:
                raise PreparationError(STAGE, "attachment_mismatch", "An indexed attachment did not resolve to the installed bytes.")
