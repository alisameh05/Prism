"""Read verified benchmark evidence and download indexed attachments."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from backend.errors import api_error
from backend.services.benchmark_evidence import EVIDENCE_UNAVAILABLE
from backend.services.evidence_files import EVIDENCE_FILE_UNAVAILABLE, EVIDENCE_FILES_URL
from backend.services.registry import ModelRegistry


router = APIRouter(tags=["benchmark"])


@router.get("/api/v1/benchmark")
def get_benchmark(request: Request) -> Response:
    registry: ModelRegistry = request.app.state.registry
    benchmark = registry.benchmark
    if benchmark is None:
        return api_error(503, EVIDENCE_UNAVAILABLE.code, EVIDENCE_UNAVAILABLE.message)
    return JSONResponse({**benchmark.to_dict(), "files": benchmark.file_index.public_entries()})


@router.get(f"{EVIDENCE_FILES_URL}/{{file_id:path}}")
def get_evidence_file(request: Request, file_id: str) -> Response:
    registry: ModelRegistry = request.app.state.registry
    benchmark = registry.benchmark
    attachment = benchmark.file_index.download(file_id) if benchmark is not None else None
    if attachment is None:
        return api_error(404, EVIDENCE_FILE_UNAVAILABLE.code, EVIDENCE_FILE_UNAVAILABLE.message)
    return Response(attachment.content, headers={
        "Content-Type": attachment.media_type,
        "Content-Disposition": f'attachment; filename="{attachment.filename}"',
        "X-Content-Type-Options": "nosniff",
    })
