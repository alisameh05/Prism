"""Install the exact D9 artifacts from a verified M6 receipt."""

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from core.bundle_loader import load_bundle, read_verified_component
from core.contracts import (
    SUPPORTED_BUNDLE_SCHEMA_VERSION, ArtifactValidationError, ComponentRef, require_sha256_hex,
)

from .benchmark_verification import BENCHMARK, VERIFICATION, _read_object, _same_json
from .data_prep.prepare import _publish
from .data_prep.wamm import PreparationError
from .held_out import _load_winner, _read_freeze
from .measure_baselines import save_evidence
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


def export_bundle(handoff_dir: Path, verification_id: str, output: Path) -> None:
    """Publish a fresh bundle only after verifying the receipt and loading the staged installation."""
    try:
        handoff = handoff_dir.resolve(strict=True)
        if output.exists() or output.is_symlink():
            raise PreparationError(STAGE, "output_dir_exists", "Supply a fresh bundle output directory.")
        output = output.resolve()
        if output.is_relative_to(handoff):
            raise PreparationError(STAGE, "output_inside_input", "Keep the bundle outside the M6 handoff directory.")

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
            _stage_bundle(handoff, receipt, staged)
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


def _stage_bundle(handoff: Path, receipt: dict[str, Any], staged: Path) -> None:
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
        _load_winner(
            staged, {**winner, "artifact": {**artifact, **ref}},
            len(inputs["feature_order"]), len(inputs["class_order"]), stage=STAGE,
        )
        models[family] = {**ref, "model_version": version}

    benchmark = _install_component(handoff, files, BENCHMARK, staged / BENCHMARK)
    manifest = {
        "bundle_schema_version": SUPPORTED_BUNDLE_SCHEMA_VERSION,
        "bundle_id": receipt["bundle_id"], "dataset_revision": inputs["source_identity"]["wamm_revision"],
        "split_ids": inputs["split_ids"],
        "feature_schema_version": inputs["feature_schema_version"], "label_schema_version": inputs["label_schema_version"],
        "shared": shared, "models": models, "benchmark": benchmark,
    }
    save_evidence(staged / "manifest.json", manifest)
    _verify_installation(staged, manifest, inputs)


def _verify_installation(staged: Path, manifest: dict[str, Any], inputs: dict[str, Any]) -> None:
    loaded = load_bundle(staged)
    if loaded.preprocessor is None or loaded.label_map is None or any(
        (model.status, model.source, model.model_version) != ("ready", "trained", manifest["models"][family]["model_version"])
        for family, model in loaded.models.items()
    ):
        raise PreparationError(STAGE, "bundle_invalid", "The staged bundle did not load all three trained winners.")
    if (
        list(loaded.preprocessor.feature_names) != inputs["feature_order"]
        or [label.class_id for label in loaded.label_map.classes] != inputs["class_order"]
    ):
        raise PreparationError(STAGE, "shared_state_mismatch", "The installed feature or class order differs from training.")

    evidence = _read_object((staged / BENCHMARK).read_bytes())
    expected = {
        "benchmark_schema_version": 1,
        **{key: manifest[key] for key in ("bundle_id", "dataset_revision", "feature_schema_version", "label_schema_version")},
        "feature_names": inputs["feature_order"], "classes": loaded.label_map.to_dict()["classes"],
        "evaluation_split": "test", "split_id": manifest["split_ids"]["test"],
        "models": {family: {"model_version": model.model_version, "source": "trained"} for family, model in loaded.models.items()},
    }
    if any(not _same_json(evidence[key], value) for key, value in expected.items()):
        raise PreparationError(STAGE, "benchmark_mismatch", "The benchmark identity differs from the staged bundle.")
