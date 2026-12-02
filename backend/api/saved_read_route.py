"""Route matching for saved reads that may receive private filter values."""

from fastapi.routing import APIRoute
from starlette.routing import Match
from starlette.types import Scope


class SavedReadRoute(APIRoute):
    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        # Validate slash variants directly so redirects cannot include supplied query strings.
        path = scope.get("path", "")
        if path.endswith("/"):
            scope = {**scope, "path": path.rstrip("/")}
        return super().matches(scope)
