"""Lifespan-owned sequential simulation workers."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
import time
from typing import Any, Awaitable, Callable, Literal, TypeVar

from starlette.concurrency import run_in_threadpool

from backend.services.inference import run_inference
from backend.services.registry import ModelEntry, ModelRegistry
from backend.services.sample_pack import ValidatedSamplePack
from backend.storage import (
    OperationConflict,
    PredictionSaveError,
    StorageError,
    TERMINAL_RUN_STATES,
    admit_simulation,
    claim_simulation_item,
    complete_simulation_if_running,
    control_simulation,
    fail_simulation_item,
    finish_simulation,
    get_current_simulation_snapshot,
    get_simulation_snapshot,
    mark_simulation_running,
    resolve_simulation_start,
    save_simulation_prediction,
    settle_simulation_control,
)
from core.request_parser import parse_http_request


logger = logging.getLogger("prism.simulation")
_MutationResult = TypeVar("_MutationResult")


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass
class _RunSchedule:
    rate: float
    next_due: float
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    rebase_on_resume: bool = False


class SimulationCoordinator:
    """Own one active simulation task and stop scheduling cleanly at lifespan end."""

    def __init__(self, registry: ModelRegistry, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.registry = registry
        self.clock = clock
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._schedules: dict[str, _RunSchedule] = {}
        self._control_lock = asyncio.Lock()
        self._pending_mutations: set[asyncio.Future[Any]] = set()
        self._shutdown = asyncio.Event()
        self._suspended_run_id: str | None = None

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
        return await self._retain_mutation(self._admit_and_start(
            operation_key=operation_key,
            input_identity=input_identity,
            model=model,
            pack=pack,
            rate=rate,
        ))

    async def _retain_mutation(self, operation: Awaitable[_MutationResult]) -> _MutationResult:
        task = asyncio.ensure_future(operation)
        self._pending_mutations.add(task)
        task.add_done_callback(self._mutation_done)
        return await asyncio.shield(task)

    def _mutation_done(self, task: asyncio.Future[Any]) -> None:
        self._pending_mutations.discard(task)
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
        model_revision = model.model_version
        provider = model.source
        bundle_id = self.registry.bundle_id
        assert model_revision is not None and provider is not None and bundle_id is not None
        arguments = {
            "operation_key": operation_key,
            "input_identity": input_identity,
            "model_id": model.model_id,
            "model_revision": model_revision,
            "provider": provider,
        }
        try:
            snapshot, admitted = await run_in_threadpool(
                admit_simulation,
                self.registry.db_path,
                **arguments,
                bundle_id=bundle_id,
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
            run_id = str(snapshot["run_id"])
            try:
                self.start(run_id, model, pack, rate)
            except Exception:
                logger.error("Simulation worker could not start")
                failed = await self._finish_run(run_id, "failed")
                if failed is not None:
                    snapshot = failed
        return snapshot, admitted

    def start(self, run_id: str, model: ModelEntry, pack: ValidatedSamplePack, rate: float) -> None:
        """Schedule the committed admission once on the application event loop."""
        if run_id not in self._tasks:
            schedule = _RunSchedule(rate=rate, next_due=self.clock())
            self._schedules[run_id] = schedule
            self._tasks[run_id] = asyncio.create_task(self._run(run_id, model, pack, schedule))

    async def control(self, run_id: str, action: str, *, rate: float | None) -> dict[str, object] | None:
        """Apply the committed control to the scheduler even if the response is cancelled."""
        return await self._retain_mutation(self._apply_control(run_id, action, rate))

    async def _apply_control(self, run_id: str, action: str, rate: float | None) -> dict[str, object] | None:
        async with self._control_lock:
            if run_id == self._suspended_run_id:
                snapshot = await self.read_snapshot(run_id)
                if snapshot is None:
                    return None
                if snapshot["state"] in TERMINAL_RUN_STATES:
                    raise OperationConflict("INVALID_RUN_TRANSITION")
                raise StorageError("Simulation settlement could not be confirmed.")
            snapshot = await run_in_threadpool(
                control_simulation, self.registry.db_path, run_id, action, rate=rate, updated_at=_timestamp()
            )
            schedule = self._schedules.get(run_id)
            if snapshot is not None and schedule is not None:
                if rate is not None:
                    schedule.rate = rate
                    schedule.rebase_on_resume = snapshot["state"] == "paused"
                    if not schedule.rebase_on_resume:
                        schedule.next_due = self.clock() + 1.0 / rate
                elif action == "resume" and schedule.rebase_on_resume:
                    schedule.next_due = self.clock() + 1.0 / schedule.rate
                    schedule.rebase_on_resume = False
                schedule.changed.set()
            return snapshot

    def notify_control(self, run_id: str) -> None:
        """Wake a run so it can reevaluate its schedule."""
        schedule = self._schedules.get(run_id)
        if schedule is not None:
            schedule.changed.set()

    async def read_snapshot(
        self, run_id: str, *, replay: dict[str, object] | None = None
    ) -> dict[str, object] | None:
        """Expose pending work if a suspended worker could not persist a terminal state."""
        suspended = run_id == self._suspended_run_id
        if replay is not None and not suspended:
            return replay
        return await run_in_threadpool(
            get_simulation_snapshot, self.registry.db_path, run_id, show_pending=suspended
        )

    async def read_current(self, *, active_only: bool = False) -> dict[str, object] | None:
        return await run_in_threadpool(
            get_current_simulation_snapshot, self.registry.db_path,
            active_only=active_only, suspended_run_id=self._suspended_run_id,
        )

    async def shutdown(self) -> None:
        """Stop further claims and let any in-flight sample settle before lifespan exits."""
        self._shutdown.set()
        for schedule in self._schedules.values():
            schedule.changed.set()
        if self._pending_mutations:
            await asyncio.gather(*self._pending_mutations, return_exceptions=True)
        if self._tasks:
            await asyncio.gather(*self._tasks.values(), return_exceptions=True)

    async def _wait_until(self, changed: asyncio.Event, deadline: float) -> None:
        """Wait for pacing, shutdown, or a control without delaying the response."""
        delay = deadline - self.clock()
        if delay <= 0 or self._shutdown.is_set():
            return
        try:
            await asyncio.wait_for(changed.wait(), timeout=delay)
        except TimeoutError:
            pass

    async def _run(self, run_id: str, model: ModelEntry, pack: ValidatedSamplePack, schedule: _RunSchedule) -> None:
        db_path = self.registry.db_path
        index = 1
        try:
            if not self._shutdown.is_set():
                await run_in_threadpool(mark_simulation_running, db_path, run_id, updated_at=_timestamp())
            while not self._shutdown.is_set():
                # Clear before checking durable state. A control committed after
                # this check will set the event; one committed before it is seen
                # in the snapshot, so a resume cannot be lost between the two.
                schedule.changed.clear()
                snapshot = await run_in_threadpool(get_simulation_snapshot, db_path, run_id)
                if snapshot is None or snapshot["state"] in TERMINAL_RUN_STATES:
                    break
                if self._shutdown.is_set():
                    break
                if snapshot["state"] == "paused":
                    await schedule.changed.wait()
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
                await self._wait_until(schedule.changed, schedule.next_due)
                sample = pack.samples[index - 1]
                async with self._control_lock:
                    if self._shutdown.is_set():
                        break
                    # Recheck the deadline under the same lock as a control. A
                    # wake alone does not make a sample eligible for dispatch.
                    if schedule.changed.is_set() or self.clock() < schedule.next_due:
                        continue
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
                    schedule.next_due = self.clock() + 1.0 / schedule.rate
                try:
                    prediction = await run_in_threadpool(run_inference, model, sample.request_text)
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
                except PredictionSaveError as exc:
                    if exc.save_status != "failed":
                        raise
                    logger.error("Simulation prediction save rolled back")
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
        except Exception:
            logger.error("Simulation worker stopped after an internal failure")
            await self._finish_run(run_id, "failed")
        else:
            if self._shutdown.is_set():
                await self._finish_run(run_id, "interrupted")
        finally:
            self._schedules.pop(run_id, None)

    async def _finish_run(
        self, run_id: str, state: Literal["failed", "interrupted"]
    ) -> dict[str, object] | None:
        failure_reason = (
            {"code": "SIMULATION_FAILED", "message": "Simulation could not be completed."}
            if state == "failed" else None
        )
        async with self._control_lock:
            self._suspended_run_id = run_id
            try:
                snapshot = await run_in_threadpool(
                    finish_simulation, self.registry.db_path, run_id, state,
                    updated_at=_timestamp(), failure_reason=failure_reason,
                )
            except StorageError:
                logger.error("Simulation terminal state could not be confirmed")
                return None
            else:
                self._suspended_run_id = None
                return snapshot
