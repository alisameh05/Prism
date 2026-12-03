"""FastAPI app factory and one-worker Uvicorn entry point."""

from __future__ import annotations

from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.api.routes_alerts import router as alerts_router
from backend.api.routes_benchmark import router as benchmark_router
from backend.api.routes_bulk import router as bulk_router
from backend.api.routes_bulk_runs import router as bulk_runs_router
from backend.api.routes_models import router as models_router
from backend.api.routes_overview import router as overview_router
from backend.api.routes_requests import router as requests_router
from backend.api.routes_simulation import router as simulation_router
from backend.api.routes_traffic import router as traffic_router
from backend.config import Settings, load_settings
from backend.errors import http_error_handler, storage_error_handler, validation_error_handler
from backend.middleware import ApiBoundaryMiddleware, SafeExceptionMiddleware
from backend.services.bulk import BulkCoordinator
from backend.services.registry import build_registry
from backend.services.simulation import SimulationCoordinator
from backend.storage import StorageError, initialize_database


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the API without requiring model or sample artifacts."""

    configured = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        initialize_database(configured.db_path)
        app_instance.state.registry = build_registry(configured)
        app_instance.state.simulation_coordinator = SimulationCoordinator(app_instance.state.registry)
        app_instance.state.bulk_coordinator = BulkCoordinator(app_instance.state.registry)
        try:
            yield
        finally:
            try:
                await app_instance.state.bulk_coordinator.shutdown()
            finally:
                await app_instance.state.simulation_coordinator.shutdown()

    app = FastAPI(
        title="Prism Local API",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.include_router(models_router)
    app.include_router(benchmark_router)
    app.include_router(overview_router)
    app.include_router(simulation_router)
    app.include_router(bulk_router)
    app.include_router(bulk_runs_router)
    app.include_router(alerts_router)
    app.include_router(requests_router)
    app.include_router(traffic_router)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
    app.add_exception_handler(StorageError, storage_error_handler)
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
        # Uvicorn access logs include raw query values, even when validation rejects them.
        access_log=False,
    )


if __name__ == "__main__":
    main()
