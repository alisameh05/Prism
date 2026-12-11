"""Exercise the independent M6 verification and M7 handoff through the offline CLI."""

import hashlib
from decimal import Decimal
from io import BytesIO
import json
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from httpx import Response
import jsonschema
import numpy as np
from fastapi.testclient import TestClient
from starlette.responses import RedirectResponse

from backend.api.routes_models import create_prediction
from backend.config import load_settings
from backend.main import create_app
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

    @staticmethod
    def directory_link(link, target):
        if os.name == "nt":
            from _winapi import CreateJunction

            CreateJunction(str(target), str(link))
        else:
            link.symlink_to(target, target_is_directory=True)

    def verify(self, output, *extra, expected=0):
        return self.invoke(
            "verify-m6-benchmark", *self.common, "--held-out-dir", self.scoring, "--scoring-id", self.scoring_id,
            "--costs-dir", self.costs, "--bundle-id", "fixture-m7", "--output-dir", output,
            *extra, expected=expected,
        )

    def export(self, handoff, installed, *extra, expected=0):
        return self.invoke(
            "export-bundle", "--handoff-dir", handoff, "--verification-id", self.digest(handoff / "verification.json"),
            "--output-dir", installed, *extra, expected=expected,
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
        self.export(output, installed)
        manifest = json.loads((installed / "manifest.json").read_bytes())
        self.assertEqual(manifest["bundle_id"], "fixture-m7")
        self.assertEqual(manifest["dataset_revision"], result["source_identity"]["wamm_revision"])
        self.assertEqual(manifest["split_ids"], result["split_ids"])
        models = manifest["models"]
        self.assertEqual(set(models), {"logistic_regression", "decision_tree", "ann"})
        for family, ref in models.items():
            original = result["models"][family]
            artifact = installed / ref["path"]
            self.assertEqual(artifact.name, ref["path"])
            self.assertEqual(ref["model_version"], original["model_version"])
            self.assertEqual(ref["sha256"], self.digest(artifact))
            self.assertEqual(artifact.read_bytes(), (output / original["path"]).read_bytes())
            with np.load(artifact, allow_pickle=False) as archive:
                self.assertTrue(archive.files)
                for name in archive.files:
                    self.assertIn(archive[name].dtype, (np.dtype("float64"), np.dtype("int64")))
        for name, ref in manifest["shared"].items():
            self.assertEqual(ref["path"], f"{name}.json")
            artifact = installed / ref["path"]
            self.assertEqual(ref["sha256"], self.digest(artifact))
            self.assertEqual(artifact.read_bytes(), (output / "shared" / ref["path"]).read_bytes())
        self.assertEqual(manifest["benchmark"], {"path": "benchmark.json", "sha256": self.digest(benchmark)})
        self.assertEqual((installed / "benchmark.json").read_bytes(), benchmark.read_bytes())

        with make_client(installed, allow_mocks="0") as client:
            readiness = client.get("/api/v1/readiness")
            response = client.get("/api/v1/benchmark")
        self.assertEqual(readiness.status_code, 200)
        self.assertEqual(
            {model["model_id"]: (model["status"], model["source"], model["model_version"])
             for model in readiness.json()["models"]},
            {family: ("ready", "trained", artifact["model_version"]) for family, artifact in result["models"].items()},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["current_recommendation_available"], body["recommendation"])
        for family in models:
            self.assertEqual(body["computational"][family]["status"], "current")
            self.assertEqual(body["measurements"]["validation"][family], evidence["validation"][family])
            held_out = body["measurements"]["held_out"][family]
            self.assertEqual(held_out["status"], "current")
            self.assertEqual(held_out["result"]["metrics"], evidence["held_out"][family]["metrics"])

        parity = json.loads((installed / "evidence/parity_fixtures.json").read_bytes())
        self.assertEqual(parity["schema_version"], 1)
        self.assertEqual(parity["bundle_id"], manifest["bundle_id"])
        self.assertEqual(parity["feature_order"], evidence["feature_names"])
        self.assertEqual(parity["class_order"], [label["class_id"] for label in evidence["classes"]])
        self.assertGreaterEqual(len(parity["fixtures"]), 2)
        preprocessor = json.loads((output / "shared/preprocessor.json").read_bytes())
        length_index = parity["feature_order"].index("log_request_length")
        for fixture in parity["fixtures"].values():
            vector = fixture["feature_vector"]
            self.assertEqual(len(vector), len(parity["feature_order"]))
            self.assertEqual(
                vector[length_index],
                (np.log1p(len(fixture["request_text"].replace("\r\n", "\n"))) - preprocessor["mean"][length_index]) / preprocessor["std"][length_index],
            )
            self.assertEqual(set(fixture["models"]), set(models))
            for family, prediction in fixture["models"].items():
                probabilities = prediction["probabilities"]
                self.assertEqual(len(probabilities), len(parity["class_order"]))
                self.assertAlmostEqual(sum(probabilities), 1.0)
                winner = int(np.argmax(probabilities))
                self.assertEqual(prediction["class_id"], parity["class_order"][winner])
                self.assertEqual(prediction["class_label"], evidence["classes"][winner]["display_label"])
                self.assertEqual(prediction["classification"], "normal" if prediction["class_id"] == "normal" else "malicious")
                self.assertEqual(prediction["confidence"], probabilities[winner])
                self.assertEqual(prediction["model_version"], models[family]["model_version"])

        self.invoke("verify-parity", "--bundle-dir", installed)

    def test_parity_rejects_probability_drift_with_the_same_winning_class(self):
        self.prepare_evidence()
        handoff, installed = (self.root / name for name in ("verified", "installed"))
        self.verify(handoff)
        self.export(handoff, installed)
        path = installed / "evidence/parity_fixtures.json"
        parity = json.loads(path.read_bytes())
        fixture = parity["fixtures"]["get-status"]
        prediction = fixture["models"]["logistic_regression"]
        probabilities = prediction["probabilities"]
        winner = int(np.argmax(probabilities))
        loser = 1 - winner  # The inert handoff has two classes.
        original = probabilities[loser]
        direction = 1 if original < 0.25 else -1

        probabilities[loser] = original + direction * 5e-7
        path.write_text(json.dumps(parity), encoding="utf-8")
        self.invoke("verify-parity", "--bundle-dir", installed)

        probabilities[loser] = original + direction * 1e-4
        self.assertEqual(int(np.argmax(probabilities)), winner)
        self.assertEqual(probabilities[winner], prediction["confidence"])
        path.write_text(json.dumps(parity), encoding="utf-8")
        failure = self.invoke("verify-parity", "--bundle-dir", installed, expected=1)
        self.assertIn("probability_mismatch", failure)
        self.assertIn("get-status / logistic_regression", failure)
        self.assertNotIn(fixture["request_text"], failure)

    def write_m5_evidence(self, handoff, m5, *, loss=0.125):
        receipt = json.loads((handoff / "verification.json").read_bytes())
        freeze = json.loads((handoff / "selection/freeze.json").read_bytes())
        inputs = dict(freeze["inputs"])
        revision = receipt["source_identity"]["wamm_revision"]
        ann = "ann"
        validation = {"split": "validation", "split_id": receipt["split_ids"]["validation"], "sample_count": inputs["cohorts"]["validation"]["rows"]}
        report_path = "original/ann-widths/experiment.json"
        figure_path = "original/ann-widths/loss.svg"
        (m5 / report_path).parent.mkdir(parents=True, exist_ok=True)
        m5_revision = "sha256:" + "a" * 64
        (m5 / report_path).write_text(json.dumps({
            "experiment_version": 1, "status": "complete", "study": "ann-widths", "model_id": ann,
            "inputs_id": freeze["inputs_id"], "inputs": inputs, "plot": "loss.svg",
            "measurement": {"method": {"scope": "fixture training and validation scoring"}},
            "variants": {
                "width-16": {
                    "status": "complete", "model_revision": m5_revision, "validation": {"macro_f1": 0.375},
                    "epochs": [{"epoch": 1, "training_loss": loss, "validation_loss": 0.25}],
                },
                "width-32": {
                    "status": "complete", "model_revision": "sha256:" + "b" * 64,
                    "validation": {"macro_f1": 0.25},
                },
            },
        }), encoding="utf-8")
        (m5 / figure_path).write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"/>')
        attachment_sources = {
            "ann-widths-measurements": report_path,
            "ann-widths-ann-figure": figure_path,
        }
        qualification = {
            "inputs_id": freeze["inputs_id"], "inputs": inputs,
            "studies": {"ann-widths": {
                "status": "complete",
                "original": {"path": report_path, "sha256": self.digest(m5 / report_path)},
                "figures": [{"original": {"path": figure_path, "sha256": self.digest(m5 / figure_path)}}],
            }},
            "benchmark_contract_examples": {
                "experiments": {"ann-widths-width-16": {
                    "model_id": ann, "model_version": m5_revision, "dataset_revision": revision,
                    "configuration": {"inputs_id": freeze["inputs_id"], "variant": "width-16"},
                    "seed": 116, "changed_variable": "hidden_width", "cohort": validation, "protocol": "ann-widths",
                    "measurement_conditions": {"hardware": "fixture CPU", "software_versions": {"python": "fixture"}},
                    "results": {
                        "validation_macro_f1": {"value": 0.375},
                        "fit_wall_time": {"value": 1.5, "unit": "seconds"},
                    },
                    "evidence_file_ids": list(attachment_sources),
                }},
                "files": [
                    {"file_id": file_id, "relative_path": path, "title": file_id}
                    for file_id, path in attachment_sources.items()
                ],
            },
        }
        qualification_path = m5 / "qualification.json"
        qualification_path.write_text(json.dumps(qualification), encoding="utf-8")
        return attachment_sources

    def install_offline(self, handoff, m5, root, *extra, expected=0):
        return self.invoke(
            "install-offline", "--m6-handoff-dir", handoff,
            "--verification-id", self.digest(handoff / "verification.json"),
            "--dataset-handoff-dir", self.handoff, "--split-dir", self.root / "split",
            "--m5-evidence-dir", m5, "--m5-qualification-id", self.digest(m5 / "qualification.json"),
            "--training-budget-dir", self.root / "budget", "--install-dir", root,
            *extra, expected=expected,
        )

    def installation_settings(self, root):
        return load_settings({
            "PRISM_INSTALL_DIR": str(root), "PRISM_DB_PATH": str(self.root / "offline.sqlite3"),
            "PRISM_ALLOW_MOCKS": "false",
        })

    def assert_complete_installation(self, settings, handoff, m5):
        self.assertEqual(settings.bundle_dir.parent, settings.samples_dir.parent)
        receipt = json.loads((handoff / "verification.json").read_bytes())
        with TestClient(create_app(settings), base_url=f"http://{settings.host}:{settings.port}") as client:
            response = client.get("/api/v1/readiness")
            self.assertEqual(response.status_code, 200, response.text)
            readiness = response.json()
            self.assertEqual(readiness["sample_pack"]["status"], "ready")
            self.assertEqual(readiness["benchmark_evidence"]["status"], "ready")
            self.assertEqual(
                {row["model_id"]: (row["status"], row["source"], row["model_version"]) for row in readiness["models"]},
                {family: ("ready", "trained", model["model_version"]) for family, model in receipt["models"].items()},
            )
            benchmark = client.get("/api/v1/benchmark").json()
            self.assertTrue(benchmark["evidence_is_current"])
            self.assertEqual(benchmark["held_out_comparison"]["status"], "current")
            download = client.get("/api/v1/evidence/files/ann-widths-measurements")
            self.assertEqual(download.status_code, 200)
            self.assertEqual(download.content, (m5 / "original/ann-widths/experiment.json").read_bytes())
            bulk = client.post(
                "/api/v1/bulk/validate", headers={"Content-Type": "text/csv"},
                content=(settings.samples_dir / "demo_bulk.csv").read_bytes(),
            )
            self.assertEqual(bulk.status_code, 200, bulk.text)
            self.assertEqual(bulk.json()["rejected_records"], 0)
            self.assertEqual(bulk.json()["usable_records"], 2)
        self.invoke("verify-parity", "--bundle-dir", settings.bundle_dir)
        self.invoke(
            "verify-samples", "--bundle-dir", settings.bundle_dir, "--samples-dir", settings.samples_dir,
            "--handoff-dir", self.handoff, "--split-dir", self.root / "split",
        )

    def prepare_served_installation(self, bundle_id="fixture-m7"):
        self.prepare_evidence()
        handoff, m5, root = (self.root / name for name in ("verified", "m5", "offline"))
        self.verify(handoff, "--bundle-id", bundle_id)
        self.write_m5_evidence(handoff, m5)
        self.install_offline(handoff, m5, root)
        generation_id = (root / "current").read_text(encoding="ascii").strip()
        bundle = root / "generations" / generation_id / "bundle_v1"
        manifest = json.loads((bundle / "manifest.json").read_bytes())
        fixture_path = bundle / "evidence/parity_fixtures.json"
        fixture_digest = self.digest(fixture_path)
        model_rows = [
            {"model_id": model_id, "status": "ready", "source": "trained", "model_version": entry["model_version"]}
            for model_id, entry in manifest["models"].items()
        ]
        receipt = self.root / "qualification.json"
        receipt.write_text(json.dumps({
            "status": "qualified",
            "generation_id": generation_id,
            "inspection": {
                "bundle_id": manifest["bundle_id"],
                "sha256": {"parity_fixtures": fixture_digest},
                "trained_readiness": model_rows,
            },
        }), encoding="utf-8")
        return root, bundle, receipt

    def test_served_installation_verifies_the_receipt_against_the_running_app(self):
        root, bundle, receipt = self.prepare_served_installation()
        qualification = json.loads(receipt.read_bytes())
        fixtures = json.loads((bundle / "evidence/parity_fixtures.json").read_bytes())["fixtures"]
        expected_requests = [
            (model_id, fixture["request_text"])
            for fixture in fixtures.values() for model_id in fixture["models"]
        ]
        files_before = {path.relative_to(root): self.digest(path) for path in root.rglob("*") if path.is_file()}
        operator_db = self.root / "operator.sqlite3"
        command = ("verify-served-installation", "--install-dir", root, "--qualification-receipt", receipt)
        sent, saved = [], []
        send = TestClient.send

        def record_predictions(client, request, **kwargs):
            response = send(client, request, **kwargs)
            if request.method == "POST" and request.url.path == "/api/v1/predictions":
                body = json.loads(request.content)
                sent.append((body["model_id"], body["request_text"]))
                self.assertEqual(request.headers["content-type"], "application/json")
                saved.append(response.json()["save_receipt"]["request_id"])
            return response

        with (
            patch.dict(os.environ, {"PRISM_DB_PATH": str(operator_db), "PRISM_ALLOW_MOCKS": "true"}),
            patch.object(TestClient, "send", record_predictions),
        ):
            output = self.invoke(*command)

        self.assertCountEqual(sent, expected_requests)
        self.assertEqual(len(set(saved)), len(expected_requests))
        self.assertNotIn(None, saved)
        result = json.loads(output)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["generation_id"], bundle.parent.name)
        self.assertEqual(result["bundle_id"], "fixture-m7")
        self.assertEqual(result["fixture_sha256"], qualification["inspection"]["sha256"]["parity_fixtures"])
        self.assertEqual(result["fixture_count"], 2)
        self.assertEqual(result["expected_comparisons"], 6)
        self.assertEqual(result["attempted_comparisons"], 6)
        self.assertEqual(result["passing_comparisons"], 6)
        self.assertCountEqual(result["feature_checks"], [
            {"fixture_id": fixture_id, "status": "passed"} for fixture_id in fixtures
        ])
        self.assertCountEqual(result["comparisons"], [
            {"fixture_id": fixture_id, "model_id": model_id, "status": "passed", "failed_fields": []}
            for fixture_id, fixture in fixtures.items() for model_id in fixture["models"]
        ])
        self.assertCountEqual(result["models"], qualification["inspection"]["trained_readiness"])
        self.assertFalse(operator_db.exists())
        self.assertEqual(
            {path.relative_to(root): self.digest(path) for path in root.rglob("*") if path.is_file()}, files_before,
        )

    def test_served_installation_checks_each_http_prediction_field(self):
        root, bundle, receipt = self.prepare_served_installation()
        fixture_id, model_id = "post-note", "ann"
        fixtures = json.loads((bundle / "evidence/parity_fixtures.json").read_bytes())["fixtures"]
        request_text = fixtures[fixture_id]["request_text"]
        confidence = fixtures[fixture_id]["models"][model_id]["confidence"]
        marker = "synthetic response data that should never be printed"
        send = TestClient.send

        for field, value, passing in (
            ("model_id", "decision_tree", False),
            ("model_version", "sha256:" + "f" * 64, False),
            ("source", "mock", False),
            ("class_id", marker, False),
            ("class_label", marker, False),
            ("classification", marker, False),
            ("confidence", confidence - 0.75e-6, True),
            ("confidence", confidence - 1.25e-6, False),
            ("confidence", str(confidence), False),
            ("confidence", "1e309", False),
            ("confidence", True, False),
            ("confidence", -0.1, False),
            ("confidence", 1.1, False),
            ("confidence", None, False),
            ("http_status", 201, False),
            ("response_json", marker, False),
        ):
            with self.subTest(field=field, value=value):
                def change_prediction(client, request, **kwargs):
                    response = send(client, request, **kwargs)
                    if request.method != "POST" or request.url.path != "/api/v1/predictions":
                        return response
                    submitted = json.loads(request.content)
                    if (submitted["model_id"], submitted["request_text"]) != (model_id, request_text):
                        return response
                    self.assertEqual(response.status_code, 200)
                    if field == "http_status":
                        return Response(value, content=response.content)
                    if field == "response_json":
                        return Response(200, text=value)
                    body = {**response.json(), field: value}
                    if value == "1e309":
                        return Response(200, content=json.dumps(body).replace('"1e309"', "1e309"))
                    return Response(200, json=body)

                with patch.object(TestClient, "send", change_prediction):
                    output = self.invoke(
                        "verify-served-installation", "--install-dir", root, "--qualification-receipt", receipt,
                        expected=0 if passing else 1,
                    )
                self.assertNotIn(marker, output)
                self.assertNotIn("Caf", output)
                result = json.loads(output)
                self.assertEqual(result["status"], "verified" if passing else "failed")
                self.assertEqual(result["expected_comparisons"], 6)
                self.assertEqual(result["attempted_comparisons"], 6)
                self.assertEqual(result["passing_comparisons"], 6 if passing else 5)
                self.assertEqual([pair for pair in result["comparisons"] if pair["status"] != "passed"], [] if passing else [
                    {"fixture_id": fixture_id, "model_id": model_id, "status": "failed", "failed_fields": [field]},
                ])

        def app_with_redirected_prediction(settings):
            app = create_app(settings)
            path = "/api/v1/predictions"
            app.add_api_route(path + "/", create_prediction, methods=["POST"])

            @app.middleware("http")
            async def redirect_prediction(request, call_next):
                if request.url.path == path:
                    return RedirectResponse(path + "/")
                return await call_next(request)

            return app

        with patch("prism_ml.served_installation.create_app", app_with_redirected_prediction):
            output = self.invoke(
                "verify-served-installation", "--install-dir", root, "--qualification-receipt", receipt, expected=1,
            )
        result = json.loads(output)
        self.assertEqual(result["attempted_comparisons"], 6)
        self.assertEqual(result["passing_comparisons"], 0)
        self.assertTrue(all(pair["failed_fields"] == ["http_status"] for pair in result["comparisons"]))

    def test_served_installation_reports_safe_identity_and_contract_failures(self):
        bundle_id = "fixture bundle"
        root, bundle, receipt = self.prepare_served_installation(bundle_id)
        output = self.invoke("verify-served-installation", "--install-dir", root, "--qualification-receipt", receipt)
        self.assertEqual(json.loads(output)["bundle_id_sha256"], hashlib.sha256(bundle_id.encode()).hexdigest())
        self.assertNotIn(bundle_id, output)
        fixture_path = bundle / "evidence/parity_fixtures.json"
        original_fixture, original_receipt = fixture_path.read_bytes(), receipt.read_bytes()
        private_marker = "untrusted content included only in the test fixture"

        def check_fails(reason, *, install=root):
            output = self.invoke(
                "verify-served-installation", "--install-dir", install, "--qualification-receipt", receipt, expected=1,
            )
            self.assertIn(f"[verify-served-installation] {reason}:", output)
            self.assertNotIn(str(self.root), output)
            self.assertNotIn(private_marker, output)
            result, _ = json.JSONDecoder().raw_decode(output)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["expected_comparisons"], 6)
            self.assertEqual(result["attempted_comparisons"], 0)
            self.assertEqual(result["passing_comparisons"], 0)
            self.assertEqual(len(result["comparisons"]), 6)
            self.assertTrue(all(pair["status"] == "not_attempted" for pair in result["comparisons"]))
            return output

        def check_fixture_fails(fixture, reason):
            fixture_path.write_text(json.dumps(fixture), encoding="utf-8")
            qualification = json.loads(original_receipt)
            qualification["inspection"]["sha256"]["parity_fixtures"] = self.digest(fixture_path)
            receipt.write_text(json.dumps(qualification), encoding="utf-8")
            return check_fails(reason)

        with self.subTest("unavailable installation"):
            check_fails("installation_unavailable", install=self.root / "absent")
        with self.subTest("stale generation"):
            pointer = root / "current"
            stale = "f" * 64
            stale_dir = bundle.parent.with_name(stale)
            bundle.parent.rename(stale_dir)
            pointer.write_bytes(f"{stale}\n".encode("ascii"))
            self.assertIn(stale, check_fails("generation_mismatch"))
            stale_dir.rename(bundle.parent)
            pointer.write_bytes(f"{bundle.parent.name}\n".encode("ascii"))
        with self.subTest("changed fixture digest"):
            fixture_path.write_bytes(original_fixture + b"\n")
            self.assertIn(self.digest(fixture_path), check_fails("fixture_digest_mismatch"))
            fixture_path.write_bytes(original_fixture)
        with self.subTest("missing public registry family with mocks enabled in the environment"):
            manifest = json.loads((bundle / "manifest.json").read_bytes())
            ann = bundle / manifest["models"]["ann"]["path"]
            artifact = ann.read_bytes()
            ann.unlink()
            with patch.dict(os.environ, {"PRISM_ALLOW_MOCKS": "true"}):
                self.assertIn("ann", check_fails("registry_model_unavailable"))
            ann.write_bytes(artifact)

        for field, value, reason in (
            ("schema_version", True, "fixture_schema_mismatch"),
            ("feature_order", json.loads(original_fixture)["feature_order"][::-1], "fixture_feature_order_mismatch"),
            ("class_order", ["malicious", "normal"], "fixture_class_order_mismatch"),
            ("fixtures", {}, "fixture_identity_mismatch"),
        ):
            with self.subTest(field=field):
                fixture = json.loads(original_fixture)
                fixture[field] = value
                check_fixture_fails(fixture, reason)

        with self.subTest("missing model expectation"):
            fixture = json.loads(original_fixture)
            del fixture["fixtures"]["get-status"]["models"]["ann"]
            output = check_fixture_fails(fixture, "fixture_model_coverage_mismatch")
            self.assertIn("get-status / ann", output)

        with self.subTest("missing fixture"):
            fixture = json.loads(original_fixture)
            del fixture["fixtures"]["post-note"]
            output = check_fixture_fails(fixture, "fixture_identity_mismatch")
            self.assertIn("post-note / logistic_regression, decision_tree, ann", output)

        with self.subTest("feature vector drift"):
            fixture = json.loads(original_fixture)
            vector = fixture["fixtures"]["get-status"]["feature_vector"]
            vector[0] += 0.125
            fixture_path.write_text(json.dumps(fixture), encoding="utf-8")
            qualification = json.loads(original_receipt)
            qualification["inspection"]["sha256"]["parity_fixtures"] = self.digest(fixture_path)
            receipt.write_text(json.dumps(qualification), encoding="utf-8")
            output = self.invoke(
                "verify-served-installation", "--install-dir", root, "--qualification-receipt", receipt, expected=1,
            )
            result = json.loads(output)
            self.assertEqual(result["attempted_comparisons"], 6)
            self.assertEqual(result["passing_comparisons"], 3)
            self.assertCountEqual(result["feature_checks"], [
                {"fixture_id": "get-status", "status": "failed"},
                {"fixture_id": "post-note", "status": "passed"},
            ])
            failed = [pair for pair in result["comparisons"] if pair["status"] == "failed"]
            self.assertCountEqual(failed, [
                {"fixture_id": "get-status", "model_id": family, "status": "failed", "failed_fields": ["feature_vector"]}
                for family in fixture["fixtures"]["get-status"]["models"]
            ])
            self.assertNotIn("feature_vector\":", output)

        for field, value, reason in (
            ("request_text", private_marker, "fixture_identity_mismatch"),
            ("models", {}, "fixture_model_coverage_mismatch"),
        ):
            with self.subTest(field=field):
                fixture = json.loads(original_fixture)
                fixture["fixtures"]["get-status"][field] = value
                self.assertIn("get-status", check_fixture_fails(fixture, reason))

        for field, value, reason in (
            ("confidence", None, "confidence_mismatch"),
            ("probabilities", [-0.1, 1.1], "probability_mismatch"),
            ("class_label", private_marker, "invalid_model_expectation"),
            ("model_version", "sha256:" + "f" * 64, "fixture_revision_mismatch"),
        ):
            with self.subTest(field=field):
                fixture = json.loads(original_fixture)
                fixture["fixtures"]["get-status"]["models"]["ann"][field] = value
                self.assertIn("get-status / ann", check_fixture_fails(fixture, reason))

        fixture_path.write_bytes(original_fixture)
        with self.subTest("mismatched bundle"):
            qualification = json.loads(original_receipt)
            qualification["inspection"]["bundle_id"] = "other-bundle"
            receipt.write_text(json.dumps(qualification), encoding="utf-8")
            check_fails("bundle_mismatch")
        with self.subTest("mismatched served model revision"):
            qualification = json.loads(original_receipt)
            ann_readiness = next(row for row in qualification["inspection"]["trained_readiness"] if row["model_id"] == "ann")
            ann_readiness["model_version"] = "sha256:" + "f" * 64
            receipt.write_text(json.dumps(qualification), encoding="utf-8")
            self.assertIn("ann", check_fails("registry_revision_mismatch"))

    def test_offline_cli_publishes_a_complete_installation_from_an_empty_root(self):
        self.prepare_evidence()
        handoff, m5, root = (self.root / name for name in ("verified", "m5", "offline"))
        self.verify(handoff)
        self.write_m5_evidence(handoff, m5)
        root.mkdir()

        self.assertIn("Offline installation verified", self.install_offline(handoff, m5, root))
        configured = self.installation_settings(root)
        self.assert_complete_installation(configured, handoff, m5)

        configured.samples_dir.rename(configured.samples_dir.with_name("samples-away"))
        with TestClient(create_app(self.installation_settings(root)), base_url="http://127.0.0.1:8000") as client:
            response = client.get("/api/v1/readiness")
            self.assertEqual(response.status_code, 200)
            readiness = response.json()
            self.assertEqual(readiness["sample_pack"]["status"], "unavailable")
            self.assertEqual(readiness["benchmark_evidence"]["status"], "ready")
            self.assertTrue(all(model["status"] == "ready" for model in readiness["models"]))

    def test_failed_replacement_keeps_active_installation_usable_and_retry_publishes(self):
        self.prepare_evidence()
        handoff, m5, previous_m5, root = (self.root / name for name in ("verified", "m5", "previous-m5", "offline"))
        self.verify(handoff)
        self.write_m5_evidence(handoff, previous_m5)
        self.write_m5_evidence(handoff, m5, loss=0.5)
        self.install_offline(handoff, previous_m5, root)
        previous = self.installation_settings(root)
        replace = os.replace

        def interrupt_publication(source, target):
            if target == root / "current":
                self.assertEqual(self.installation_settings(root), previous)
                raise OSError("private failure details")
            return replace(source, target)

        with patch("prism_ml.offline_installation.os.replace", side_effect=interrupt_publication):
            failure = self.install_offline(handoff, m5, root, expected=1)
        self.assertIn("[install_offline] filesystem_error", failure)
        self.assertNotIn("private failure details", failure)
        self.assertNotIn("Offline installation verified", failure)
        self.assertEqual(self.installation_settings(root), previous)
        self.assert_complete_installation(previous, handoff, previous_m5)

        successful = self.install_offline(handoff, m5, root)
        current = self.installation_settings(root)
        self.assertNotEqual(current.bundle_dir, previous.bundle_dir)
        self.assert_complete_installation(current, handoff, m5)
        self.assert_complete_installation(previous, handoff, previous_m5)
        self.assertEqual(self.install_offline(handoff, m5, root), successful)
        self.assertEqual(self.installation_settings(root), current)
        self.assertEqual(set((root / "generations").iterdir()), {previous.bundle_dir.parent, current.bundle_dir.parent})

    def test_retry_recovers_from_a_damaged_unpublished_generation(self):
        self.prepare_evidence()
        handoff, m5, root = (self.root / name for name in ("verified", "m5", "offline"))
        self.verify(handoff)
        self.write_m5_evidence(handoff, m5)
        rename = Path.rename

        def damage_after_rename(source, target):
            result = rename(source, target)
            if target.parent == root / "generations":
                (target / "samples" / "demo_bulk.csv").write_bytes(b"")
            return result

        with patch.object(Path, "rename", damage_after_rename):
            failure = self.install_offline(handoff, m5, root, expected=1)
        self.assertIn("[install_offline] installed_digest_mismatch", failure)
        self.assertFalse((root / "current").exists())

        output = self.install_offline(handoff, m5, root)
        current = self.installation_settings(root)
        self.assert_complete_installation(current, handoff, m5)
        self.assertEqual(self.install_offline(handoff, m5, root), output)
        self.assertEqual(self.installation_settings(root), current)

    def test_installs_m5_evidence_and_preserves_precision_through_benchmark_reader(self):
        self.prepare_evidence()
        handoff, installed, m5 = (self.root / name for name in ("verified", "installed", "m5"))
        self.verify(handoff)
        receipt_path = handoff / "verification.json"
        receipt = json.loads(receipt_path.read_bytes())
        benchmark_path = handoff / "benchmark.json"
        benchmark = json.loads(benchmark_path.read_bytes())
        lr, tree, ann = ("logistic_regression", "decision_tree", "ann")
        for family, token in ((lr, "TIED"), (tree, "TIED"), (ann, "LOWER")):
            benchmark["validation"][family]["macro_f1"] = token
        benchmark_path.write_text(
            json.dumps(benchmark).replace('"TIED"', "0.8123456789012345679").replace('"LOWER"', "0.8123456789012345678"),
            encoding="utf-8",
        )
        receipt["files"]["benchmark.json"] = self.digest(benchmark_path)
        receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
        attachment_sources = self.write_m5_evidence(handoff, m5)
        inputs = json.loads((handoff / "selection/freeze.json").read_bytes())["inputs"]
        validation = {"split": "validation", "split_id": receipt["split_ids"]["validation"], "sample_count": inputs["cohorts"]["validation"]["rows"]}
        m5_revision = "sha256:" + "a" * 64
        report_path = attachment_sources["ann-widths-measurements"]
        qualification_path = m5 / "qualification.json"
        qualification = json.loads(qualification_path.read_bytes())
        options = (
            "--m5-evidence-dir", m5, "--m5-qualification-id", self.digest(qualification_path),
            "--dataset-handoff-dir", self.handoff, "--training-budget-dir", self.root / "budget",
        )

        self.export(handoff, installed, *options)
        completed = installed / "benchmark.json"
        original = json.loads(benchmark_path.read_bytes(), parse_float=Decimal)
        packaged = json.loads(completed.read_bytes(), parse_float=Decimal)
        self.assertEqual({key: packaged[key] for key in original}, original)
        self.assertEqual(json.loads((installed / "manifest.json").read_bytes())["benchmark"]["sha256"], self.digest(completed))
        schema = Path(__file__).resolve().parents[2] / "docs/schemas/benchmark-artifact-v1.schema.json"
        jsonschema.Draft202012Validator(json.loads(schema.read_bytes())).validate(json.loads(completed.read_bytes()))

        with make_client(installed, allow_mocks="false") as client:
            response = client.get("/api/v1/benchmark")
            self.assertEqual(response.status_code, 200, response.text)
            body = response.json()
            self.assertTrue(body["evidence_is_current"])
            self.assertEqual(body["recommendation"]["recommended_model_ids"], [lr, tree])
            self.assertEqual(body["held_out_comparison"]["status"], "current")
            self.assertEqual(body["dataset_preparation"]["status"], "current")
            dataset = body["dataset_preparation"]["record"]
            self.assertEqual(dataset["cleaning"]["retained_rows"], 24)
            self.assertEqual(dataset["duplicate_grouping"]["grouped_rows"], 24)
            self.assertEqual(dataset["training_subset"]["selected"]["candidate_id"], inputs["cohorts"]["train"]["candidate_id"])
            self.assertTrue(dataset["training_subset"]["attempts"][0]["fits"])
            splits = dataset["splits"]
            self.assertEqual(splits["validation"]["label_support"], inputs["cohorts"]["validation"]["class_rows"])
            self.assertEqual(splits["test"]["label_support"], {
                row["class_id"]: row["support"] for row in benchmark["held_out"][ann]["per_class"]
            })
            experiment = body["experiments"]["records"]["ann-widths-width-16"]
            self.assertEqual(experiment["status"], "historical")
            self.assertEqual(experiment["record"]["model_version"], m5_revision)
            self.assertEqual(experiment["record"]["cohort"], validation)
            results = experiment["record"]["results"]
            training = {
                "split": "train", "split_id": receipt["split_ids"]["train"],
                "sample_count": inputs["cohorts"]["train"]["rows"],
            }
            self.assertEqual(results["fit_wall_time"]["record"]["cohort"], training)
            self.assertEqual(results["training_loss_curve"]["record"], {
                "value": [{"epoch": 1, "loss": 0.125}], "cohort": training,
            })
            self.assertEqual(results["validation_loss_curve"]["record"], {
                "value": [{"epoch": 1, "loss": 0.25}], "cohort": validation,
            })
            self.assertEqual(results["width_comparison"]["record"]["value"], {
                "width-16": {"model_version": m5_revision, "validation_macro_f1": 0.375},
                "width-32": {"model_version": "sha256:" + "b" * 64, "validation_macro_f1": 0.25},
            })
            for entry in body["files"]:
                downloaded = client.get(entry["url"])
                self.assertEqual(downloaded.status_code, 200, entry)
                stored = next(file for file in packaged["files"] if file["file_id"] == entry["file_id"])
                self.assertEqual(downloaded.content, (installed / "evidence" / stored["relative_path"]).read_bytes())
                if entry["file_id"] in attachment_sources:
                    self.assertEqual(downloaded.content, (m5 / attachment_sources[entry["file_id"]]).read_bytes())
                if entry["file_id"] == "m6-validation-freeze":
                    self.assertEqual(downloaded.content, (handoff / "selection/freeze.json").read_bytes())
            self.assertEqual(set(entry["file_id"] for entry in body["files"]), {
                *attachment_sources, "m5-qualification", "m5-notebook", "m5-python", "m5-instructions",
                "m6-validation-freeze", "m6-validation-selection",
            })
            linked = installed / "evidence/m5/original"
            outside = linked.rename(installed / "outside-evidence")
            self.directory_link(linked, outside)
            self.assertEqual(client.get("/api/v1/evidence/files/ann-widths-measurements").status_code, 404)

        rejected = self.root / "rejected"
        outside = self.root / "external-study"
        outside.mkdir()
        (outside / "experiment.json").write_bytes((m5 / report_path).read_bytes())
        self.directory_link(m5 / "linked", outside)
        for path in ("../external-study/experiment.json", "linked/experiment.json"):
            with self.subTest(path=path):
                modified = json.loads(json.dumps(qualification))
                modified["studies"]["ann-widths"]["original"]["path"] = path
                modified["benchmark_contract_examples"]["files"][0]["relative_path"] = path
                qualification_path.write_text(json.dumps(modified), encoding="utf-8")
                escaped = (
                    "--m5-evidence-dir", m5, "--m5-qualification-id", self.digest(qualification_path),
                )
                self.assertIn("component_path_invalid", self.export(handoff, rejected, *escaped, expected=1))
                self.assertFalse(rejected.exists())
        malformed = json.loads(json.dumps(qualification))
        malformed["benchmark_contract_examples"]["experiments"]["ann-widths-width-16"]["results"]["secondary"] = {
            "unit": "seconds",
        }
        qualification_path.write_text(json.dumps(malformed), encoding="utf-8")
        self.export(
            handoff, rejected, "--m5-evidence-dir", m5,
            "--m5-qualification-id", self.digest(qualification_path), expected=1,
        )
        self.assertFalse(rejected.exists())
        qualification_path.write_text(json.dumps(qualification), encoding="utf-8")
        invalid = json.loads(benchmark_path.read_bytes())
        invalid["models"][ann]["model_version"] = "stale-ann"
        benchmark_path.write_text(json.dumps(invalid), encoding="utf-8")
        receipt["files"]["benchmark.json"] = self.digest(benchmark_path)
        receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
        self.assertIn("benchmark_mismatch", self.export(handoff, rejected, *options, expected=1))
        self.assertFalse(rejected.exists())

    def test_export_rejects_substituted_winner_and_altered_shared_state(self):
        self.prepare_evidence()
        handoff = self.root / "verified"
        installed = self.root / "installed"
        self.verify(handoff)
        receipt_path = handoff / "verification.json"
        receipt_bytes = receipt_path.read_bytes()
        receipt = json.loads(receipt_bytes)
        winner = receipt["models"]["logistic_regression"]["path"]
        with np.load(handoff / winner, allow_pickle=False) as archive:
            substitute = BytesIO()
            np.savez(substitute, weights=archive["weights"], bias=archive["bias"] + 1.0)
        shared = "shared/preprocessor.json"
        preprocessor = json.loads((handoff / shared).read_bytes())
        preprocessor["mean"][0] += 1.0

        for name, altered in ((winner, substitute.getvalue()), (shared, json.dumps(preprocessor).encode("utf-8"))):
            with self.subTest(name=name):
                path = handoff / name
                original = path.read_bytes()
                try:
                    path.write_bytes(altered)
                    diagnostic = self.export(handoff, installed, expected=1)
                    self.assertIn("component_digest_mismatch", diagnostic)
                    self.assertNotIn(str(self.root), diagnostic)
                    self.assertFalse(installed.exists())

                    # Even a receipt whose file index matches the substitution
                    # must agree with the independently frozen artifact digest.
                    modified = json.loads(receipt_bytes)
                    modified["files"][name] = self.digest(path)
                    receipt_path.write_text(json.dumps(modified), encoding="utf-8")
                    self.assertIn("handoff_mismatch", self.export(handoff, installed, expected=1))
                    self.assertFalse(installed.exists())
                finally:
                    path.write_bytes(original)
                    receipt_path.write_bytes(receipt_bytes)

        self.export(handoff, installed)
        def installed_files():
            return {path.relative_to(installed): self.digest(path) for path in installed.rglob("*") if path.is_file()}

        original_files = installed_files()
        self.assertIn("output_dir_exists", self.export(handoff, installed, expected=1))
        self.assertEqual(installed_files(), original_files)

    def test_export_requires_receipt_pin_and_matching_identities(self):
        self.prepare_evidence()
        handoff = self.root / "verified"
        installed = self.root / "installed"
        self.verify(handoff)
        receipt_path = handoff / "verification.json"
        pin = self.digest(receipt_path)
        original = receipt_path.read_bytes()
        for field, value in (
            ("bundle_id", "different-bundle"),
            ("source_identity", {"wamm_revision": "different-revision"}),
            ("split_ids", {"train": "different-train", "validation": "different-validation", "test": "different-test"}),
        ):
            with self.subTest(field=field):
                modified = json.loads(original)
                modified[field] = value
                receipt_path.write_text(json.dumps(modified), encoding="utf-8")
                self.assertIn("component_digest_mismatch", self.export(handoff, installed, "--verification-id", pin, expected=1))
                reason = "benchmark_mismatch" if field == "bundle_id" else "handoff_mismatch"
                self.assertIn(reason, self.export(handoff, installed, expected=1))
                self.assertFalse(installed.exists())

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
