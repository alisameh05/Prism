"""HTTP boundary for bulk CSV validation."""

from __future__ import annotations

import re

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from backend.errors import api_error
from backend.services.bulk_validation import (
    MAX_CSV_BYTES,
    InvalidUpload,
    ReferenceMapUnavailable,
    UploadTooLarge,
    validate_and_stage,
)
from backend.services.registry import ModelRegistry


router = APIRouter(prefix="/api/v1/bulk")
_DEFAULT_FILE_NAME = "upload.csv"
_MAX_MULTIPART_BODY_BYTES = MAX_CSV_BYTES + 64 * 1024
_BOUNDARY = re.compile(rb"[0-9a-zA-Z'()+_,./:=? -]{0,69}[0-9a-zA-Z'()+_,./:=?-]")
_TOKEN = rb"[\w!#$%&'*+.^`|~-]+"
_HEADER_NAME = re.compile(_TOKEN)
_PARAMETER = re.compile(
    rb";[ \t]*(?:(" + _TOKEN + rb")[ \t]*=[ \t]*"
    rb'(' + _TOKEN + rb'|"(?:[^"\\\r\n]++|\\[^\r\n])*+")[ \t]*)?',
)
_QUOTED_PAIR = re.compile(rb"\\(.)")
_FILENAME_QUOTED_PAIR = re.compile(rb'\\([\\"])')


def _header_parameters(value: bytes, *, allow_empty: bool = False) -> dict[bytes, bytes]:
    offset = len(value.partition(b";")[0])
    parameters: dict[bytes, bytes] = {}
    while offset < len(value):
        match = _PARAMETER.match(value, offset)
        if match is None:
            raise InvalidUpload("Multipart upload has invalid header parameters.")
        name, parameter = match.groups()
        offset = match.end()
        if name is None:
            if not allow_empty:
                raise InvalidUpload("Multipart upload has invalid header parameters.")
            continue
        name = name.lower()
        if name in parameters:
            raise InvalidUpload("Multipart upload has conflicting header parameters.")
        if parameter.startswith(b'"'):
            # Preserve literal backslashes from legacy Windows filenames.
            quoted_pair = _FILENAME_QUOTED_PAIR if name == b"filename" else _QUOTED_PAIR
            parameter = quoted_pair.sub(rb"\1", parameter[1:-1])
        parameters[name] = parameter
    return parameters


def _safe_basename(raw_name: bytes) -> str:
    try:
        name = raw_name.decode("utf-8").replace("\\", "/").rsplit("/", 1)[-1]
    except UnicodeDecodeError:
        return _DEFAULT_FILE_NAME
    if (
        not name or len(name) > 255 or not name.isprintable() or name != name.strip()
        or name.endswith(".") or any(char in name for char in '<>:"|?*')
    ):
        return _DEFAULT_FILE_NAME
    return name


def _append_csv(content: bytearray, data: bytes | memoryview) -> None:
    if len(content) + len(data) > MAX_CSV_BYTES:
        raise UploadTooLarge("CSV exceeds the 5 MiB limit.")
    content.extend(data)


