"""Check the published B5 contract against the public FastAPI test seam."""

from functools import cache
import json
from pathlib import Path
import re
from typing import Any
from unittest import TestCase

from jsonschema import Draft202012Validator


GENERATED_FIELDS = {
    "staging_id", "run_id", "run_item_id", "request_id", "alert_id",
    "created_at", "updated_at", "finished_at", "analyzed_at", "inference_time_ms",
}


@cache
def _api_document() -> str:
    return (Path(__file__).resolve().parents[2] / "docs" / "API.md").read_text(encoding="utf-8")


@cache
def _validator(name: str) -> Draft202012Validator:
    section = _api_document().split("### JSON schemas\n", 1)[1]
    schema = json.loads(section.split("```json\n", 1)[1].split("\n```", 1)[0])
    schema["$ref"] = f"#/$defs/{name}"
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


def assert_b5_schema(test: TestCase, name: str, body: Any) -> None:
    error = next(_validator(name).iter_errors(body), None)
    if error is not None:
        test.fail(f"{name} at {error.json_path}: {error.message}")


def _omit_generated_values(value: Any) -> Any:
    if isinstance(value, list):
        return [_omit_generated_values(item) for item in value]
    if isinstance(value, dict):
        return {
            field: "<generated>" if field in GENERATED_FIELDS and item is not None else _omit_generated_values(item)
            for field, item in value.items()
        }
    return value


def b5_example_text(name: str, language: str) -> str:
    marker = f"<!-- B5 example: {name} -->"
    match = re.search(rf"{re.escape(marker)}\s*```{language}\n(.*?)\n```", _api_document(), re.DOTALL)
    if match is None:
        raise AssertionError(f"Missing API contract example {name!r}")
    return match[1] + "\n"


def assert_b5_example(test: TestCase, example: str, schema: str, body: Any) -> None:
    published = json.loads(b5_example_text(example, "json"))
    assert_b5_schema(test, schema, published)
    assert_b5_schema(test, schema, body)
    test.assertEqual(_omit_generated_values(body), _omit_generated_values(published), example)
