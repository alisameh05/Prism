"""Export and independently reconcile Prism's held-out demo inputs."""

import csv
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.config import MAX_REQUEST_TEXT_BYTES, nonblank_utf8_byte_length
from backend.services.bulk_validation import MAX_CSV_BYTES, InvalidUpload, UploadTooLarge, parse_bulk_csv
from backend.services.sample_pack import (
    SAMPLE_PACK_FILENAME, SamplePackSample, sample_pack_identity, validate_sample_pack,
)
from core.bundle_loader import load_bundle, resolve_contained_file
from core.contracts import ArtifactValidationError, LabelMap

from .data_prep.prepare import _publish
from .data_prep.wamm import PreparationError, SourceSpec, WAMM_SOURCE
from .frozen_split import verify_split
from .measure_baselines import save_evidence


DEMO_CSV_FILENAME = "demo_bulk.csv"
CSV_HEADERS = ("Full_HTTP_Request", "Label")
STAGE = "held_out_samples"


@dataclass(frozen=True)
class _FrozenSamples:
    dataset_revision: str
    split_ids: dict[str, str]
    label_map: LabelMap
    by_id: dict[str, SamplePackSample]


def _read_frozen_samples(bundle_dir: Path, handoff_dir: Path, split_dir: Path, source: SourceSpec) -> _FrozenSamples:
    installed = load_bundle(bundle_dir)
    manifest, label_map = installed.manifest, installed.label_map
    if manifest is None or label_map is None:
        raise PreparationError(STAGE, "bundle_unavailable", "A bundle with a verified label map is required.")

    try:
        split = verify_split(split_dir, handoff_dir, source=source)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        raise PreparationError(STAGE, "invalid_inputs", "Could not verify the frozen sample inputs.") from None
    if (
        manifest.dataset_revision != split.handoff.source_identity["wamm_revision"]
        or manifest.split_ids != split.split_ids
        or label_map != split.handoff.label_map
    ):
        raise PreparationError(STAGE, "bundle_split_mismatch", "The installed bundle and frozen dataset or classes differ.")

    cohort = split.read_test_rows()
    by_id = {
        row_id: SamplePackSample(row_id, label_map.by_index(label_index).class_id, request_text)
        for row_id, request_text, label_index in zip(
            cohort.row_ids, cohort.request_texts, cohort.label_indices, strict=True,
        )
    }
    return _FrozenSamples(manifest.dataset_revision, split.split_ids, label_map, by_id)


def _select_samples(frozen: _FrozenSamples) -> list[SamplePackSample]:
    # The verified cohort preserves M1 source order. Emit the first usable row
    # in each class, in installed class order.
    first_by_class: dict[str, SamplePackSample] = {}
    for sample in frozen.by_id.values():
        if sample.class_id in first_by_class:
            continue
        try:
            size = nonblank_utf8_byte_length(sample.request_text)
        except ValueError:
            continue
        if size <= MAX_REQUEST_TEXT_BYTES:
            first_by_class[sample.class_id] = sample
    if "normal" not in first_by_class or len(first_by_class) < 2:
        raise PreparationError(STAGE, "sample_coverage_missing", "The frozen test split needs usable normal and malicious samples.")
    return [
        first_by_class[entry.class_id] for entry in frozen.label_map.classes
        if entry.class_id in first_by_class
    ]


def _verify_files(samples_dir: Path, frozen: _FrozenSamples) -> str:
    result = validate_sample_pack(
        samples_dir, dataset_revision=frozen.dataset_revision, split_ids=frozen.split_ids, label_map=frozen.label_map,
    )
    pack = result.snapshot
    if pack is None:
        raise PreparationError(STAGE, "sample_pack_invalid", "The production reader rejected the held-out sample pack.")
    if any(frozen.by_id.get(sample.sample_id) != sample for sample in pack.samples):
        raise PreparationError(STAGE, "test_membership_mismatch", "A sample does not match its frozen test member.")

    try:
        csv_path = resolve_contained_file(samples_dir.resolve(), DEMO_CSV_FILENAME, missing_code="DEMO_CSV_MISSING")
        with csv_path.open("rb") as stream:
            content = stream.read(MAX_CSV_BYTES + 1)
        if len(content) > MAX_CSV_BYTES:
            raise UploadTooLarge
        rows, _, summary = parse_bulk_csv(
            content, DEMO_CSV_FILENAME, frozen.label_map, expected_header=CSV_HEADERS,
        )
    except (ArtifactValidationError, InvalidUpload, UploadTooLarge):
        raise PreparationError(STAGE, "demo_csv_invalid", "The demo CSV could not be read under the bulk contract.") from None

    actual = [(row["request_text"], row["reference_label"], row["mapped_reference_class_id"]) for row in rows]
    expected = [(sample.request_text, sample.class_id, sample.class_id) for sample in pack.samples]
    if summary["rejected_records"] or actual != expected:
        raise PreparationError(STAGE, "demo_csv_mismatch", "Demo CSV rows do not match the verified samples and references.")
    return pack.sample_pack_id


def verify_samples(
    bundle_dir: Path, handoff_dir: Path, split_dir: Path, samples_dir: Path, *, source: SourceSpec = WAMM_SOURCE,
) -> str:
    """Reopen both exports and reconcile each row with the original frozen test cohort."""
    try:
        return _verify_files(samples_dir, _read_frozen_samples(bundle_dir, handoff_dir, split_dir, source))
    except PreparationError:
        raise
    except (OSError, RuntimeError):
        raise PreparationError(STAGE, "filesystem_error", "Could not read the held-out samples or their inputs.") from None


def export_samples(
    bundle_dir: Path, handoff_dir: Path, split_dir: Path, output: Path, *, source: SourceSpec = WAMM_SOURCE,
) -> str:
    """Stage and publish both demo inputs together after read-back verification."""
    try:
        if output.exists() or output.is_symlink():
            raise PreparationError(STAGE, "output_dir_exists", "Supply a fresh samples output directory.")
        output = output.resolve()
        if any(output.is_relative_to(path.resolve()) for path in (bundle_dir, handoff_dir, split_dir)):
            raise PreparationError(STAGE, "output_inside_input", "Keep exported samples outside the input directories.")
        frozen = _read_frozen_samples(bundle_dir, handoff_dir, split_dir, source)
        samples = _select_samples(frozen)
        payload = {
            "schema_version": 1,
            "dataset_revision": frozen.dataset_revision,
            "split": "test",
            "split_id": frozen.split_ids["test"],
            "samples": [asdict(sample) for sample in samples],
        }
        payload["sample_pack_id"] = sample_pack_identity(payload)

        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".m7-samples-", dir=output.parent) as scratch:
            staged = Path(scratch) / "samples"
            staged.mkdir()
            save_evidence(staged / SAMPLE_PACK_FILENAME, payload)
            with (staged / DEMO_CSV_FILENAME).open("w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(CSV_HEADERS)
                writer.writerows((sample.request_text, sample.class_id) for sample in samples)
            pack_id = _verify_files(staged, frozen)
            _publish(staged, output, stage=STAGE)
        return pack_id
    except PreparationError:
        raise
    except (OSError, RuntimeError):
        raise PreparationError(STAGE, "filesystem_error", "Could not read the verified inputs or publish the samples.") from None
