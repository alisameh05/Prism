"""Exercise frozen held-out scoring through the offline CLI."""

import hashlib
import json
from pathlib import Path
import unittest

import jsonschema

from prism_ml.held_out import held_out_record
from tests.test_experiments import ExperimentCLIFixture


class HeldOutCLITests(ExperimentCLIFixture, unittest.TestCase):
    def freeze(self):
        identity = self.snapshot()
        self.selection = self.root / "selection"
        self.invoke(
            "select-validation-winners", "--inputs-dir", self.bundle, "--inputs-id", identity,
            "--split-dir", self.root / "split", "--selected-dir", self.root / "budget/selected",
            "--output-dir", self.selection,
        )
        self.freeze_bytes = (self.selection / "freeze.json").read_bytes()
        self.freeze_id = hashlib.sha256(self.freeze_bytes).hexdigest()
        return json.loads(self.freeze_bytes)

    def score(self, output, *, expected=0):
        return self.invoke(
            "score-held-out", "--freeze-dir", self.selection, "--freeze-id", self.freeze_id,
            "--handoff-dir", self.handoff, "--split-dir", self.root / "split",
            "--selected-dir", self.root / "budget/selected", "--output-dir", output,
            expected=expected,
        )

    def test_scores_the_exact_common_members_and_replays_without_changing_selection(self):
        freeze = self.freeze()
        selection_bytes = (self.selection / "selection.json").read_bytes()
        output = self.root / "held-out"
        self.score(output)
        assignments = dict(
            line.split(",") for line in (self.root / "split/group_membership.csv").read_text().splitlines()[1:]
        )
        grouped = [json.loads(line) for line in (self.handoff / "grouped_rows.jsonl").read_bytes().splitlines()]
        expected = [
            (row["row_id"], row["class_id"]) for row in grouped if assignments[row["group_id"]] == "test"
        ]
        payload = (output / "predictions.jsonl").read_bytes()
        predictions = [json.loads(line) for line in payload.splitlines()]
        records = json.loads((output / "held_out.json").read_bytes())["held_out"]
        scoring = json.loads((output / "scoring.json").read_bytes())
        self.assertEqual(scoring["freeze_sha256"], self.freeze_id)
        self.assertEqual(scoring["files"], {
            name: hashlib.sha256((output / name).read_bytes()).hexdigest()
            for name in ("predictions.jsonl", "held_out.json")
        })
        schema = json.loads(
            (Path(__file__).resolve().parents[2] / "docs/schemas/benchmark-artifact-v1.schema.json").read_bytes()
        )
        # Validate against the record definition rather than the top-level artifact.
        validator = jsonschema.Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/HeldOutResult"})
        for winner in freeze["winners"]:
            family, version = winner["family"], winner["model_revision"]
            rows = [row for row in predictions if row["model_id"] == family]
            self.assertEqual([(row["member_key"], row["reference_class"]) for row in rows], expected)
            self.assertEqual({row["model_version"] for row in rows}, {version})
            self.assertEqual({row["split_id"] for row in rows}, {freeze["inputs"]["split_ids"]["test"]})
            self.assertEqual(set(rows[0]), {
                "model_id", "model_version", "split_id", "member_key", "reference_class", "predicted_class",
            })
            record = records[family]
            validator.validate(record)
            self.assertEqual(record["protocol"], {
                **freeze["scoring_protocol"]["held_out"], "class_ids": freeze["inputs"]["class_order"],
            })
            self.assertEqual(record["sample_count"], len(expected))
            self.assertEqual(record["model_version"], version)
            self.assertEqual(record["split_id"], freeze["inputs"]["split_ids"]["test"])
            self.assertEqual(record["metrics"]["accuracy"], sum(
                row["reference_class"] == row["predicted_class"] for row in rows
            ) / len(expected))
        self.assertEqual(len(predictions), 3 * len(expected))
        self.assertNotIn(b"HTTP/1.1", payload)
        self.assertEqual((self.selection / "selection.json").read_bytes(), selection_bytes)
        self.assertEqual((self.selection / "freeze.json").read_bytes(), self.freeze_bytes)
        replay = self.root / "replay"
        self.score(replay)
        self.assertEqual((replay / "predictions.jsonl").read_bytes(), payload)
        self.assertEqual((replay / "held_out.json").read_bytes(), (output / "held_out.json").read_bytes())

    def test_rejects_changed_artifacts_split_labels_and_exact_membership(self):
        freeze = self.freeze()
        output = self.root / "rejected"
        split = self.root / "split/split_manifest.json"
        altered_split = json.loads(split.read_bytes())
        altered_split["partitions"]["test"]["split_id"] = altered_split["partitions"]["validation"]["split_id"]
        artifact = self.selection / freeze["winners"][0]["artifact"]["path"]
        preprocessor = self.root / "budget/selected/preprocessor.json"
        selection = self.selection / "selection.json"
        for path, replacement, reason in (
            (self.selection / "freeze.json", self.freeze_bytes + b" ", "freeze_mismatch"),
            (artifact, artifact.read_bytes() + b"changed", "winner_mismatch"),
            (preprocessor, preprocessor.read_bytes() + b" ", "shared_state_mismatch"),
            (selection, selection.read_bytes() + b" ", "freeze_mismatch"),
            (split, json.dumps(altered_split).encode(), "split_manifest_mismatch"),
        ):
            with self.subTest(path=path.name):
                self.assert_rejected(path, replacement, output, reason)

        grouped = self.handoff / "grouped_rows.jsonl"
        rows = [json.loads(line) for line in grouped.read_bytes().splitlines()]
        partitions = dict(
            line.split(",") for line in (self.root / "split/group_membership.csv").read_text().splitlines()[1:]
        )
        first, second = [i for i, row in enumerate(rows) if partitions[row["group_id"]] == "test"][:2]
        other = next(i for i, row in enumerate(rows) if partitions[row["group_id"]] == "validation")
        wrong_label = next(class_id for class_id in freeze["inputs"]["class_order"] if class_id != rows[first]["class_id"])
        for name, mutated in (
            ("changed reference", [*rows[:first], {**rows[first], "class_id": wrong_label}, *rows[first + 1:]]),
            ("duplicate replaces member", [*rows[:first], rows[second], *rows[first + 1:]]),
            ("new key replaces member", [*rows[:first], {**rows[first], "row_id": "1" * 64}, *rows[first + 1:]]),
            ("member from another partition", [*rows[:first], rows[other], *rows[first + 1:]]),
            ("extra member", [*rows, rows[first]]),
            ("missing member", [*rows[:first], *rows[first + 1:]]),
        ):
            with self.subTest(change=name):
                replacement = "".join(json.dumps(row) + "\n" for row in mutated).encode()
                self.assert_rejected(grouped, replacement, output, "digest_mismatch")

        handoff = self.handoff / "handoff.json"
        original_manifest = handoff.read_bytes()
        substituted = [*rows[:first], {**rows[first], "row_id": "1" * 64}, *rows[first + 1:]]
        replacement = "".join(json.dumps(row) + "\n" for row in substituted).encode()
        altered_manifest = json.loads(original_manifest)
        altered_manifest["artifacts"][grouped.name]["sha256"] = hashlib.sha256(replacement).hexdigest()
        try:
            handoff.write_text(json.dumps(altered_manifest), encoding="utf-8")
            self.assert_rejected(grouped, replacement, output, "split_input_mismatch")
        finally:
            handoff.write_bytes(original_manifest)

    def assert_rejected(self, path, replacement, output, reason):
        original = path.read_bytes()
        try:
            path.write_bytes(replacement)
            result = self.score(output, expected=1)
            self.assertIn(reason, result)
            self.assertNotIn("HTTP/1.1", result)
            self.assertFalse(output.exists())
        finally:
            path.write_bytes(original)


