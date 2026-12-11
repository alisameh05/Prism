"""Install a reproducible synthetic B7 bundle without external data or training jobs."""

from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from backend.tests.test_bundle_and_readiness import (
    build_valid_bundle,
    default_ann_arrays,
    default_decision_tree_arrays,
    write_valid_benchmark_evidence,
)
from core.bundle_loader import LoadedBundle, load_bundle
# The published API examples document a schema v1 bundle, so this fixture pins the v1 feature schema.
from core.features import FEATURE_NAMES_V1 as FEATURE_NAMES

FEATURE_SCHEMA_VERSION = 1


SCENARIOS = ("current", "tied", "historical", "partial", "identity-only", "unavailable")
CLASS_IDS = ["normal", "synthetic_attack"]
TRAIN = [("GET", 0), ("POST", 1)]
VALIDATION = [("GET", 0), ("GET", 0), ("POST", 1), ("PUT", 1)]
TEST = [("GET", 0), ("HEAD", 0), ("POST", 1), ("POST", 1)]
AVERAGING = {"precision": "macro", "recall": "macro", "f1": "macro", "macro_f1": "macro", "weighted_f1": "weighted"}
CONDITIONS = {"hardware": "Synthetic fixture", "software_versions": {"fixture": "1"}}
TIMING = {**CONDITIONS, "timing_protocol": "Synthetic constants in milliseconds, no live timing"}


def requests(split: str, cohort: list[tuple[str, int]]) -> list[str]:
    return [f"{method} /fixture/{split}/{index} HTTP/1.1" for index, (method, _) in enumerate(cohort)]


def measure(bundle: LoadedBundle, model_id: str, split: str, cohort: list[tuple[str, int]]) -> dict:
    model = bundle.models[model_id].handle
    preprocessor = bundle.preprocessor
    assert model is not None and preprocessor is not None
    counts = [[0, 0], [0, 0]]
    for request, (_, actual) in zip(requests(split, cohort), cohort, strict=True):
        predicted, _ = model.predict(preprocessor.transform_one(request))
        counts[actual][predicted] += 1

    support = [sum(row) for row in counts]
    per_class = []
    for index, class_id in enumerate(CLASS_IDS):
        correct = counts[index][index]
        predicted_count = sum(row[index] for row in counts)
        per_class.append({
            "class_id": class_id,
            "support": support[index],
            "metrics": {
                "precision": correct / predicted_count if predicted_count else None,
                "recall": correct / support[index],
                "f1": 2 * correct / (predicted_count + support[index]),
            },
        })
    macro = {name: sum(item["metrics"][name] or 0 for item in per_class) / len(CLASS_IDS)
             for name in ("precision", "recall", "f1")}
    return {
        "metrics": {
            "accuracy": (counts[0][0] + counts[1][1]) / len(cohort),
            **macro,
            "macro_f1": macro["f1"],
            "weighted_f1": sum(item["support"] * item["metrics"]["f1"] for item in per_class) / len(cohort),
            "attack_false_positive_rate": counts[0][1] / support[0],
            "attack_false_negative_rate": counts[1][0] / support[1],
        },
        "per_class": per_class,
        "confusion_matrix": {
            "class_ids": CLASS_IDS,
            "counts": counts,
            "row_shares": [[count / size for count in row] for row, size in zip(counts, support, strict=True)],
        },
    }


def measurements(bundle_dir: Path) -> dict:
    bundle = load_bundle(bundle_dir)
    manifest = bundle.manifest
    assert manifest is not None
    validation = {}
    held_out = {}
    computational = {}
    for model_id, model in bundle.models.items():
        provenance = {"model_version": model.model_version, "dataset_revision": manifest.dataset_revision}
        scored_validation = measure(bundle, model_id, "validation", VALIDATION)["metrics"]
        validation[model_id] = {
            **provenance,
            "split_id": manifest.split_ids["validation"], "sample_count": len(VALIDATION),
            "protocol": {"class_ids": CLASS_IDS, "averaging": "macro", "undefined_class": "zero"},
            "measurement_conditions": {**TIMING, "timing_sample_count": 0},
            "macro_f1": scored_validation["macro_f1"],
            "false_positive_rate": scored_validation["attack_false_positive_rate"],
            "attack_recall": 1 - scored_validation["attack_false_negative_rate"],
            "inference_latency_ms": None,
            "metric_reasons": {"inference_latency_ms": "NO_TIMING_SAMPLES"},
        }
        held_out[model_id] = {
            **provenance,
            "split_id": manifest.split_ids["test"], "sample_count": len(TEST),
            "protocol": {"id": "synthetic-holdout-v1", "class_ids": CLASS_IDS,
                         "averaging": AVERAGING, "undefined_class": "zero"},
            **measure(bundle, model_id, "test", TEST),
        }
        computational[model_id] = {
            **provenance,
            "measurement_conditions": TIMING,
            "metrics": {
                "training_wall_time": {"value": 0.125, "unit": "s", "cohort": cohort(manifest.split_ids, "train", TRAIN)},
                "peak_training_ram": {"value": 256, "unit": "bytes", "cohort": cohort(manifest.split_ids, "train", TRAIN)},
                "inference_latency": {"value": 0.5, "unit": "ms", "scope": "preprocessing and prediction",
                                      "cohort": cohort(manifest.split_ids, "test", TEST),
                                      "aggregates": {"p95": {"value": 0.75}}},
                "throughput": {"value": 2000, "unit": "requests/s", "cohort": cohort(manifest.split_ids, "test", TEST)},
                "serialized_model_size": {"value": (bundle_dir / f"{model_id}.npz").stat().st_size, "unit": "bytes"},
            },
        }
    return {"validation": validation, "held_out": held_out, "computational": computational}


