"""Load and validate the wire schemas published in the API reference."""

from functools import cache
import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker


DOCS = Path(__file__).resolve().parents[2] / "docs"


@cache
def api_document() -> str:
    return (DOCS / "API.md").read_text(encoding="utf-8")


@cache
def published_api_validator(
    name: str, *, format_checker: FormatChecker | None = None,
) -> Draft202012Validator:
    schema = json.loads((DOCS / "schemas" / "api-v1.schema.json").read_bytes())
    if name not in schema["$defs"]:
        raise AssertionError(f"Missing published API schema {name!r}")
    schema["$ref"] = f"#/$defs/{name}"
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=format_checker)
