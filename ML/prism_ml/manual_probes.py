"""Score an installed bundle on hand-written requests that are not rows of the WAMM dataset.

The held-out split comes from the same capture sessions as training. These probes check what the
Testing Lab sees: textbook requests (Set A) and requests in the dataset's own format (Set B), each
sent with bare line feeds and with CRLF.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

import numpy as np

from core.bundle_loader import LoadedBundle, load_bundle
from core.contracts import MODEL_IDS

PROBE_FIXTURE = Path(__file__).resolve().parent.parent / "probes" / "manual_probes_v1.json"
DEV_PROBE_FIXTURE = Path(__file__).resolve().parent.parent / "probes" / "dev_probes_v1.json"
VARIANTS = ("lf", "crlf")
CONFIDENT_FALSE_POSITIVE = 0.90
KEY_SET_A_ATTACKS = ("A5", "A7")
AGREEING_MODELS = 2
NORMAL = ("normal",)


@dataclass(frozen=True)
class Probe:
    probe_id: str
    probe_set: str
    expected: tuple[str, ...]
    request_text: str
    note: str

    @property
    def is_attack(self) -> bool:
        return self.expected != NORMAL


def load_probes(path: Path = PROBE_FIXTURE) -> tuple[Probe, ...]:
    document = json.loads(path.read_text(encoding="utf-8"))
    return tuple(
        Probe(
            probe_id=row["probe_id"], probe_set=row["probe_set"], expected=tuple(row["expected"]),
            request_text=row["request_text"], note=row["note"],
        )
        for row in document["probes"]
    )


def line_ending_variants(probe: Probe) -> dict[str, str]:
    """The textarea sends bare line feeds. Captured requests use CRLF."""
    text = probe.request_text
    return {"lf": text, "crlf": text.replace("\n", "\r\n")}


def score_bundle(bundle: LoadedBundle, probes_path: Path = PROBE_FIXTURE) -> dict[str, Any]:
    """Run every probe variant through every model with the bundle's own preprocessor."""
    preprocessor, label_map = bundle.preprocessor, bundle.label_map
    if preprocessor is None or label_map is None:
        raise ValueError("The bundle has no usable preprocessor or label map.")
    results = []
    for probe in load_probes(probes_path):
        for variant, text in line_ending_variants(probe).items():
            vector = preprocessor.transform_one(text)
            verdicts: dict[str, Any] = {}
            for model_id in MODEL_IDS:
                outcome = bundle.models.get(model_id)
                if outcome is None or outcome.status != "ready" or outcome.handle is None:
                    verdicts[model_id] = None
                    continue
                probabilities = outcome.handle.predict_proba(vector)
                index = int(np.argmax(probabilities))
                class_id = label_map.by_index(index).class_id
                verdicts[model_id] = {
                    "class_id": class_id,
                    "confidence": float(probabilities[index]),
                    "malicious": label_map.classification_for(class_id) == "malicious",
                }
            results.append({
                "probe_id": probe.probe_id, "probe_set": probe.probe_set, "expected": list(probe.expected),
                "variant": variant, "verdicts": verdicts,
            })
    return {"manual_probes_version": 1, "results": results}


def score_installed_bundle(bundle_dir: Path) -> dict[str, Any]:
    return score_bundle(load_bundle(bundle_dir))


def _criterion(passed: bool, failures: list[str]) -> dict[str, Any]:
    return {"passed": passed, "failures": failures}


