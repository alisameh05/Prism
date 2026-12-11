"""Stage, verify and publish a complete offline installation."""

from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.config import Settings
from backend.services.registry import build_registry
from core.contracts import MODEL_IDS
from core.offline_installation import BUNDLE_DIRECTORY, CURRENT_INSTALLATION, GENERATIONS, SAMPLES_DIRECTORY

from .bundle_export import export_bundle
from .data_prep.wamm import PreparationError, SourceSpec, WAMM_SOURCE
from .parity_fixtures import verify_parity_fixtures
from .sample_export import export_samples, verify_samples


STAGE = "install_offline"


def _component_digests(root: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    directories = [root]
    while directories:
        for path in directories.pop().iterdir():
            if path.resolve(strict=True) != path:
                raise PreparationError(STAGE, "linked_component", "Installation components must stay in the generation.")
            if path.is_dir():
                directories.append(path)
            elif path.is_file():
                with path.open("rb") as stream:
                    files[path.relative_to(root).as_posix()] = file_digest(stream, "sha256").hexdigest()
            else:
                raise PreparationError(STAGE, "invalid_component", "Installation components must be regular files.")
    return files


def _place_generation(stage: Path, generations: Path, files: dict[str, str]) -> Path:
    identity = sha256(json.dumps(files, sort_keys=True).encode("utf-8")).hexdigest()
    generation_id = identity
    attempt = 0
    while True:
        final = generations / generation_id
        if final.resolve() != final:
            raise PreparationError(STAGE, "linked_component", "Installation components must stay in the generation.")
        try:
            stage.rename(final)
        except OSError:
            # An earlier attempt or another installer may have placed this generation.
            if not final.is_dir():
                raise
            if _component_digests(final) == files:
                return final
            # Existing readers may have pinned these paths. Keep them in place.
            attempt += 1
            generation_id = sha256(f"{identity}:{attempt}".encode("ascii")).hexdigest()
        else:
            if _component_digests(final) != files:
                raise PreparationError(
                    STAGE, "installed_digest_mismatch", "Final installation files differ from the verified export.",
                )
            return final


def install_offline(
    install_dir: Path, *, m6_dir: Path, verification_id: str, dataset_dir: Path, split_dir: Path,
    m5_dir: Path, m5_qualification_id: str, budget_dir: Path | None = None, source: SourceSpec = WAMM_SOURCE,
    calibration_dir: Path | None = None, calibration_id: str | None = None,
) -> Path:
    """Select a verified generation without moving or changing the currently selected files."""
    try:
        root = install_dir.resolve()
        inputs = (m6_dir, dataset_dir, split_dir, m5_dir, budget_dir, calibration_dir)
        if any(root.is_relative_to(path.resolve()) for path in inputs if path is not None):
            raise PreparationError(STAGE, "output_inside_input", "Keep the installation outside the input directories.")
        generations = root / GENERATIONS
        generations.mkdir(parents=True, exist_ok=True)
        if generations.resolve() != generations:
            raise PreparationError(STAGE, "linked_component", "Installation components must stay in the generation.")

        with TemporaryDirectory(prefix=".stage-", dir=generations, ignore_cleanup_errors=True) as work:
            stage = Path(work) / "installation"
            bundle = stage / BUNDLE_DIRECTORY
            samples = stage / SAMPLES_DIRECTORY
            export_bundle(
                m6_dir, verification_id, bundle, m5_dir=m5_dir, m5_qualification_id=m5_qualification_id,
                dataset_dir=dataset_dir, budget_dir=budget_dir, source=source,
                calibration_dir=calibration_dir, calibration_id=calibration_id,
            )
            pack_id = export_samples(bundle, dataset_dir, split_dir, samples, source=source)
            files = _component_digests(stage)
            final = _place_generation(stage, generations, files)
            _verify_generation(final, dataset_dir, split_dir, pack_id, files, source)
            pointer = Path(work) / CURRENT_INSTALLATION
            with pointer.open("xb") as stream:
                stream.write(f"{final.name}\n".encode("ascii"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(pointer, root / CURRENT_INSTALLATION)
        return final
    except PreparationError:
        raise
    except (OSError, RuntimeError):
        raise PreparationError(STAGE, "filesystem_error", "Could not read inputs or publish the offline installation. Retry with the same inputs.") from None


def _verify_generation(
    final: Path, dataset: Path, split: Path, pack_id: str, files: dict[str, str], source: SourceSpec,
) -> None:
    bundle = final / BUNDLE_DIRECTORY
    samples = final / SAMPLES_DIRECTORY
    registry = build_registry(Settings(bundle_dir=bundle, samples_dir=samples, allow_mocks=False))
    benchmark = registry.benchmark
    if (
        registry.trained_model_versions().keys() != set(MODEL_IDS)
        or benchmark is None or not benchmark.evidence_is_current
        or registry.startup_sample_pack_state.status != "ready"
    ):
        raise PreparationError(STAGE, "installation_unavailable", "The final installation did not pass production readiness.")
    index = benchmark.evidence.files
    if not isinstance(index, list) or not index:
        raise PreparationError(STAGE, "attachment_mismatch", "The final benchmark has no indexed attachments.")
    for entry in index:
        attachment = benchmark.file_index.download(entry["file_id"])
        digest = files.get(f"{BUNDLE_DIRECTORY}/evidence/{entry['relative_path']}")
        if attachment is None or sha256(attachment.content).hexdigest() != digest:
            raise PreparationError(STAGE, "attachment_mismatch", "An indexed attachment differs from the verified export.")
    if verify_samples(bundle, dataset, split, samples, source=source) != pack_id:
        raise PreparationError(STAGE, "sample_pack_mismatch", "The final sample pack differs from the verified export.")
    verify_parity_fixtures(bundle)
