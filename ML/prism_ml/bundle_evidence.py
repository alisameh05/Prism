"""Package qualified M5 studies alongside the verified M6 benchmark."""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Any

from backend.config import nonblank_utf8_byte_length
from backend.services.benchmark_records import EVIDENCE_ID_PATTERN, UNDEFINED, UNDEFINED_REASONS, ExperimentRecord, ExperimentResult
from core.bundle_loader import read_verified_component, resolve_contained_file
from core.contracts import ComponentRef, require_sha256_hex

from .benchmark_verification import BENCHMARK, _read_object, _same_json
from .data_prep.handoff import verify_handoff
from .data_prep.wamm import PreparationError, SourceSpec
from .frozen_split import _identity
from .training_budget import _LOG as BUDGET_LOG
from .validation_selection import FREEZE_REPORT, SELECTION_REPORT

QUALIFICATION = "qualification.json"
REPOSITORY = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class EvidenceInputs:
    m5_dir: Path
    qualification_id: str
    dataset_dir: Path | None
    budget_dir: Path | None
    source: SourceSpec


def _invalid_m5() -> PreparationError:
    return PreparationError("export_bundle", "m5_evidence_mismatch", "The M5 evidence does not match its qualified study records.")


def _verified_file(root: Path, path: str, digest: str) -> bytes:
    return read_verified_component(
        root, ComponentRef(path, require_sha256_hex(digest, "M5_DIGEST_INVALID", "Invalid M5 evidence SHA-256.")),
        missing_code="M5_EVIDENCE_MISSING",
    )


def _dataset_record(
    benchmark: dict[str, Any], inputs: dict[str, Any], evidence: EvidenceInputs, grouped_digest: str | None,
) -> dict[str, Any]:
    cohorts, split_ids = inputs["cohorts"], inputs["split_ids"]
    test = benchmark["held_out"]["logistic_regression"]
    splits = {
        split: {
            "split_id": cohorts[split]["split_id"],
            "size": cohorts[split]["rows"],
            "label_support": cohorts[split]["class_rows"],
        }
        for split in ("train", "validation")
    }
    splits["test"] = {
        "split_id": test["split_id"], "size": test["sample_count"],
        "label_support": {row["class_id"]: row["support"] for row in test["per_class"]},
    }
    train = cohorts["train"]
    record: dict[str, Any] = {
        "dataset_revision": inputs["source_identity"]["wamm_revision"],
        "label_schema_version": inputs["label_schema_version"],
        "class_ids": inputs["class_order"],
        "splits": splits,
        "preprocessing": {
            "feature_schema_version": inputs["feature_schema_version"], "feature_names": inputs["feature_order"],
            "fit_split_id": split_ids["train"], "preprocessor_sha256": inputs["shared"]["preprocessor"]["sha256"],
        },
        "label_verification": {"source_identity": inputs["source_identity"], "labels_sha256": inputs["shared"]["labels"]["sha256"]},
        "duplicate_grouping": {
            "split_run_id": inputs["split_run_id"], "split_membership": inputs["split_membership"],
            "training_groups": train["groups"], "validation_groups": cohorts["validation"]["groups"],
        },
        "training_subset": {
            **inputs["selection"],
            **{key: train[key] for key in ("candidate_id", "artifact_id", "membership", "rows", "groups")},
        },
    }
    if evidence.dataset_dir is not None:
        root = evidence.dataset_dir.resolve(strict=True)
        handoff = verify_handoff(root, source=evidence.source)
        if (
            handoff.source_identity != inputs["source_identity"]
            or handoff.artifact_digests["grouped_rows.jsonl"] != grouped_digest
            or not _same_json(handoff.label_map.to_dict()["classes"], benchmark["classes"])
        ):
            raise PreparationError("export_bundle", "dataset_evidence_mismatch", "The M1 handoff differs from the benchmark dataset.")
        cleaning = _read_object(read_verified_component(
            root, ComponentRef("cleaning_report.json", handoff.artifact_digests["cleaning_report.json"]),
            missing_code="EVIDENCE_MISSING",
        ))
        record["duplicate_grouping"].update(cleaning.pop("grouping"))
        record["cleaning"] = cleaning
        record["label_verification"]["source_labels_sha256"] = handoff.artifact_digests["labels.json"]
        for name in ("missing_label_observations", "unverified_label_observations", "unresolved_vocabulary"):
            record["label_verification"][name] = cleaning[name]
    if evidence.budget_dir is not None:
        path = resolve_contained_file(evidence.budget_dir.resolve(strict=True), BUDGET_LOG, missing_code="EVIDENCE_MISSING")
        budget = _read_object(path.read_bytes())
        if _identity(budget) != inputs["selection"]["budget_log_canonical_sha256"]:
            raise PreparationError("export_bundle", "budget_evidence_mismatch", "The budget log differs from the frozen training subset.")
        record["training_subset"].update({
            key: budget[key] for key in ("environment", "method", "limits", "staging", "stop_reason", "selected")
        })
        record["training_subset"]["attempts"] = [
            {key: attempt[key] for key in ("candidate_id", "target_rows", "actual_rows", "status", "reason", "fits")}
            for attempt in budget["attempts"]
        ]
    return record


