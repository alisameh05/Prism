"""Supplementary held-out breakdown: per-class recall on rows with and without payload evidence.

WAMM labels attack sessions, not requests, so many rows of the minority classes are background traffic with no
payload. This report separates the two groups so the weak per-class scores can be read honestly. It is a regex
estimate (any schema v3 attack-vocabulary group fires on the payload surface), fixed before scoring, reporting only,
and never used to select, tune or weigh anything.
"""

from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Iterable, Mapping, Sequence

from core.contracts import ArtifactValidationError
from core.features import FEATURE_NAMES_V3, extract_raw_features

from .data_prep.prepare import _publish
from .data_prep.wamm import PreparationError
from .held_out import PREDICTIONS, _read_freeze, _verify_evaluation_split
from .measure_baselines import save_evidence

STAGE = "payload_evidence"
REPORT_FILE = "evidence_breakdown.json"
DEFINITION = (
    "A row has payload evidence when any schema v3 attack-vocabulary group except url_scheme fires on its payload "
    "surface (request target, body, cookies and free-form header values, without header grammar). url_scheme is "
    "excluded because captured browser sessions carry URLs in cookies and bodies as ordinary traffic."
)
_GROUPS = [
    index for index, name in enumerate(FEATURE_NAMES_V3)
    if FEATURE_NAMES_V3.index("log_sql_keyword") <= index < FEATURE_NAMES_V3.index("log_attack_vocab_total")
    and name != "log_url_scheme"
]


def has_payload_evidence(request_text: str) -> bool:
    vector = extract_raw_features(request_text, schema_version=3)
    return any(float(vector[index]) > 0.0 for index in _GROUPS)


def breakdown(
    ledger: Iterable[Mapping[str, Any]], evidence_by_member: Mapping[str, bool], class_ids: Sequence[str],
) -> dict[str, Any]:
    """Per model and class: rows and recall for rows with and without payload evidence."""

    counts: dict[str, dict[str, dict[bool, list[int]]]] = defaultdict(lambda: defaultdict(lambda: {True: [0, 0], False: [0, 0]}))
    for record in ledger:
        flag = evidence_by_member[record["member_key"]]
        cell = counts[record["model_id"]][record["reference_class"]][flag]
        cell[0] += 1
        cell[1] += int(record["predicted_class"] == record["reference_class"])
    report: dict[str, Any] = {}
    for model_id, per_class in counts.items():
        report[model_id] = {}
        for class_id in class_ids:
            entry: dict[str, Any] = {}
            for label, flag in (("with_evidence", True), ("without_evidence", False)):
                rows, correct = per_class[class_id][flag] if class_id in per_class else (0, 0)
                entry[label] = {"rows": rows, "recall": (correct / rows) if rows else None}
            total = sum(entry[label]["rows"] for label in ("with_evidence", "without_evidence"))
            entry["share_without_evidence"] = (entry["without_evidence"]["rows"] / total) if total else None
            report[model_id][class_id] = entry
    return report


def report_evidence_breakdown(
    freeze_dir: Path, freeze_id: str, handoff_dir: Path, split_dir: Path, held_out_dir: Path, output: Path, *, source: Any,
) -> None:
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise PreparationError(STAGE, "output_dir_exists", "Supply a fresh evidence breakdown directory.")
    try:
        freeze = _read_freeze(freeze_dir.resolve(strict=True), freeze_id, stage=STAGE)
        inputs = freeze["inputs"]
        split = _verify_evaluation_split(split_dir, handoff_dir, inputs, source, stage=STAGE)
        rows = split.read_test_rows()
        evidence = {key: has_payload_evidence(text) for key, text in zip(rows.row_ids, rows.request_texts, strict=True)}
        with (held_out_dir.resolve(strict=True) / PREDICTIONS).open(encoding="utf-8") as stream:
            ledger = [json.loads(line) for line in stream]
        report = breakdown(ledger, evidence, inputs["class_order"])
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".evidence-", dir=output.parent) as scratch:
            staged = Path(scratch) / "publish"
            staged.mkdir()
            save_evidence(staged / REPORT_FILE, {
                "report_version": 1, "scope": "reporting_only", "definition": DEFINITION,
                "freeze_sha256": freeze_id, "rows": len(rows.row_ids),
                "share_of_all_rows_with_evidence": sum(evidence.values()) / max(1, len(evidence)),
                "models": report,
            })
            _publish(staged, output, stage=STAGE)
    except OSError:
        raise PreparationError(STAGE, "filesystem_error", "Could not read inputs or publish the evidence breakdown.") from None
    except (KeyError, TypeError, ValueError, ArtifactValidationError):
        raise PreparationError(STAGE, "invalid_input", "Could not build the evidence breakdown.") from None
