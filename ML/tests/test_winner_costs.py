"""Verify the winner measurement evidence through the offline CLI."""

import hashlib
import json
import os
from pathlib import Path
from statistics import mean, median, quantiles
import unittest
from unittest.mock import patch

import jsonschema

from backend.tests.test_bundle_and_readiness import build_valid_bundle, make_client, write_valid_benchmark_evidence
from tests.test_experiments import ExperimentCLIFixture


class WinnerCostsCLITests(ExperimentCLIFixture, unittest.TestCase):
    def freeze(self):
        self.selection = self.root / "selection"
        self.invoke(
            "select-validation-winners", "--inputs-dir", self.bundle, "--inputs-id", self.snapshot(),
            "--split-dir", self.root / "split", "--selected-dir", self.root / "budget/selected",
            "--output-dir", self.selection,
        )
        self.freeze_bytes = (self.selection / "freeze.json").read_bytes()
        return json.loads(self.freeze_bytes)

    def measure(self, output, *, expected=0):
        return self.invoke(
            "measure-winner-costs", "--freeze-dir", self.selection,
            "--freeze-id", hashlib.sha256(self.freeze_bytes).hexdigest(),
            "--handoff-dir", self.handoff, "--split-dir", self.root / "split",
            "--selected-dir", self.root / "budget/selected", "--output-dir", output, expected=expected,
        )

    def test_exports_bound_fit_costs_and_comparable_warmed_inference(self):
        freeze = self.freeze()
        output = self.root / "costs"
        with patch.dict(os.environ, {"OPENBLAS_NUM_THREADS": "7"}):
            self.measure(output)
            self.assertEqual(os.environ["OPENBLAS_NUM_THREADS"], "7")
        evidence = json.loads((output / "winner_costs.json").read_bytes())
        validation = json.loads((output / "validation.json").read_bytes())["validation"]
        computational = json.loads((output / "computational.json").read_bytes())["computational"]
        plan = freeze["timing_plan"]
        self.assertEqual(evidence["timing_plan"], plan)
        self.assertEqual(evidence["timing_conditions"]["thread_settings"], plan["thread_settings"])
        self.assertGreater(evidence["timing_conditions"]["physical_ram_bytes"], 0)
        ram = evidence["timing_conditions"]
        if ram["physical_ram_source"] in {"MemTotal", "GlobalMemoryStatusEx"}:
            self.assertIsNone(ram["installed_ram_bytes"])
        else:
            self.assertEqual(ram["installed_ram_bytes"], ram["physical_ram_bytes"])
        self.assertEqual(evidence["duration_unit"], "ns")
        assignments = dict(
            line.split(",") for line in (self.root / "split/group_membership.csv").read_text().splitlines()[1:]
        )
        grouped = [json.loads(line) for line in (self.handoff / "grouped_rows.jsonl").read_bytes().splitlines()]
        for split in ("test", "validation"):
            members = [row["row_id"] for row in grouped if assignments[row["group_id"]] == split]
            members.sort(key=lambda row_id: (hashlib.sha256(row_id.encode()).digest(), row_id))
            cohort = evidence["cohorts"][split]
            self.assertEqual(cohort["member_keys"], members[:256])
            self.assertEqual(cohort["split_id"], freeze["inputs"]["split_ids"][split])

        schema = json.loads(
            (Path(__file__).resolve().parents[2] / "docs/schemas/benchmark-artifact-v1.schema.json").read_bytes()
        )
        for winner in freeze["winners"]:
            family = winner["family"]
            for definition, record in (("ValidationResult", validation[family]), ("ComputationalRecord", computational[family])):
                jsonschema.Draft202012Validator({"$defs": schema["$defs"], "$ref": f"#/$defs/{definition}"}).validate(record)
                self.assertEqual(record["model_version"], winner["model_revision"])
            raw = evidence["models"][family]
            self.assertEqual(raw["fit"]["candidate_id"], winner["candidate_id"])
            self.assertEqual(raw["fit"]["conditions"], freeze["measurement"])
            computational_conditions = computational[family]["measurement_conditions"]
            self.assertEqual(computational_conditions["software_versions"]["training_python"], freeze["measurement"]["environment"]["python"])
            self.assertEqual(computational_conditions["software_versions"]["inference_numpy"], evidence["timing_conditions"]["numpy"])
            metrics = computational[family]["metrics"]
            self.assertEqual(metrics["training_wall_time"]["value"], winner["resources"]["fit_wall_seconds"])
            self.assertEqual(metrics["peak_training_ram"]["value"], winner["resources"]["peak_ram_bytes"])
            self.assertEqual(metrics["serialized_model_size"]["value"], (self.selection / winner["artifact"]["path"]).stat().st_size)
            for label, split, batch in (("validation_latency", "validation", 1), ("test_latency", "test", 1), ("test_throughput", "test", 64)):
                count = len(evidence["cohorts"][split]["member_keys"])
                durations = raw["timings"][label]
                counts = [min(batch, count - offset) for offset in range(0, count, batch)]
                for phase, passes in (("warmups", 2), ("measured", 5)):
                    self.assertEqual([row["request_count"] for row in durations[phase]], counts * passes)
                    self.assertTrue(all(row["duration_ns"] > 0 for row in durations[phase]))
            ns = [row["duration_ns"] for row in raw["timings"]["test_latency"]["measured"]]
            latency = metrics["inference_latency"]
            self.assertEqual(latency["unit"], "ms")
            self.assertAlmostEqual(latency["value"], mean(ns) / 1e6)
            self.assertAlmostEqual(latency["aggregates"]["median"]["value"], median(ns) / 1e6)
            self.assertAlmostEqual(latency["aggregates"]["p95"]["value"], quantiles(ns, n=100, method="inclusive")[94] / 1e6)
            measured_batch = raw["timings"]["test_throughput"]["measured"]
            self.assertAlmostEqual(metrics["throughput"]["value"],
                sum(row["request_count"] for row in measured_batch) * 1e9 / sum(row["duration_ns"] for row in measured_batch))
            measured_validation = raw["timings"]["validation_latency"]["measured"]
            record = validation[family]
            self.assertEqual(record["measurement_conditions"]["timing_sample_count"], len(measured_validation))
            self.assertAlmostEqual(record["inference_latency_ms"], mean(row["duration_ns"] for row in measured_validation) / 1e6)
            self.assertEqual(record["macro_f1"], winner["validation"]["macro_f1"])
            matrix = winner["validation"]["confusion_matrix"]
            self.assertEqual(record["false_positive_rate"], matrix[0][1] / sum(matrix[0]))
            self.assertEqual(record["attack_recall"], matrix[1][1] / sum(matrix[1]))
        self.assertNotIn("HTTP/1.1", (output / "winner_costs.json").read_text(encoding="utf-8"))
        self.check_benchmark_reader(freeze, validation, computational)

    def check_benchmark_reader(self, freeze, validation, computational):
        bundle = self.root / "installed"
        manifest = build_valid_bundle(bundle)
        inputs = freeze["inputs"]
        manifest.update(dataset_revision=inputs["source_identity"]["wamm_revision"], split_ids=inputs["split_ids"])
        for name, ref in inputs["shared"].items():
            (bundle / ref["path"]).write_bytes((self.root / "budget/selected" / ref["path"]).read_bytes())
            manifest["shared"][name] = ref
        for winner in freeze["winners"]:
            family, artifact = winner["family"], winner["artifact"]
            path = f"{family}.npz"
            (bundle / path).write_bytes((self.selection / artifact["path"]).read_bytes())
            manifest["models"][family] = {"model_version": winner["model_revision"], "path": path, "sha256": artifact["sha256"]}
        (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        write_valid_benchmark_evidence(bundle, manifest, overrides={"validation": validation, "computational": computational})
        with make_client(bundle) as client:
            response = client.get("/api/v1/benchmark")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["current_recommendation_available"], body["recommendation"])
        highest = max(winner["validation"]["macro_f1"] for winner in freeze["winners"])
        self.assertEqual(body["recommendation"]["recommended_model_ids"], [
            winner["family"] for winner in freeze["winners"] if winner["validation"]["macro_f1"] == highest
        ])
        for family in validation:
            self.assertEqual(body["computational"][family]["status"], "current")
            self.assertEqual(body["measurements"]["validation"][family], validation[family])

    def test_does_not_publish_costs_for_a_changed_winning_fit(self):
        freeze = self.freeze()
        journal = (self.selection / freeze["winners"][0]["artifact"]["path"]).with_name("fit.json")
        changed = json.loads(journal.read_bytes())
        changed["resources"]["peak_ram_bytes"] += 1
        journal.write_text(json.dumps(changed), encoding="utf-8")
        output = self.root / "rejected"
        self.assertIn("fit_mismatch", self.measure(output, expected=1))
        self.assertFalse(output.exists())
