"""Out-of-distribution manual probes: fixture integrity, scoring and the release gate."""

import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import numpy as np

from core.bundle_loader import LoadedBundle, LoadedModelOutcome
from core.contracts import ClassDefinition, LabelMap, MODEL_IDS
from core.features import Preprocessor
from prism_ml.manual_probes import (
    evaluate_probe_gate,
    line_ending_variants,
    load_probes,
    score_bundle,
)

CLASS_IDS = ("normal", "sql_injection", "cross_site_scripting", "path_traversal", "os_command_injection")


def _label_map() -> LabelMap:
    return LabelMap(
        label_schema_version=1,
        classes=tuple(
            ClassDefinition(class_id=name, display_label=name, index=index, source_labels=(name,))
            for index, name in enumerate(CLASS_IDS)
        ),
    )


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.probes = load_probes()

    def test_both_sets_have_the_documented_shape(self):
        sets = {probe.probe_set: [p for p in self.probes if p.probe_set == probe.probe_set] for probe in self.probes}
        self.assertEqual(set(sets), {"A", "B"})
        for probe_set, normal, attacks in (("A", 3, 5), ("B", 2, 6)):
            members = sets[probe_set]
            self.assertEqual(sum(p.expected == ("normal",) for p in members), normal, probe_set)
            self.assertEqual(sum(p.expected != ("normal",) for p in members), attacks, probe_set)

    def test_ids_are_unique_and_expected_classes_exist(self):
        ids = [probe.probe_id for probe in self.probes]
        self.assertEqual(len(ids), len(set(ids)))
        known = {*CLASS_IDS, "command_injection", "server_side_template_injection"}
        for probe in self.probes:
            self.assertTrue(set(probe.expected) <= known, probe.probe_id)

    def test_stored_text_uses_bare_line_feeds_and_variants_differ_only_in_line_endings(self):
        for probe in self.probes:
            self.assertNotIn("\r", probe.request_text, probe.probe_id)
            variants = line_ending_variants(probe)
            self.assertEqual(set(variants), {"lf", "crlf"})
            self.assertEqual(variants["crlf"].replace("\r\n", "\n"), variants["lf"])
            self.assertIn("\r\n", variants["crlf"])

    def test_probe_text_is_not_empty_and_has_a_request_line(self):
        for probe in self.probes:
            first_line = probe.request_text.split("\n", 1)[0]
            self.assertRegex(first_line, r"^[A-Z]+ /\S* HTTP/1\.1$|^[A-Z]+ /\S*.* HTTP/1\.1$", probe.probe_id)


class _FakeHandle:
    def __init__(self, model_id, scorer):
        self.model_id = model_id
        self.model_version = "fake"
        self.source = "trained"
        self._scorer = scorer

    def predict(self, features):
        probabilities = self.predict_proba(features)
        index = int(np.argmax(probabilities))
        return index, float(probabilities[index])

    def predict_proba(self, features):
        return self._scorer(features)


class ScoreBundleTests(unittest.TestCase):
    def _bundle(self, scorer):
        texts = [probe.request_text for probe in load_probes()]
        preprocessor = Preprocessor.fit(texts, schema_version=2)
        models = {
            model_id: LoadedModelOutcome(
                model_id=model_id, status="ready", model_version="fake", source="trained",
                reason_code=None, reason_message=None, handle=_FakeHandle(model_id, scorer),
            )
            for model_id in MODEL_IDS
        }
        return LoadedBundle(manifest=None, preprocessor=preprocessor, label_map=_label_map(), models=models)

    def test_scores_every_probe_variant_and_model(self):
        def always_sql(_features):
            scores = np.zeros(len(CLASS_IDS))
            scores[1] = 1.0
            return scores

        report = score_bundle(self._bundle(always_sql))
        probes = load_probes()
        self.assertEqual(len(report["results"]), len(probes) * 2)
        first = report["results"][0]
        self.assertEqual(set(first["verdicts"]), set(MODEL_IDS))
        verdict = first["verdicts"]["ann"]
        self.assertEqual((verdict["class_id"], verdict["malicious"], verdict["confidence"]), ("sql_injection", True, 1.0))

    def test_an_unavailable_model_is_reported_not_skipped(self):
        bundle = self._bundle(lambda _features: np.eye(len(CLASS_IDS))[0])
        bundle.models["ann"] = LoadedModelOutcome(
            model_id="ann", status="unavailable", model_version=None, source=None,
            reason_code="X", reason_message="m",
        )
        report = score_bundle(bundle)
        self.assertIsNone(report["results"][0]["verdicts"]["ann"])