class _MultipartCsv:
    """Read the one-part form supported by this endpoint without spooling to disk."""

    def __init__(self, request: Request) -> None:
        self._stream = request.stream()
        self._buffer = bytearray()
        self._received = 0

    async def _fill(self) -> bool:
        chunk = await anext(self._stream, b"")
        self._received += len(chunk)
        if self._received > _MAX_MULTIPART_BODY_BYTES:
            raise UploadTooLarge("Multipart body exceeds the 5 MiB plus 64 KiB limit.")
        self._buffer.extend(chunk)
        return bool(chunk)

    async def _line(self) -> bytes | None:
        offset = 0
        while (end := self._buffer.find(b"\r\n", offset)) < 0:
            offset = max(0, len(self._buffer) - 1)
            if not await self._fill():
                return None
        line = bytes(self._buffer[:end])
        del self._buffer[:end + 2]
        return line

    async def _file_name(self) -> str:
        disposition: bytearray | None = None
        header_name = b""
        while (line := await self._line()) is not None and line:
            if b"\r" in line or b"\n" in line:
                raise InvalidUpload("Multipart upload has malformed part headers.")
            if line.startswith((b" ", b"\t")) and header_name:
                if header_name == b"content-disposition" and disposition is not None:
                    disposition.extend(b" " + line.strip(b" \t"))
                continue
            name, separator, value = line.partition(b":")
            if not separator or _HEADER_NAME.fullmatch(name) is None:
                raise InvalidUpload("Multipart upload has malformed part headers.")
            header_name = name.lower()
            if header_name == b"content-disposition":
                if disposition is not None:
                    raise InvalidUpload("Multipart part has conflicting headers.")
                disposition = bytearray(value.strip(b" \t"))
        header_value = bytes(disposition or b"")
        if line is None or header_value.partition(b";")[0].strip().lower() != b"form-data":
            raise InvalidUpload("Multipart part has an invalid content disposition.")
        parameters = _header_parameters(header_value)
        if parameters.get(b"name") != b"file":
            raise InvalidUpload("Multipart upload must contain exactly one part named file.")
        return _safe_basename(parameters.get(b"filename", b""))

    async def _file_content(self, delimiter: bytes) -> bytearray:
        content = bytearray()
        while (end := self._buffer.find(delimiter)) < 0:
            # Keep only a partial delimiter that could continue in the next chunk.
            tail = self._buffer.rfind(b"\r", max(0, len(self._buffer) - len(delimiter) + 1))
            count = tail if tail >= 0 and delimiter.startswith(self._buffer[tail:]) else len(self._buffer)
            _append_csv(content, memoryview(self._buffer)[:count])
            del self._buffer[:count]
            if not await self._fill():
                raise InvalidUpload("Multipart upload is missing its closing boundary.")
        _append_csv(content, memoryview(self._buffer)[:end])
        del self._buffer[:end + len(delimiter)]
        return content

    async def read(self, boundary: bytes) -> tuple[bytearray, str]:
        delimiter = b"--" + boundary
        while (line := await self._line()) is not None:
            if line.rstrip(b" \t") == delimiter:
                break
        else:
            raise InvalidUpload("Multipart upload is missing its opening boundary.")

        file_name = await self._file_name()
        content = await self._file_content(b"\r\n" + delimiter)
        closing_line = await self._line()
        if (closing_line if closing_line is not None else self._buffer).rstrip(b" \t") != b"--":
            raise InvalidUpload("Multipart upload must end after exactly one part named file.")

        # Discard any epilogue while still applying the full multipart body cap.
        self._buffer.clear()
        while await self._fill():
            self._buffer.clear()
        return content, file_name


@router.post("/validate")
async def validate_bulk_csv(request: Request) -> JSONResponse:
    content_type = request.headers.get("content-type", "").encode("latin-1")
    media_type = content_type.partition(b";")[0].strip().lower()
    if media_type not in (b"text/csv", b"multipart/form-data"):
        return api_error(415, "UNSUPPORTED_MEDIA_TYPE", "Upload text/csv or multipart/form-data.")

    try:
        if media_type == b"text/csv":
            content = bytearray()
            async for chunk in request.stream():
                _append_csv(content, chunk)
            file_name = _DEFAULT_FILE_NAME
        else:
            boundary = _header_parameters(content_type, allow_empty=True).get(b"boundary", b"")
            if _BOUNDARY.fullmatch(boundary) is None:
                raise InvalidUpload("Multipart upload requires a valid boundary.")
            content, file_name = await _MultipartCsv(request).read(boundary)
        registry: ModelRegistry = request.app.state.registry
        result = await run_in_threadpool(validate_and_stage, registry.db_path, content, file_name, registry.bulk_label_map)
    except UploadTooLarge as exc:
        return api_error(413, "PAYLOAD_TOO_LARGE", str(exc))
    except InvalidUpload as exc:
        return api_error(422, "INVALID_INPUT", str(exc))
    except ReferenceMapUnavailable:
        return api_error(503, "MODEL_UNAVAILABLE", "No class map is available to validate reference labels.")
    except ClientDisconnect:
        return api_error(422, "INVALID_INPUT", "CSV upload could not be read.")
    return JSONResponse(result)
