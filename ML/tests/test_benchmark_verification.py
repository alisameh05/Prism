"""Exercise the independent M6 verification and M7 handoff through the offline CLI."""

import hashlib
import json
from pathlib import Path
import re
import shutil
import unittest

import jsonschema

from backend.tests.test_bundle_and_readiness import make_client
from tests.test_experiments import ExperimentCLIFixture


class BenchmarkVerificationTests(ExperimentCLIFixture, unittest.TestCase):
    def prepare_evidence(self):
        self.selection = self.root / "selection"
        self.scoring = self.root / "held-out"
        self.costs = self.root / "costs"
        self.selected = self.root / "budget/selected"
        self.invoke(
            "select-validation-winners", "--inputs-dir", self.bundle, "--inputs-id", self.snapshot(),
            "--split-dir", self.root / "split", "--selected-dir", self.selected,
            "--output-dir", self.selection,
        )
        self.freeze_id = self.digest(self.selection / "freeze.json")
        self.common = (
            "--freeze-dir", self.selection, "--freeze-id", self.freeze_id,
            "--handoff-dir", self.handoff, "--split-dir", self.root / "split",
            "--selected-dir", self.selected,
        )
        scoring = self.invoke("score-held-out", *self.common, "--output-dir", self.scoring)
        self.scoring_id = scoring.strip().split()[-1]
        self.assertEqual(self.scoring_id, self.digest(self.scoring / "scoring.json"))
        self.invoke("measure-winner-costs", *self.common, "--output-dir", self.costs)

    @staticmethod
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def verify(self, output, *extra, expected=0):
        return self.invoke(
            "verify-m6-benchmark", *self.common, "--held-out-dir", self.scoring, "--scoring-id", self.scoring_id,
            "--costs-dir", self.costs, "--bundle-id", "fixture-m7", "--output-dir", output,
            *extra, expected=expected,
        )

    def test_publishes_and_replays_evidence_the_existing_reader_accepts(self):
        self.prepare_evidence()
        output = self.root / "m7"
        self.verify(output)
        result = json.loads((output / "verification.json").read_bytes())
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["bundle_id"], "fixture-m7")
        self.assertEqual(result["freeze_sha256"], self.freeze_id)
        self.assertEqual(result["scoring_sha256"], self.scoring_id)
        for name, digest in result["files"].items():
            self.assertEqual(self.digest(output / name), digest)
        benchmark = output / "benchmark.json"
        evidence = json.loads(benchmark.read_bytes())
        schema = Path(__file__).resolve().parents[2] / "docs/schemas/benchmark-artifact-v1.schema.json"
        jsonschema.Draft202012Validator(json.loads(schema.read_bytes())).validate(evidence)

        replay = self.root / "replay"
        args = result["replay"]["verify"]["command"][3:]
        args[args.index("--output-dir") + 1] = str(replay)
        self.invoke(*args)
        self.assertEqual((replay / "benchmark.json").read_bytes(), benchmark.read_bytes())

        installed = self.root / "installed"
        shutil.copytree(output / "shared", installed)
        shutil.copyfile(benchmark, installed / benchmark.name)
        models = {}
        for family, artifact in result["models"].items():
            name = f"{family}.npz"
            shutil.copyfile(output / artifact["path"], installed / name)
            models[family] = {"model_version": artifact["model_version"], "path": name, "sha256": artifact["sha256"]}
        manifest = {
            "bundle_schema_version": 1, "bundle_id": result["bundle_id"],
            "dataset_revision": result["source_identity"]["wamm_revision"], "split_ids": result["split_ids"],
            "feature_schema_version": evidence["feature_schema_version"], "label_schema_version": evidence["label_schema_version"],
            "models": models,
            "shared": {name: {"path": f"{name}.json", "sha256": result["files"][f"shared/{name}.json"]}
                       for name in ("labels", "preprocessor")},
            "benchmark": {"path": benchmark.name, "sha256": self.digest(benchmark)},
        }
        (installed / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        with make_client(installed) as client:
            response = client.get("/api/v1/benchmark")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["current_recommendation_available"], body["recommendation"])
        for family in models:
            self.assertEqual(body["computational"][family]["status"], "current")
            self.assertEqual(body["measurements"]["validation"][family], evidence["validation"][family])
            held_out = body["measurements"]["held_out"][family]
            self.assertEqual(held_out["status"], "current")
            self.assertEqual(held_out["result"]["metrics"], evidence["held_out"][family]["metrics"])

    def assert_rejected(self, path, change, reason, *, digest_report=None, verify_args=(), repin_scoring=False):
        original = path.read_bytes()
        report_bytes = digest_report.read_bytes() if digest_report else None
        output = self.root / "rejected"
        try:
            path.write_bytes(change(original))
            if digest_report:
                report = json.loads(report_bytes)
                report["files"][path.name] = self.digest(path)
                digest_report.write_text(json.dumps(report), encoding="utf-8")
            if repin_scoring:
                verify_args = (*verify_args, "--scoring-id", self.digest(self.scoring / "scoring.json"))
            self.assertIn(reason, self.verify(output, *verify_args, expected=1))
            self.assertFalse(output.exists())
        finally:
            path.write_bytes(original)
            if digest_report:
                digest_report.write_bytes(report_bytes)

    def test_rejects_altered_evidence_and_incomplete_runs(self):
        self.prepare_evidence()
        output = self.root / "verified"
        self.verify(output)
        benchmark = output / "benchmark.json"
        family = "logistic_regression"

        def change_json(change):
            def mutate(payload):
                document = json.loads(payload)
                change(document)
                return json.dumps(document).encode()
            return mutate

        def change_ledger(change):
            def mutate(payload):
                rows = [json.loads(line) for line in payload.splitlines()]
                change(rows)
                return "".join(json.dumps(row) + "\n" for row in rows).encode()
            return mutate

        def change_reference(rows):
            for row in rows[1:]:
                if row["reference_class"] != rows[0]["reference_class"]:
                    rows[0]["reference_class"] = row["reference_class"]
                    return
            self.fail("Fixture requires different reference classes.")

        self.assert_rejected(
            self.scoring / "predictions.jsonl", change_ledger(change_reference), "evidence_digest_mismatch",
            digest_report=self.scoring / "scoring.json",
        )
        for change in (
            change_reference,
            lambda rows: rows.__setitem__(0, rows[1]),
            lambda rows: rows[0].update(member_key="0" * 64),
            lambda rows: rows[0].update(model_version="other-winner"),
            lambda rows: rows.pop(),
        ):
            with self.subTest(ledger_change=change):
                self.assert_rejected(
                    self.scoring / "predictions.jsonl", change_ledger(change), "ledger_mismatch",
                    digest_report=self.scoring / "scoring.json", repin_scoring=True,
                )
        self.assert_rejected(
            self.scoring / "scoring.json", change_json(lambda record: record.update(status="interrupted")), "export_mismatch",
            repin_scoring=True,
        )
        self.assert_rejected(
            self.scoring / "held_out.json",
            change_json(lambda record: record["held_out"][family]["confusion_matrix"]["counts"][0].__setitem__(0, 999)),
            "held_out_mismatch", digest_report=self.scoring / "scoring.json", repin_scoring=True,
        )

        # This numeric change has the same nearest binary float as the original score.
        def extra_precision(payload, field):
            pattern = rb'("' + field + rb'": \d+\.\d+)'
            changed, count = re.subn(pattern, rb'\g<1>000000000000000000001', payload, count=1)
            self.assertEqual(count, 1)
            self.assertEqual(json.loads(changed), json.loads(payload))
            return changed

        for change in (
            lambda payload: extra_precision(payload, b"accuracy"),
            lambda payload: payload.decode("utf-8").encode("utf-16"),
            lambda payload: b"\xef\xbb\xbf" + payload,
            change_json(lambda record: record["models"][family].update(model_version="other-winner")),
            change_json(lambda record: record["held_out"][family]["confusion_matrix"]["row_shares"][0].__setitem__(0, 0.999)),
        ):
            with self.subTest(benchmark_change=change):
                self.assert_rejected(benchmark, change, "benchmark_mismatch", verify_args=("--benchmark", benchmark))

        raw_costs = self.costs / "winner_costs.json"
        self.assert_rejected(
            raw_costs, lambda payload: extra_precision(payload, b"fit_wall_seconds"), "fit_or_artifact_mismatch",
        )
        for change in ({"system": "Invented OS"}, {"physical_ram_source": "unrecognized"}):
            self.assert_rejected(
                raw_costs, change_json(lambda record: record["timing_conditions"].update(change)), "timing_conditions_mismatch",
            )
        for key in ("fit_wall_seconds", "peak_ram_bytes"):
            self.assert_rejected(
                raw_costs, change_json(lambda record: record["models"][family]["fit"]["resources"].__setitem__(key, 0)),
                "fit_or_artifact_mismatch",
            )
        self.assert_rejected(
            raw_costs, change_json(lambda record: record["models"][family]["artifact"].update(bytes=0)),
            "fit_or_artifact_mismatch",
        )
        for key, replacement, reason in (
            ("request_count", 1000, "timing_samples_mismatch"), ("duration_ns", 1, "computational_mismatch"),
        ):
            self.assert_rejected(
                raw_costs,
                change_json(lambda record: record["models"][family]["timings"]["test_throughput"]["measured"][0].update(
                    {key: replacement},
                )),
                reason,
            )
        self.assert_rejected(
            self.costs / "computational.json",
            change_json(lambda record: record["computational"][family]["metrics"]["serialized_model_size"].update(value=0)),
            "computational_mismatch", digest_report=raw_costs,
        )


if __name__ == "__main__":
    unittest.main()