def _qualified_studies(
    m5: Path, qualification: dict[str, Any], inputs: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], dict[str, tuple[str, bytes]]]:
    m5_inputs = qualification["inputs"]
    if (
        any(not _same_json(m5_inputs[key], inputs[key]) for key in ("source_identity", "split_run_id", "class_order"))
        or any(
            not _same_json(m5_inputs["cohorts"]["validation"][key], inputs["cohorts"]["validation"][key])
            for key in ("split_id", "rows", "groups", "class_rows")
        )
    ):
        raise _invalid_m5()

    reports, assets = {}, {}
    for study, record in qualification["studies"].items():
        original = record["original"]
        report_bytes = _verified_file(m5, original["path"], original["sha256"])
        report = _read_object(report_bytes)
        if (
            record["status"] != "complete" or report["status"] != "complete"
            or type(report["experiment_version"]) is not int or report["experiment_version"] != 1
            or report["study"] != study or report["inputs_id"] != qualification["inputs_id"]
            or not _same_json(report["inputs"], m5_inputs)
        ):
            raise _invalid_m5()
        reports[study] = report
        for ref in (original, *(figure["original"] for figure in record["figures"])):
            path = ref["path"]
            if path in assets:
                raise _invalid_m5()
            content = report_bytes if ref is original else _verified_file(m5, path, ref["sha256"])
            assets[path] = (study, content)
    return reports, assets


def _study_comparison(report: dict[str, Any], model_id: str) -> dict[str, Any]:
    variants = report["variants"]
    if report["study"] == "l2-regularization":
        comparison = report["comparisons"][model_id]
        variants = {name: variants[name] for name in comparison["variants"].values()}
    readings = {}
    for name, variant in variants.items():
        if variant["status"] != "complete":
            raise _invalid_m5()
        reading = {
            "model_version": variant["model_revision"],
            "validation_macro_f1": variant["validation"]["macro_f1"],
            **{key: variant[key] for key in ("settings", "optimizer_settings", "structure") if key in variant},
        }
        if "training" in variant:
            reading["training_macro_f1"] = variant["training"]["macro_f1"]
        readings[name] = reading
    return readings


def _experiment_records(
    records: dict[str, Any], qualification: dict[str, Any], reports: dict[str, dict[str, Any]],
    indexed_studies: dict[str, str], report_ids: dict[str, str],
) -> dict[str, Any]:
    inputs = qualification["inputs"]
    validation = inputs["cohorts"]["validation"]
    train = inputs["cohorts"]["train"]
    training_cohort = {"split": "train", "split_id": train["split_id"], "sample_count": train["rows"]}
    comparison_names = {
        "ann-optimizers": "optimizer_comparison",
        "ann-widths": "width_comparison",
        "l2-regularization": "regularization_comparison",
        "tree-complexity": "tree_complexity_sweeps",
    }
    experiments = {}
    covered = set()
    for experiment_id, value in records.items():
        if not re.fullmatch(EVIDENCE_ID_PATTERN, experiment_id):
            raise _invalid_m5()
        record = ExperimentRecord.model_validate(value)
        study = record.protocol
        report = reports[study]
        variant = record.configuration["variant"]
        if not isinstance(variant, str):
            raise _invalid_m5()
        run = report["variants"][variant]
        model_id = report.get("model_id")
        if model_id is None:
            model_id = next((
                family for family, comparison in report["comparisons"].items()
                if variant in comparison["variants"].values()
            ), None)
        if (
            record.model_id != model_id or run["status"] != "complete" or record.model_version != run["model_revision"]
            or record.dataset_revision != inputs["source_identity"]["wamm_revision"]
            or record.configuration["inputs_id"] != qualification["inputs_id"]
            or record.cohort.split != "validation" or record.cohort.split_id != validation["split_id"]
            or record.cohort.sample_count != validation["rows"]
            or record.cohort.dataset_revision not in (None, record.dataset_revision)
            or value["results"]["validation_macro_f1"]["value"] != run["validation"]["macro_f1"]
            or not isinstance(record.evidence_file_ids, list)
            or any(indexed_studies.get(file_id) != study for file_id in record.evidence_file_ids)
            or report_ids[study] not in record.evidence_file_ids
        ):
            raise _invalid_m5()
        for name, result in record.results.items():
            nonblank_utf8_byte_length(name)
            parsed = ExperimentResult.model_validate(result)
            if (
                ("reason" in parsed.model_fields_set and parsed.reason not in (UNDEFINED.code, *UNDEFINED_REASONS))
                or ("cohort" in parsed.model_fields_set and parsed.cohort is None)
            ):
                raise _invalid_m5()
        results = {name: dict(result) for name, result in value["results"].items()}
        for name in ("fit_wall_time", "peak_worker_working_set"):
            if name in results:
                results[name]["cohort"] = training_cohort
        for cohort, key in ((training_cohort, "training_loss"), (value["cohort"], "validation_loss")):
            if run.get("epochs"):
                points = [{"epoch": point["epoch"], "loss": point[key]} for point in run["epochs"]]
                results[f"{key}_curve"] = {"value": points, "cohort": cohort}
        if "convergence" in run:
            results["convergence"] = {"value": run["convergence"]}
        if "training" in run:
            results["training_macro_f1"] = {"value": run["training"]["macro_f1"], "cohort": training_cohort}
        if "structure" in run:
            results["tree_structure"] = {"value": run["structure"], "cohort": training_cohort}
        if study == "l2-regularization":
            comparison = report["comparisons"][record.model_id]
            level = next(level for level, name in comparison["variants"].items() if name == variant)
            results["generalization_gap"] = {"value": comparison["final"][level]["loss_gap"]}
        if study in comparison_names:
            results[comparison_names[study]] = {"value": _study_comparison(report, record.model_id)}
        for result in results.values():
            ExperimentResult.model_validate(result)
        configuration = {
            **value["configuration"], "training_candidate_id": train["candidate_id"],
            "measurement_method": report["measurement"]["method"],
        }
        experiments[experiment_id] = {**value, "configuration": configuration, "results": results}
        covered.add(study)
    if not covered or covered != reports.keys():
        raise _invalid_m5()
    return experiments


