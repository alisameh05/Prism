"""Lifespan-owned bulk inference through the shared model service."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
import json
import logging
from pathlib import Path

from starlette.concurrency import run_in_threadpool

from backend.bulk_storage import (
    BulkItemOutcomeUnverified,
    BulkStart,
    admit_bulk,
    claim_bulk_item,
    finish_bulk,
    get_bulk_rows,
    lookup_bulk_start,
    record_bulk_inference_failure,
    save_bulk_item,
)
from backend.services.bulk_validation import StagedRow, label_map_identity
from backend.services.development_mock import MOCK_FIXTURE_VERSION
from backend.services.inference import ModelUnavailableError, PredictionFailedError, run_inference
from backend.services.registry import ModelEntry, ModelRegistry
from backend.storage import StorageError
from core.request_parser import parse_http_request


logger = logging.getLogger("prism.bulk")


class BulkModelError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _process_row(path: Path, run_id: str, row: StagedRow, model: ModelEntry) -> None:
    claim_bulk_item(path, run_id, row["record_number"])
    request_text = row["request_text"]
    try:
        prediction = run_inference(model, request_text)
    except PredictionFailedError:
        record_bulk_inference_failure(path, run_id, row["record_number"])
        return
    metadata = json.dumps(asdict(parse_http_request(request_text)), ensure_ascii=False, separators=(",", ":"))
    save_bulk_item(path, run_id, row, prediction, metadata)


class BulkCoordinator:
    """Retain admitted jobs and run one bulk batch at a time in the local worker."""

    def __init__(self, registry: ModelRegistry) -> None:
        self.registry = registry
        self._admissions: set[asyncio.Task[tuple[dict[str, object], bool]]] = set()
        self._jobs: set[asyncio.Task[None]] = set()
        self._execution_slot = asyncio.Semaphore(1)
        self._shutdown = asyncio.Event()

    async def start(self, start: BulkStart) -> tuple[dict[str, object], bool]:
        admission = asyncio.create_task(self._admit_and_schedule(start))
        self._admissions.add(admission)
        admission.add_done_callback(self._admission_done)
        return await asyncio.shield(admission)

    def _admission_done(self, admission: asyncio.Task[tuple[dict[str, object], bool]]) -> None:
        self._admissions.discard(admission)
        if not admission.cancelled():
            admission.exception()

    def _admit(self, start: BulkStart) -> tuple[dict[str, object], bool, ModelEntry | None]:
        stage = lookup_bulk_start(self.registry.db_path, start)
        if isinstance(stage, dict):
            return stage, False, None
        try:
            model = self.registry.get_model(start.model_id)
        except KeyError as exc:
            raise BulkModelError("UNKNOWN_MODEL") from exc
        bundle_id = f"mock-{MOCK_FIXTURE_VERSION}" if model.source == "mock" else self.registry.bundle_id
        if (
            model.status != "ready" or model.label_map is None or model.model_version is None or bundle_id is None
            or model.source is None or (model.source == "trained" and (model.handle is None or model.preprocessor is None))
        ):
            raise BulkModelError("MODEL_UNAVAILABLE")
        if (
            (model.model_version, model.source) != (start.expected_model_version, start.expected_source)
            or not stage.references_verified
            or (stage.label_map_identity is not None and stage.label_map_identity != label_map_identity(model.label_map))
        ):
            raise BulkModelError("MODEL_REVISION_MISMATCH")
        class_ids = tuple(entry.class_id for entry in model.label_map.classes)
        snapshot, admitted = admit_bulk(self.registry.db_path, start, stage, bundle_id, class_ids)
        return snapshot, admitted, model

    async def _admit_and_schedule(self, start: BulkStart) -> tuple[dict[str, object], bool]:
        snapshot, admitted, model = await run_in_threadpool(self._admit, start)
        if admitted and model is not None:
            job = asyncio.create_task(self._run(str(snapshot["run_id"]), model))
            self._jobs.add(job)
            job.add_done_callback(self._jobs.discard)
        return snapshot, admitted

    async def _run(self, run_id: str, model: ModelEntry) -> None:
        async with self._execution_slot:
            if self._shutdown.is_set():
                return
            path = self.registry.db_path
            item_outcome_unverified = False
            try:
                rows = await run_in_threadpool(get_bulk_rows, path, run_id)
                for row in rows:
                    if self._shutdown.is_set():
                        return
                    await run_in_threadpool(_process_row, path, run_id, row, model)
                await run_in_threadpool(finish_bulk, path, run_id)
                return
            except ModelUnavailableError:
                failure_code = "PREDICTION_FAILED"
            except StorageError as exc:
                failure_code = "STORAGE_FAILED"
                item_outcome_unverified = isinstance(exc, BulkItemOutcomeUnverified)
            except Exception:
                failure_code = "INTERNAL_ERROR"
            logger.error("Bulk run could not complete (%s)", failure_code)
            try:
                await run_in_threadpool(
                    finish_bulk, path, run_id, failure_code=failure_code, item_outcome_unverified=item_outcome_unverified,
                )
            except StorageError:
                logger.error("Bulk run failure could not be recorded")

    async def shutdown(self) -> None:
        self._shutdown.set()
        await asyncio.gather(*self._admissions, return_exceptions=True)
        await asyncio.gather(*self._jobs, return_exceptions=True)