def _report(rule):
    """Build a report where rule(probe, variant, model_id) returns (class_id, confidence)."""
    results = []
    for probe in load_probes():
        for variant in ("lf", "crlf"):
            verdicts = {}
            for model_id in MODEL_IDS:
                class_id, confidence = rule(probe, variant, model_id)
                verdicts[model_id] = {
                    "class_id": class_id, "confidence": confidence, "malicious": class_id != "normal",
                }
            results.append({
                "probe_id": probe.probe_id, "probe_set": probe.probe_set, "expected": list(probe.expected),
                "variant": variant, "verdicts": verdicts,
            })
    return {"results": results}


def _perfect(probe, variant, model_id):
    return probe.expected[0], 0.8


class GateTests(unittest.TestCase):
    def test_perfect_verdicts_pass_every_criterion(self):
        gate = evaluate_probe_gate(_report(_perfect))
        self.assertTrue(gate["passed"], gate)
        self.assertEqual(set(gate["criteria"]), {
            "line_endings_identical", "set_b_every_attack_flagged", "set_b_exact_class_by_two_models",
            "set_a_no_confident_false_positive", "set_a_key_attacks_detected_by_two_models",
            "normal_probes_not_flagged",
        })

    def test_a_line_ending_flip_fails_the_gate(self):
        def flips(probe, variant, model_id):
            if probe.probe_id.endswith("2") and model_id == "ann" and variant == "crlf":
                return "path_traversal", 0.8
            return _perfect(probe, variant, model_id)

        gate = evaluate_probe_gate(_report(flips))
        self.assertFalse(gate["criteria"]["line_endings_identical"]["passed"])
        self.assertFalse(gate["passed"])

    def test_a_missed_set_b_attack_fails(self):
        target = next(p for p in load_probes() if p.probe_set == "B" and p.expected != ("normal",))

        def miss(probe, variant, model_id):
            if probe.probe_id == target.probe_id and model_id == "decision_tree":
                return "normal", 0.99
            return _perfect(probe, variant, model_id)

        gate = evaluate_probe_gate(_report(miss))
        self.assertFalse(gate["criteria"]["set_b_every_attack_flagged"]["passed"])
        # The other two models still name the class, so the two-of-three rule alone holds.
        self.assertTrue(gate["criteria"]["set_b_exact_class_by_two_models"]["passed"])

    def test_wrong_attack_class_from_two_models_fails_the_exact_class_rule(self):
        target = next(p for p in load_probes() if p.probe_set == "B" and p.expected != ("normal",))

        def wrong(probe, variant, model_id):
            if probe.probe_id == target.probe_id and model_id != "ann":
                return "path_traversal" if probe.expected[0] != "path_traversal" else "sql_injection", 0.7
            return _perfect(probe, variant, model_id)

        gate = evaluate_probe_gate(_report(wrong))
        self.assertTrue(gate["criteria"]["set_b_every_attack_flagged"]["passed"])
        self.assertFalse(gate["criteria"]["set_b_exact_class_by_two_models"]["passed"])

    def test_confident_false_positive_on_set_a_fails(self):
        target = next(p for p in load_probes() if p.probe_set == "A" and p.expected == ("normal",))

        def false_positive(probe, variant, model_id):
            if probe.probe_id == target.probe_id and model_id == "logistic_regression":
                return "path_traversal", 0.9
            return _perfect(probe, variant, model_id)

        gate = evaluate_probe_gate(_report(false_positive))
        self.assertFalse(gate["criteria"]["set_a_no_confident_false_positive"]["passed"])

    def test_a_low_confidence_false_positive_is_allowed(self):
        target = next(p for p in load_probes() if p.probe_set == "A" and p.expected == ("normal",))

        def timid(probe, variant, model_id):
            if probe.probe_id == target.probe_id and model_id == "logistic_regression":
                return "path_traversal", 0.89
            return _perfect(probe, variant, model_id)

        self.assertTrue(evaluate_probe_gate(_report(timid))["criteria"]["set_a_no_confident_false_positive"]["passed"])

    def test_a_low_confidence_false_positive_on_any_normal_probe_fails_the_strict_rule(self):
        for probe_id in ("A3", "BN2"):
            def flagged(probe, variant, model_id, probe_id=probe_id):
                if probe.probe_id == probe_id and model_id == "logistic_regression":
                    return "sql_injection", 0.26
                return _perfect(probe, variant, model_id)

            gate = evaluate_probe_gate(_report(flagged))
            self.assertFalse(gate["criteria"]["normal_probes_not_flagged"]["passed"], probe_id)
            self.assertIn(f"{probe_id}/lf/logistic_regression", gate["criteria"]["normal_probes_not_flagged"]["failures"])
            self.assertFalse(gate["passed"])

    def test_a_missing_model_verdict_on_a_normal_probe_fails_the_strict_rule(self):
        report = _report(_perfect)
        for row in report["results"]:
            if row["probe_id"] == "BN1":
                row["verdicts"]["ann"] = None
        self.assertFalse(evaluate_probe_gate(report)["criteria"]["normal_probes_not_flagged"]["passed"])

    def test_key_attacks_need_two_models_to_name_the_class(self):
        def drop_union(probe, variant, model_id):
            if probe.probe_id == "A5" and model_id != "ann":
                return "normal", 0.9
            return _perfect(probe, variant, model_id)

        gate = evaluate_probe_gate(_report(drop_union))
        self.assertFalse(gate["criteria"]["set_a_key_attacks_detected_by_two_models"]["passed"])


