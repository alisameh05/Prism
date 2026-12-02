"""Route matching for saved reads that may receive private filter values."""

from typing import Annotated

from fastapi.routing import APIRoute
from pydantic import BeforeValidator, Field
from starlette.routing import Match
from starlette.types import Scope


def _require_ascii_digits(value: object) -> object:
    if isinstance(value, str) and (not value.isascii() or not value.isdecimal()):
        raise ValueError("Expected an unsigned decimal integer.")
    return value


QueryInteger = Annotated[int, BeforeValidator(_require_ascii_digits)]
OpaqueId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")]


class SavedReadRoute(APIRoute):
    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        # Validate slash variants directly so redirects cannot include supplied query strings.
        path = scope.get("path", "")
        if path.endswith("/"):
            scope = {**scope, "path": path.rstrip("/")}
        return super().matches(scope)