def cohort(split_ids, split, rows):
    return {"split": split, "split_id": split_ids[split], "sample_count": len(rows)}


def install_bundle(bundle_dir: Path, scenario: str = "current") -> Path:
    weights = np.zeros((len(FEATURE_NAMES), 2), dtype=np.float64)
    weights[FEATURE_NAMES.index("method_get"), 0] = 1
    tied = scenario == "tied"
    tree_feature = "method_get" if tied else "method_post"
    tree = default_decision_tree_arrays(FEATURE_NAMES.index(tree_feature))
    if tied:
        # Match Logistic Regression's partition on the same frozen validation cohort.
        tree["class_counts"] = tree["class_counts"][:, ::-1].copy()
    manifest = build_valid_bundle(
        bundle_dir,
        bundle_id="b7-synthetic-tied-v1" if tied else "b7-synthetic-v1",
        model_version="b7-lr-v1", tree_version="b7-tree-tied-v1" if tied else "b7-tree-v1",
        ann_version="b7-ann-v1",
        weights=weights, bias=np.zeros(2),
        decision_tree=tree, ann=default_ann_arrays(feature_count=len(FEATURE_NAMES)),
        classes=[{"index": index, "class_id": class_id, "display_label": label, "source_labels": [label]}
                 for index, (class_id, label) in enumerate(zip(CLASS_IDS, ("Normal", "Synthetic attack"), strict=True))],
        training_requests=requests("train", TRAIN),
        feature_schema_version=FEATURE_SCHEMA_VERSION,
    )
    if scenario == "identity-only":
        return write_valid_benchmark_evidence(bundle_dir, manifest)

    export = measurements(bundle_dir)
    split_ids = manifest["split_ids"]
    export["dataset_preparation"] = {
        "dataset_revision": manifest["dataset_revision"], "label_schema_version": 1, "class_ids": CLASS_IDS,
        "splits": {
            split: {"split_id": split_ids[split], "size": len(rows), "label_support": {
                class_id: sum(actual == index for _, actual in rows) for index, class_id in enumerate(CLASS_IDS)
            }} for split, rows in (("train", TRAIN), ("validation", VALIDATION), ("test", TEST))
        },
        "preprocessing": {"feature_schema_version": FEATURE_SCHEMA_VERSION, "feature_names": FEATURE_NAMES,
                          "fit_split_id": split_ids["train"], "preprocessor_sha256": manifest["shared"]["preprocessor"]["sha256"]},
        "label_verification": {"source": "fabricated reference labels"},
        "cleaning": {"removed": 0}, "duplicate_grouping": {"cross_split_groups": 0},
        "training_subset": {"split_id": split_ids["train"], "selected_count": len(TRAIN), "rationale": "fixture minimum"},
    }
    export["experiments"] = {"ann_curve": {
        "model_id": "ann", "model_version": "b7-ann-v1", "dataset_revision": manifest["dataset_revision"],
        "configuration": {"hidden_width": 4, "optimizer": "fixture"}, "seed": 0,
        "changed_variable": "epoch", "cohort": cohort(split_ids, "validation", VALIDATION),
        "protocol": "synthetic-learning-curve-v1", "measurement_conditions": CONDITIONS,
        "results": {"validation_loss": {"value": [{"epoch": 1, "loss": 0.8}, {"epoch": 2, "loss": 0.7}]}},
        "evidence_file_ids": ["timings", "notes"],
    }}
    attachments = bundle_dir / "evidence"
    attachments.mkdir()
    (attachments / "fixture timings.csv").write_bytes(b"model,latency_ms\r\nann,0.5\r\n")
    (attachments / "notes.dat").write_bytes(b"Synthetic B7 fixture\n")
    export["files"] = [
        {"file_id": "timings", "relative_path": "fixture timings.csv", "title": "Synthetic timings"},
        {"file_id": "notes", "relative_path": "notes.dat", "title": "Synthetic notes"},
    ]
    if scenario == "historical":
        old_revision = "b7-tree-v0"
        export["models"] = {
            model: {"model_version": identity["model_version"], "source": "trained"}
            for model, identity in manifest["models"].items()
        }
        for section in ("models", "validation", "held_out", "computational"):
            export[section]["decision_tree"]["model_version"] = old_revision
    if scenario == "partial":
        del export["held_out"]["decision_tree"]["confusion_matrix"]
        (attachments / "notes.dat").unlink()
    artifact = write_valid_benchmark_evidence(bundle_dir, manifest, overrides=export)
    if scenario == "unavailable":
        # Valid JSON with different bytes leaves the manifest's digest stale.
        artifact.write_bytes(artifact.read_bytes() + b"\n")
    return artifact


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("bundle_dir", type=Path, help="new directory for the synthetic Bundle v1")
    parser.add_argument("--scenario", choices=SCENARIOS, default="current")
    args = parser.parse_args()
    if args.bundle_dir.exists():
        parser.error("bundle_dir must be a new directory")
    print(install_bundle(args.bundle_dir, args.scenario))
