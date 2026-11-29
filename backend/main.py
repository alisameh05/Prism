"""FastAPI app factory and one-worker Uvicorn entry point."""

from __future__ import annotations

import uvicorn
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from backend.config import Settings, load_settings
from backend.errors import http_error_handler, validation_error_handler
from backend.middleware import ApiBoundaryMiddleware, SafeExceptionMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the API without requiring model or sample artifacts."""

    configured = settings or load_settings()
    app = FastAPI(
        title="Prism Local API",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(400, http_error_handler)
    app.add_exception_handler(404, http_error_handler)
    app.add_exception_handler(405, http_error_handler)
    app.add_middleware(ApiBoundaryMiddleware, settings=configured)
    app.add_middleware(SafeExceptionMiddleware)
    return app


def main() -> None:
    settings = load_settings()
    uvicorn.run(
        "backend.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        workers=1,
        reload=False,
    )


if __name__ == "__main__":
    main()
