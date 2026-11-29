"""Request guards and safe exception boundary for the local API."""

from __future__ import annotations

import ipaddress
import logging
from urllib.parse import urlsplit

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.config import Settings
from backend.errors import api_error


logger = logging.getLogger("prism.api")
MUTATION_METHODS = {"POST", "PATCH", "PUT", "DELETE"}
VERSIONED_PREFIX = "/api/v1"


def _is_versioned_api(scope: Scope) -> bool:
    path = scope.get("path", "")
    return path == VERSIONED_PREFIX or path.startswith(VERSIONED_PREFIX + "/")


def _no_store_sender(send: Send, versioned_api: bool) -> Send:
    async def send_response(message: Message) -> None:
        if versioned_api and message["type"] == "http.response.start":
            headers = list(message.get("headers", []))
            headers = [(name, value) for name, value in headers if name.lower() != b"cache-control"]
            headers.append((b"cache-control", b"no-store"))
            message["headers"] = headers
        await send(message)

    return send_response


def _valid_host_header(raw_host: str, settings: Settings) -> bool:
    """Accept localhost and loopback IP literals while rejecting host tricks."""

    if not raw_host or any(char in raw_host for char in "@/?#\\"):
        return False
    try:
        parsed = urlsplit("//" + raw_host)
        if parsed.username is not None or parsed.password is not None or parsed.path:
            return False
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            return False
        hostname = parsed.hostname
        if hostname is None:
            return False
        normalized = hostname.lower().rstrip(".")
        if normalized == "localhost":
            return True
        address = ipaddress.ip_address(normalized)
        configured = ipaddress.ip_address(settings.host) if settings.host.lower() != "localhost" else None
        return address.is_loopback or (configured is not None and address == configured)
    except ValueError:
        return False


class ApiBoundaryMiddleware:
    """Apply Host and mutation Origin checks before FastAPI parses a request."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        versioned_api = _is_versioned_api(scope)
        guarded_send = _no_store_sender(send, versioned_api)

        header_values: dict[bytes, list[bytes]] = {}
        for name, value in scope.get("headers", []):
            header_values.setdefault(name.lower(), []).append(value)
        if len(header_values.get(b"host", [])) != 1:
            response = api_error(400, "INVALID_HOST", "Host header is not allowed.")
            await response(scope, receive, guarded_send)
            return
        headers = {name: values[0] for name, values in header_values.items()}
        raw_host = headers.get(b"host", b"").decode("latin-1")
        if not _valid_host_header(raw_host, self.settings):
            response = api_error(400, "INVALID_HOST", "Host header is not allowed.")
            await response(scope, receive, guarded_send)
            return

        method = scope.get("method", "").upper()
        origin = headers.get(b"origin")
        if versioned_api and method in MUTATION_METHODS and origin is not None:
            if len(header_values.get(b"origin", [])) != 1 or origin.decode("latin-1") != self.settings.allowed_origin:
                response = api_error(403, "ORIGIN_FORBIDDEN", "Request origin is not allowed.")
                await response(scope, receive, guarded_send)
                return

        await self.app(scope, receive, guarded_send)


class SafeExceptionMiddleware:
    """Keep unhandled exception text and request data out of responses and logs."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        versioned_api = _is_versioned_api(scope)
        safe_send = _no_store_sender(send, versioned_api)

        try:
            await self.app(scope, receive, safe_send)
        except Exception:
            logger.error("Unhandled API request failure")
            response = api_error(500, "INTERNAL_ERROR", "The request could not be completed.")
            await response(scope, receive, safe_send)
