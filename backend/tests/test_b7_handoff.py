"""Check the published B7 examples at the installed-artifact and HTTP boundaries."""

from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from jsonschema import Draft202012Validator, FormatChecker

from backend.tests.api_contract import published_api_validator
from backend.tests.b7_fixture import SCENARIOS, install_bundle
from backend.tests.test_bundle_and_readiness import make_client, update_benchmark_digest


DOCS = Path(__file__).resolve().parents[2] / "docs"
BENCHMARK = "/api/v1/benchmark"
OVERVIEW = "/api/v1/overview"
FILES = "/api/v1/evidence/files"
EXPECTED_READS = {
    "current": [(BENCHMARK, 200), (OVERVIEW, 200), (f"{FILES}/timings", 200), (f"{FILES}/notes", 200)],
    "tied": [(BENCHMARK, 200)],
    "historical": [(BENCHMARK, 200), (OVERVIEW, 200), (OVERVIEW, 200)],
    "partial": [(BENCHMARK, 200), (OVERVIEW, 200), (f"{FILES}/notes", 404)],
    "identity-only": [(BENCHMARK, 200), (OVERVIEW, 200)],
    "unavailable": [(BENCHMARK, 503), (OVERVIEW, 200), (f"{FILES}/timings", 404)],
}


class B7HandoffTests(unittest.TestCase):
    def test_schemas_reject_blank_export_keys_and_unknown_record_reasons(self):
        artifact_schema = json.loads((DOCS / "schemas" / "benchmark-artifact-v1.schema.json").read_bytes())
        artifact = json.loads((DOCS / "examples" / "b7-benchmark-artifact-v1.json").read_bytes())
        artifact["experiments"]["ann_curve"]["configuration"]["options"] = {" ": 1}
        self.assertFalse(Draft202012Validator(artifact_schema).is_valid(artifact))

        examples = json.loads((DOCS / "examples" / "b7-api-v1.json").read_bytes())
        response = examples["current"][0]["body"]
        record = response["experiments"]["records"]["ann_curve"]["record"]
        record["results_reason"] = {"code": "UNKNOWN_REASON", "message": "Fixture reason"}
        self.assertFalse(published_api_validator("BenchmarkResponse").is_valid(response))

    def test_published_examples_match_lifespan_reads(self):
        artifact_schema = json.loads((DOCS / "schemas" / "benchmark-artifact-v1.schema.json").read_bytes())
        Draft202012Validator.check_schema(artifact_schema)
        artifact_validator = Draft202012Validator(artifact_schema)
        reference_validator = Draft202012Validator({
            "$defs": artifact_schema["$defs"], "$ref": "#/$defs/ComponentReference",
        })
        examples = json.loads((DOCS / "examples" / "b7-api-v1.json").read_bytes())
        published_artifact = json.loads((DOCS / "examples" / "b7-benchmark-artifact-v1.json").read_bytes())
        artifact_validator.validate(published_artifact)

        self.assertEqual(set(examples), set(SCENARIOS))
        for scenario in SCENARIOS:
            with self.subTest(scenario=scenario), TemporaryDirectory() as directory:
                root = Path(directory)
                bundle = root / "bundle_v1"
                artifact = install_bundle(bundle, scenario)
                artifact_bytes = artifact.read_bytes()
                artifact_json = json.loads(artifact_bytes)
                artifact_validator.validate(artifact_json)
                if scenario == "current":
                    self.assertEqual(artifact_json, published_artifact)
                manifest = json.loads((bundle / "manifest.json").read_bytes())
                reference_validator.validate(manifest["benchmark"])
                self.assertEqual(manifest["benchmark"]["path"], artifact.name)
                self.assertEqual(manifest["benchmark"]["sha256"] == sha256(artifact_bytes).hexdigest(),
                                 scenario != "unavailable")
                self.assertEqual(set(manifest["models"]), {"logistic_regression", "decision_tree", "ann"})
                self.assertCountEqual([(example["path"], example["status"]) for example in examples[scenario]],
                                      EXPECTED_READS[scenario])
                with make_client(bundle, root / "prism.sqlite3") as client:
                    for example in examples[scenario]:
                        with self.subTest(path=example["path"], query=example.get("query")):
                            self.check_example(client, example)

    def check_example(self, client, example):
        path = example["path"]
        response = client.get(path, params=example.get("query"))
        self.assertEqual(response.status_code, example["status"], response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        headers = {name: response.headers[name] for name in example["headers"]}
        self.assertEqual(headers, example["headers"])
        if "body_base64" in example:
            validator = published_api_validator("EvidenceAttachmentHeaders")
            validator.validate(example["headers"])
            validator.validate(headers)
            self.assertEqual(response.content, b64decode(example["body_base64"], validate=True))
            self.assertEqual(int(headers["content-length"]), len(response.content))
            return

        if response.status_code == 503:
            schema = "BenchmarkUnavailableError"
        elif response.status_code == 404:
            schema = "EvidenceFileUnavailableError"
        else:
            schema = "BenchmarkResponse" if path == BENCHMARK else "OverviewResponse"
        self.assertEqual(headers, {"cache-control": "no-store", "content-type": "application/json"})
        self.assertNotIn("content-disposition", response.headers)
        if path == OVERVIEW:
            published_api_validator("OverviewQuery").validate(example["query"])
        validator = published_api_validator(schema, format_checker=FormatChecker())
        body = response.json()
        validator.validate(body)
        if path == OVERVIEW:
            body["read_at"] = example["body"]["read_at"]
        validator.validate(example["body"])
        self.assertEqual(body, example["body"])

    def test_restart_reloads_export_while_file_availability_is_live(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            bundle = root / "bundle_v1"
            artifact = install_bundle(bundle, "current")
            db = root / "prism.sqlite3"
            with make_client(bundle, db) as client:
                baseline = client.get(BENCHMARK).json()
                self.assertTrue(baseline["current_recommendation_available"])
                file_url = baseline["files"][0]["url"]
                export = json.loads(artifact.read_bytes())
                del export["validation"]
                artifact.write_text(json.dumps(export), encoding="utf-8")
                update_benchmark_digest(bundle)
                self.assertEqual(client.get(BENCHMARK).json(), baseline)
                (bundle / "evidence" / export["files"][0]["relative_path"]).unlink()
                self.assertEqual(client.get(BENCHMARK).json()["files"][0]["availability"], "unavailable")
                self.assertEqual(client.get(file_url).status_code, 404)
            with make_client(bundle, db) as client:
                response = client.get(BENCHMARK)
                self.assertEqual(response.status_code, 200, response.text)
                body = response.json()
                self.assertTrue(body["evidence_is_current"])
                self.assertEqual(body["recommendation"]["reason"]["code"], "VALIDATION_UNAVAILABLE")
                self.assertEqual(body["held_out_comparison"]["status"], "current")
