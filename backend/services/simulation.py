"""Lifespan-owned sequential simulation workers."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import logging
import time
from typing import Callable

from starlette.concurrency import run_in_threadpool

from backend.services.inference import PredictionFailedError, run_inference
from backend.services.registry import ModelEntry, ModelRegistry
from backend.services.sample_pack import ValidatedSamplePack
from backend.storage import (
    OperationConflict,
    StorageError,
    admit_simulation,
    claim_simulation_item,
    complete_simulation_if_running,
    get_simulation_snapshot,
    fail_simulation_item,
    mark_simulation_running,
    resolve_simulation_start,
    save_simulation_prediction,
    settle_simulation_control,
    set_simulation_state,
)
from core.request_parser import parse_http_request


logger = logging.getLogger("prism.simulation")


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class SimulationCoordinator:
    """Own one active simulation task and stop scheduling cleanly at lifespan end."""

    def __init__(self, registry: ModelRegistry, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.registry = registry
        self.clock = clock
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._control_events: dict[str, asyncio.Event] = {}
        self._admission_tasks: set[asyncio.Task[tuple[dict[str, object], bool]]] = set()
        self._shutdown = asyncio.Event()

    async def admit_and_start(
        self,
        *,
        operation_key: str,
        input_identity: str,
        model: ModelEntry,
        pack: ValidatedSamplePack,
        rate: float,
    ) -> tuple[dict[str, object], bool]:
        """Retain admission and worker handoff even if the HTTP task is cancelled."""
        task = asyncio.create_task(self._admit_and_start(
            operation_key=operation_key,
            input_identity=input_identity,
            model=model,
            pack=pack,
            rate=rate,
        ))
        self._admission_tasks.add(task)
        task.add_done_callback(self._admission_done)
        return await asyncio.shield(task)

    def _admission_done(self, task: asyncio.Task[tuple[dict[str, object], bool]]) -> None:
        self._admission_tasks.discard(task)
        if not task.cancelled():
            task.exception()

    async def _admit_and_start(
        self,
        *,
        operation_key: str,
        input_identity: str,
        model: ModelEntry,
        pack: ValidatedSamplePack,
        rate: float,
    ) -> tuple[dict[str, object], bool]:
        arguments = {
            "operation_key": operation_key,
            "input_identity": input_identity,
            "model_id": model.model_id,
            "model_revision": model.model_version,
            "provider": model.source,
        }
        try:
            snapshot, admitted = await run_in_threadpool(
                admit_simulation,
                self.registry.db_path,
                **arguments,
                bundle_id=self.registry.bundle_id,
                sample_pack_id=pack.sample_pack_id,
                dataset_revision=pack.dataset_revision,
                split=pack.split,
                split_id=pack.split_id,
                sample_count=len(pack.samples),
                requests_per_second=rate,
                created_at=_timestamp(),
            )
        except StorageError:
            # If COMMIT acknowledgement was lost, only a read by the original key
            # can prove admission and allow the worker handoff to proceed.
            recovered = await run_in_threadpool(
                resolve_simulation_start,
                self.registry.db_path,
                **arguments,
            )
            if recovered is None:
                raise StorageError("Simulation admission could not be confirmed.")
            snapshot, admitted = recovered, True
        if admitted and snapshot["state"] == "starting":
            self.start(snapshot["run_id"], model, pack, rate)  # type: ignore[arg-type]
        return snapshot, admitted

    def start(self, run_id: str, model: ModelEntry, pack: ValidatedSamplePack, rate: float) -> None:
        """Schedule the committed admission once on the application event loop."""
        if run_id not in self._tasks:
            self._tasks[run_id] = asyncio.create_task(self._run(run_id, model, pack, rate))

    def notify_control(self, run_id: str) -> None:
        """Wake this run after an accepted pause, resume, or stop."""
        self._control_events.setdefault(run_id, asyncio.Event()).set()

    async def shutdown(self) -> None:
        """Stop further claims and let any in-flight sample settle before lifespan exits."""
        if self._admission_tasks:
            await asyncio.gather(*self._admission_tasks, return_exceptions=True)
        self._shutdown.set()
        for event in self._control_events.values():
            event.set()
        if self._tasks:
            await asyncio.gather(*self._tasks.values(), return_exceptions=True)

    async def _wait_until(self, run_id: str, deadline: float) -> bool:
        """Wait for pacing, shutdown, or a control without delaying the response."""
        delay = max(0.0, deadline - self.clock())
        if delay == 0 or self._shutdown.is_set():
            return self._shutdown.is_set()
        control = self._control_events.setdefault(run_id, asyncio.Event())
        shutdown_wait = asyncio.create_task(self._shutdown.wait())
        control_wait = asyncio.create_task(control.wait())
        try:
            await asyncio.wait(
                {shutdown_wait, control_wait}, timeout=delay, return_when=asyncio.FIRST_COMPLETED
            )
            if control.is_set():
                control.clear()
            return self._shutdown.is_set()
        finally:
            for task in (shutdown_wait, control_wait):
                if not task.done():
                    task.cancel()
            await asyncio.gather(shutdown_wait, control_wait, return_exceptions=True)

    async def _run(self, run_id: str, model: ModelEntry, pack: ValidatedSamplePack, rate: float) -> None:
        db_path = self.registry.db_path
        interval = 1.0 / rate
        next_due = self.clock()
        index = 1
        control = self._control_events.setdefault(run_id, asyncio.Event())
        try:
            await run_in_threadpool(mark_simulation_running, db_path, run_id, updated_at=_timestamp())
            while True:
                if self._shutdown.is_set():
                    break
                # Clear before checking durable state. A control committed after
                # this check will set the event; one committed before it is seen
                # in the snapshot, so a resume cannot be lost between the two.
                control.clear()
                snapshot = await run_in_threadpool(get_simulation_snapshot, db_path, run_id)
                if snapshot is None or snapshot["state"] in {"stopped", "completed", "failed", "interrupted"}:
                    break
                if snapshot["state"] == "paused":
                    await control.wait()
                    continue
                if snapshot["state"] != "running":
                    await run_in_threadpool(settle_simulation_control, db_path, run_id, updated_at=_timestamp())
                    continue
                if index > len(pack.samples):
                    snapshot = await run_in_threadpool(
                        complete_simulation_if_running, db_path, run_id, updated_at=_timestamp()
                    )
                    if snapshot is None or snapshot["state"] != "running":
                        continue
                    break
                if index > 1 and await self._wait_until(run_id, next_due):
                    break
                if control.is_set():
                    continue
                sample = pack.samples[index - 1]
                claimed = await run_in_threadpool(
                    claim_simulation_item,
                    db_path,
                    run_id=run_id,
                    record_number=index,
                    sample_id=sample.sample_id,
                    reference_label=sample.class_id,
                    updated_at=_timestamp(),
                )
                if not claimed:
                    continue
                started = self.clock()
                next_due = started + interval
                try:
                    prediction = await run_in_threadpool(run_inference, model, sample.request_text)
                except PredictionFailedError:
                    await run_in_threadpool(
                        fail_simulation_item,
                        db_path,
                        run_id=run_id,
                        sample_id=sample.sample_id,
                        inference_failed=True,
                        updated_at=_timestamp(),
                    )
                    await run_in_threadpool(settle_simulation_control, db_path, run_id, updated_at=_timestamp())
                    index += 1
                    continue
                except Exception:
                    logger.error("Simulation inference failed")
                    await run_in_threadpool(
                        fail_simulation_item,
                        db_path,
                        run_id=run_id,
                        sample_id=sample.sample_id,
                        inference_failed=True,
                        updated_at=_timestamp(),
                    )
                    await run_in_threadpool(settle_simulation_control, db_path, run_id, updated_at=_timestamp())
                    index += 1
                    continue

                parsed = parse_http_request(sample.request_text)
                metadata = json.dumps(
                    {
                        "method": parsed.method,
                        "endpoint": parsed.endpoint,
                        "http_version": parsed.http_version,
                        "headers": list(parsed.headers),
                        "body": parsed.body,
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                try:
                    await run_in_threadpool(
                        save_simulation_prediction,
                        db_path,
                        run_id=run_id,
                        sample_id=sample.sample_id,
                        reference_label=sample.class_id,
                        analyzed_at=_timestamp(),
                        model_id=prediction.model_id,
                        model_revision=prediction.model_version,
                        provider=prediction.source,
                        classification=prediction.classification,
                        class_id=prediction.class_id,
                        class_label=prediction.class_label,
                        confidence=prediction.confidence,
                        inference_time_ms=prediction.inference_time_ms,
                        request_text=sample.request_text,
                        parsed_metadata=metadata,
                    )
                except Exception:
                    logger.error("Simulation prediction could not be saved")
                    await run_in_threadpool(
                        fail_simulation_item,
                        db_path,
                        run_id=run_id,
                        sample_id=sample.sample_id,
                        inference_failed=False,
                        updated_at=_timestamp(),
                    )
                await run_in_threadpool(settle_simulation_control, db_path, run_id, updated_at=_timestamp())
                index += 1
            if self._shutdown.is_set():
                await run_in_threadpool(set_simulation_state, db_path, run_id, "interrupted", updated_at=_timestamp())
        except Exception:
            logger.error("Simulation worker stopped after an internal failure")
            try:
                await run_in_threadpool(
                    set_simulation_state,
                    db_path,
                    run_id,
                    "failed",
                    updated_at=_timestamp(),
                    failure_reason={"code": "SIMULATION_FAILED", "message": "Simulation could not be completed."},
                    progress_incomplete=True,
                )
            except StorageError:
                logger.error("Simulation failure state could not be confirmed")