class HeldOutRecordTests(unittest.TestCase):
    def record(self, pairs, order):
        return held_out_record(
            pairs, order, dataset_revision="fixture", split_id="test-fixture", model_version="fixture-fit",
        )

    def test_asymmetric_counts_rates_and_averages_match_hand_calculation(self):
        normal, a, b, no_ref, no_pred, absent = order = ("normal", "a", "b", "no_ref", "no_pred", "absent")
        record = self.record([
            (normal, normal), (normal, normal), (normal, normal), (normal, a),
            (a, normal), (a, a), (a, a), (a, b), (a, no_ref),
            (b, a), (b, b), (no_pred, b),
        ], order)
        self.assertEqual(record["protocol"]["class_ids"], list(order))
        self.assertEqual(record["protocol"]["undefined_class"], "zero")
        self.assertEqual(record["confusion_matrix"], {
            "class_ids": list(order),
            "counts": [
                [3, 1, 0, 0, 0, 0], [1, 2, 1, 1, 0, 0], [0, 1, 1, 0, 0, 0],
                [0] * 6, [0, 0, 1, 0, 0, 0], [0] * 6,
            ],
            "row_shares": [
                [0.75, 0.25, 0, 0, 0, 0], [0.2, 0.4, 0.2, 0.2, 0, 0], [0, 0.5, 0.5, 0, 0, 0],
                [None] * 6, [0, 0, 1, 0, 0, 0], [None] * 6,
            ],
        })
        expected = [
            (normal, 4, 0.75, 0.75, 0.75), (a, 5, 0.5, 0.4, 4 / 9), (b, 2, 1 / 3, 0.5, 0.4),
            (no_ref, 0, 0, None, 0), (no_pred, 1, None, 0, 0), (absent, 0, None, None, None),
        ]
        for row, (class_id, support, precision, recall, f1) in zip(record["per_class"], expected, strict=True):
            class_metrics = {"precision": precision, "recall": recall, "f1": f1}
            self.assertEqual(row, {
                "class_id": class_id, "support": support, "metrics": class_metrics,
                "metric_reasons": {key: "UNDEFINED_METRIC" for key, value in class_metrics.items() if value is None},
            })
        self.assertEqual(record["metric_reasons"], {})
        expected_metrics = {
            "accuracy": 0.5, "precision": 19 / 72, "recall": 11 / 40, "f1": 287 / 1080,
            "macro_f1": 287 / 1080, "weighted_f1": 271 / 540,
            "attack_false_positive_rate": 0.25, "attack_false_negative_rate": 0.125,
        }
        self.assertEqual(record["metrics"].keys(), expected_metrics.keys())
        for name, expected_value in expected_metrics.items():
            self.assertAlmostEqual(record["metrics"][name], expected_value)

    def test_undefined_attack_denominators_and_measured_zero_rates(self):
        order = ("normal", "a", "b")
        for pair, expected_rates, expected_reasons in (
            (("normal", "normal"), (0, None), {"attack_false_negative_rate": "NO_ATTACK_SAMPLES"}),
            (("a", "b"), (None, 0), {"attack_false_positive_rate": "NO_NORMAL_SAMPLES"}),
        ):
            record = self.record([pair], order)
            values = record["metrics"]
            self.assertEqual((values["attack_false_positive_rate"], values["attack_false_negative_rate"]), expected_rates)
            self.assertEqual(record["metric_reasons"], expected_reasons)