def install_benchmark_evidence(
    staged: Path, selection: Path, freeze: dict[str, Any], evidence: EvidenceInputs, grouped_digest: str | None,
) -> dict[str, str]:
    """Add indexed evidence without re-encoding the verified M6 numeric literals."""
    qualification_bytes = _verified_file(evidence.m5_dir, QUALIFICATION, evidence.qualification_id)
    qualification = _read_object(qualification_bytes)
    reports, assets = _qualified_studies(evidence.m5_dir, qualification, freeze["inputs"])
    examples = qualification["benchmark_contract_examples"]
    files, attachments, indexed_studies, indexed_paths = [], {}, {}, set()
    original_paths = {record["original"]["path"] for record in qualification["studies"].values()}
    report_ids = {}

    def install(file_id: str, name: str, title: str, content: bytes) -> None:
        if file_id in attachments:
            raise _invalid_m5()
        destination = staged / "evidence" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as attachment:
            attachment.write(content)
        files.append({"file_id": file_id, "relative_path": name, "title": title})
        attachments[file_id] = sha256(content).hexdigest()

    for entry in examples["files"]:
        file_id, path = entry["file_id"], entry["relative_path"]
        if path not in assets or path in indexed_paths:
            raise _invalid_m5()
        study, content = assets[path]
        install(file_id, f"m5/{path}", entry["title"], content)
        indexed_studies[file_id] = study
        indexed_paths.add(path)
        if path in original_paths:
            report_ids[study] = file_id
    if indexed_paths != assets.keys():
        raise _invalid_m5()
    experiments = _experiment_records(examples["experiments"], qualification, reports, indexed_studies, report_ids)

    install("m5-qualification", "m5/qualification.json", "M5 qualification and measured run identities", qualification_bytes)
    for file_id, source, name, title in (
        ("m5-notebook", "ML/notebooks/m5/01_controlled_studies.ipynb", "01_controlled_studies.ipynb", "Runnable M5 study notebook"),
        ("m5-python", "ML/prism_ml/experiments.py", "experiments.py", "M5 Python experiment code"),
        ("m5-instructions", "ML/evidence/m5/README.md", "README.md", "M5 study replay instructions"),
    ):
        content = resolve_contained_file(REPOSITORY, source, missing_code="M5_EVIDENCE_MISSING").read_bytes()
        install(file_id, f"m5/{name}", title, content)
    for file_id, name, title in (
        ("m6-validation-freeze", FREEZE_REPORT, "M6 frozen validation winners and candidate ties"),
        ("m6-validation-selection", SELECTION_REPORT, "M6 validation candidate results"),
    ):
        install(file_id, f"m6/{name}", title, (selection / name).read_bytes())

    path = staged / BENCHMARK
    original = path.read_bytes().rstrip()
    benchmark = _read_object(original, exact=True)
    additions = {
        "dataset_preparation": _dataset_record(benchmark, freeze["inputs"], evidence, grouped_digest),
        "experiments": experiments,
        "files": files,
    }
    if additions.keys() & benchmark.keys():
        raise PreparationError("export_bundle", "benchmark_mismatch", "The M6 benchmark already contains installed evidence.")
    appended = json.dumps(additions, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
    path.write_bytes(original[:-1].rstrip() + b"," + appended[1:] + b"\n")
    return attachments
