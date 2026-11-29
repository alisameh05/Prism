"""Safe HTTP request line, header, and body parser."""

from __future__ import annotations

from dataclasses import dataclass
import re


_HTTP_METHODS = {
    "GET",
    "POST",
    "PUT",
    "DELETE",
    "PATCH",
    "HEAD",
    "OPTIONS",
    "TRACE",
    "CONNECT",
}
_REQUEST_LINE_RE = re.compile(r"^([A-Z]{3,10})\s+(.+?)\s+(HTTP/\d+(?:\.\d+)?)$")


@dataclass(frozen=True)
class ParsedHttpRequest:
    """Structured fields extracted safely from raw HTTP request text."""

    method: str
    endpoint: str | None
    http_version: str | None
    headers: tuple[tuple[str, str], ...]
    body: str


def parse_http_request(request_text: str) -> ParsedHttpRequest:
    """Parse raw request text without raising on malformed or partial inputs."""

    if "\r\n\r\n" in request_text:
        head, body = request_text.split("\r\n\r\n", 1)
    elif "\n\n" in request_text:
        head, body = request_text.split("\n\n", 1)
    else:
        head, body = request_text, ""

    lines = [line.rstrip("\r") for line in head.split("\n")]
    first_non_empty_idx = next((idx for idx, line in enumerate(lines) if line.strip()), None)
    if first_non_empty_idx is None:
        return ParsedHttpRequest(method="UNKNOWN", endpoint=None, http_version=None, headers=(), body=body)

    first_line = lines[first_non_empty_idx].strip()
    match = _REQUEST_LINE_RE.fullmatch(first_line)
    if match is None or match.group(1) not in _HTTP_METHODS:
        method = "UNKNOWN"
        endpoint: str | None = None
        http_version: str | None = None
        header_lines = lines[first_non_empty_idx:]
    else:
        method = match.group(1)
        endpoint = match.group(2)
        http_version = match.group(3)
        header_lines = lines[first_non_empty_idx + 1 :]

    parsed_headers: list[tuple[str, str]] = []
    for line in header_lines:
        if ":" not in line:
            continue
        name, value = line.split(":", 1)
        cleaned_name = name.strip()
        if cleaned_name:
            parsed_headers.append((cleaned_name, value.strip()))

    return ParsedHttpRequest(
        method=method,
        endpoint=endpoint,
        http_version=http_version,
        headers=tuple(parsed_headers),
        body=body,
    )
