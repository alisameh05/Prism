"""Check the published B5 contract against the public FastAPI test seam."""

from datetime import datetime
from functools import cache
import json
from pathlib import Path
import re
from typing import Any
from unittest import TestCase

from jsonschema import Draft202012Validator, FormatChecker


GENERATED_FIELDS = {
    "staging_id", "run_id", "run_item_id", "request_id", "alert_id",
    "created_at", "updated_at", "finished_at", "analyzed_at", "inference_time_ms",
}
FORMATS = FormatChecker()


@FORMATS.checks("date-time", raises=ValueError)
def _check_date_time(value: Any) -> bool:
    if isinstance(value, str):
        datetime.fromisoformat(value)
    return True


@cache
def _api_document() -> str:
    return (Path(__file__).resolve().parents[2] / "docs" / "API.md").read_text(encoding="utf-8")


@cache
def _validator(name: str) -> Draft202012Validator:
    section = _api_document().split("### JSON schemas\n", 1)[1]
    schema = json.loads(section.split("```json\n", 1)[1].split("\n```", 1)[0])
    schema["$ref"] = f"#/$defs/{name}"
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FORMATS)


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


def _assert_snapshot_timestamps(test: TestCase, snapshot: dict[str, Any]) -> None:
    created_at = datetime.fromisoformat(snapshot["created_at"])
    updated_at = datetime.fromisoformat(snapshot["updated_at"])
    test.assertLessEqual(created_at, updated_at)
    if snapshot["finished_at"] is not None:
        test.assertEqual(datetime.fromisoformat(snapshot["finished_at"]), updated_at)
    for row in snapshot["items"]["rows"]:
        if row["prediction"] is not None:
            analyzed_at = datetime.fromisoformat(row["prediction"]["analyzed_at"])
            test.assertLessEqual(created_at, analyzed_at)
            test.assertLessEqual(analyzed_at, updated_at)


def assert_b5_example(test: TestCase, example: str, schema: str, body: Any) -> None:
    published = json.loads(b5_example_text(example, "json"))
    assert_b5_schema(test, schema, published)
    assert_b5_schema(test, schema, body)
    snapshot = published.get("result", published)
    if snapshot and snapshot.get("mode") == "bulk":
        _assert_snapshot_timestamps(test, snapshot)
    test.assertEqual(_omit_generated_values(body), _omit_generated_values(published), example)