def evaluate_probe_gate(report: dict[str, Any]) -> dict[str, Any]:
    """Apply the #256 acceptance rules to a scored report. Every variant must satisfy every rule.

    ``normal_probes_not_flagged`` was added with schema v3: m8-v5 passed this gate while BN2 and A3 were
    Logistic Regression false positives, because normal Set B probes were unchecked and Set A only failed at 0.90.
    """
    results = report["results"]
    by_probe: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in results:
        by_probe[row["probe_id"]][row["variant"]] = row

    def verdict_key(verdict: dict[str, Any] | None) -> tuple[str, float] | None:
        return None if verdict is None else (verdict["class_id"], verdict["confidence"])

    flips = [
        f"{probe_id}/{model_id}"
        for probe_id, variants in sorted(by_probe.items())
        for model_id in MODEL_IDS
        if len({verdict_key(row["verdicts"][model_id]) for row in variants.values()}) > 1
    ]

    unflagged: list[str] = []
    wrong_class: list[str] = []
    confident_false_positive: list[str] = []
    normal_flagged: list[str] = []
    key_misses: list[str] = []
    for row in results:
        verdicts = row["verdicts"]
        label = f"{row['probe_id']}/{row['variant']}"
        is_attack = row["expected"] != list(NORMAL)
        agreeing = sum(
            1 for model_id in MODEL_IDS
            if verdicts[model_id] is not None and verdicts[model_id]["class_id"] in row["expected"]
        )
        if row["probe_set"] == "B" and is_attack:
            unflagged += [
                f"{label}/{model_id}" for model_id in MODEL_IDS
                if verdicts[model_id] is None or not verdicts[model_id]["malicious"]
            ]
            if agreeing < AGREEING_MODELS:
                wrong_class.append(label)
        if not is_attack:
            # Every normal probe, in either set, must stay normal for all three models whatever their confidence.
            normal_flagged += [
                f"{label}/{model_id}" for model_id in MODEL_IDS
                if verdicts[model_id] is None or verdicts[model_id]["malicious"]
            ]
        if row["probe_set"] == "A" and not is_attack:
            confident_false_positive += [
                f"{label}/{model_id}" for model_id in MODEL_IDS
                if verdicts[model_id] is not None and verdicts[model_id]["malicious"]
                and verdicts[model_id]["confidence"] >= CONFIDENT_FALSE_POSITIVE
            ]
        if row["probe_set"] == "A" and row["probe_id"] in KEY_SET_A_ATTACKS and agreeing < AGREEING_MODELS:
            key_misses.append(label)

    criteria = {
        "line_endings_identical": _criterion(not flips, flips),
        "set_b_every_attack_flagged": _criterion(not unflagged, unflagged),
        "set_b_exact_class_by_two_models": _criterion(not wrong_class, wrong_class),
        "set_a_no_confident_false_positive": _criterion(not confident_false_positive, confident_false_positive),
        "normal_probes_not_flagged": _criterion(not normal_flagged, normal_flagged),
        "set_a_key_attacks_detected_by_two_models": _criterion(not key_misses, key_misses),
    }
    return {"passed": all(item["passed"] for item in criteria.values()), "criteria": criteria}


def summarise_dev_scores(report: dict[str, Any]) -> dict[str, Any]:
    """Per model on the dev set: attacks flagged, exact class, normal flagged and the names of every miss.

    The dev set only chooses between retraining configurations declared beforehand. It is not a gate.
    """
    summary: dict[str, Any] = {}
    for model_id in MODEL_IDS:
        attacks = flagged = exact = normals = normal_flagged = 0
        missed: list[str] = []
        wrong_class: list[str] = []
        false_alarms: list[str] = []
        for row in report["results"]:
            if row["variant"] != "lf":
                continue
            verdict = row["verdicts"][model_id]
            if row["expected"] == list(NORMAL):
                normals += 1
                if verdict is None or verdict["malicious"]:
                    normal_flagged += 1
                    false_alarms.append(row["probe_id"])
                continue
            attacks += 1
            if verdict is not None and verdict["malicious"]:
                flagged += 1
                if verdict["class_id"] in row["expected"]:
                    exact += 1
                else:
                    wrong_class.append(row["probe_id"])
            else:
                missed.append(row["probe_id"])
        summary[model_id] = {
            "attacks": attacks, "attacks_flagged": flagged, "attacks_exact_class": exact,
            "normals": normals, "normals_flagged": normal_flagged,
            "missed": missed, "wrong_class": wrong_class, "false_alarms": false_alarms,
        }
    return summary