class DevProbeTests(unittest.TestCase):
    def test_dev_set_is_independent_of_the_acceptance_probes(self):
        from prism_ml.manual_probes import DEV_PROBE_FIXTURE

        dev = load_probes(DEV_PROBE_FIXTURE)
        acceptance = load_probes()
        self.assertEqual(len({probe.probe_id for probe in dev}), len(dev))
        self.assertFalse({probe.probe_id for probe in dev} & {probe.probe_id for probe in acceptance})
        self.assertFalse({probe.request_text for probe in dev} & {probe.request_text for probe in acceptance})
        self.assertGreaterEqual(sum(probe.expected == ("normal",) for probe in dev), 10)
        self.assertTrue(all(probe.probe_set == "D" and "\r" not in probe.request_text for probe in dev))

    def test_summary_counts_flags_exact_class_and_false_alarms(self):
        from prism_ml.manual_probes import summarise_dev_scores

        def rule(probe, variant, model_id):
            if model_id == "ann":
                return probe.expected[0], 0.9
            if probe.is_attack:
                return "normal", 0.9
            return "sql_injection", 0.8

        summary = summarise_dev_scores(_report(rule))
        self.assertEqual(summary["ann"]["attacks_flagged"], summary["ann"]["attacks"])
        self.assertEqual(summary["ann"]["normals_flagged"], 0)
        self.assertEqual(summary["logistic_regression"]["attacks_flagged"], 0)
        self.assertEqual(len(summary["logistic_regression"]["missed"]), summary["logistic_regression"]["attacks"])
        self.assertEqual(summary["logistic_regression"]["normals_flagged"], summary["logistic_regression"]["normals"])


class CLITests(unittest.TestCase):
    def _run(self, report, *extra):
        from prism_ml.__main__ import main

        out, err = io.StringIO(), io.StringIO()
        with mock.patch("prism_ml.manual_probes.score_installed_bundle", return_value=report):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(["score-manual-probes", "--bundle-dir", "unused", *extra])
        return code, out.getvalue()

    def test_a_passing_report_exits_zero_and_can_be_written(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "probes.json"
            code, output = self._run(_report(_perfect), "--output", str(target))
            written = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertNotIn("FAIL", output)
        self.assertTrue(written["gate"]["passed"])
        self.assertEqual(len(written["results"]), len(load_probes()) * 2)

    def test_a_failing_report_exits_one_and_names_the_failure(self):
        code, output = self._run(_report(lambda probe, variant, model_id: ("normal", 0.5)))
        self.assertEqual(code, 1)
        self.assertIn("FAIL set_b_every_attack_flagged", output)


if __name__ == "__main__":
    unittest.main()
