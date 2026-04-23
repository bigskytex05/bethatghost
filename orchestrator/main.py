from __future__ import annotations

import asyncio
import logging
import signal
from datetime import datetime, timezone

from .config import SETTINGS
from .executor import KernelClient, VaultClient
from .logging_utils import configure_logging
from .registry import load_registry
from .repository import TaskRepository
from services.engine import DispatchEngine
from services.drivers.text_driver import TextDriver
from services.drivers.voice_driver import VoiceDriver
from services.drivers.a2a_driver import A2ADriver

LOG = logging.getLogger("orchestrator")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Orchestrator:
    def __init__(self) -> None:
        self.settings = SETTINGS
        self.repo = TaskRepository(self.settings.database_url, lease_seconds=self.settings.lease_seconds)
        self.kernel = KernelClient()
        self.vault = VaultClient(self.settings)
        self.dispatcher: DispatchEngine | None = None
        kernel_pubkey = self.kernel.public_key_b64 or self.settings.kernel_public_key_b64
        if kernel_pubkey:
            self.dispatcher = DispatchEngine(
                kernel_public_key_b64=kernel_pubkey,
                max_driver_attempts=self.settings.dispatcher_max_driver_attempts,
                base_backoff_seconds=self.settings.dispatcher_base_backoff,
            )
            self.dispatcher.register(TextDriver())
            self.dispatcher.register(VoiceDriver())
            self.dispatcher.register(A2ADriver())
            LOG.info("dispatcher initialized with text/voice/a2a drivers", extra={"event_type": "dispatcher_init"})
        self.stop_event = asyncio.Event()
        self.wakeup_event = asyncio.Event()
        self.semaphore = asyncio.Semaphore(self.settings.max_parallel_tasks)

    async def run(self) -> None:
        self.repo.init_db()
        recovered = self.repo.recover_stale_running_tasks()
        LOG.info("startup complete", extra={"event_type": "startup"})
        if recovered:
            LOG.warning(
                "recovered stale tasks",
                extra={"event_type": "stale_recovery"},
            )

        heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        sync_task = asyncio.create_task(self._registry_sync_loop())
        try:
            await self._dispatch_loop()
        finally:
            self.stop_event.set()
            heartbeat_task.cancel()
            sync_task.cancel()
            await asyncio.gather(heartbeat_task, sync_task, return_exceptions=True)

    async def _registry_sync_loop(self) -> None:
        while not self.stop_event.is_set():
            entries = load_registry(self.settings.scheduler_registry_path)
            changed = self.repo.upsert_registry_tasks(entries)
            if changed:
                LOG.info(
                    "scheduler registry synced",
                    extra={"event_type": "registry_sync"},
                )
                self.wakeup_event.set()
            await asyncio.sleep(2)

    async def _heartbeat_loop(self) -> None:
        while not self.stop_event.is_set():
            snapshot = self.repo.health_snapshot()
            LOG.info(
                (
                    "heartbeat "
                    f"total={snapshot['total']} queued={snapshot['queued']} "
                    f"running={snapshot['running']} succeeded={snapshot['succeeded']} "
                    f"dead_letter={snapshot['dead_letter']}"
                ),
                extra={"event_type": "heartbeat"},
            )
            await asyncio.sleep(self.settings.heartbeat_seconds)

    async def _dispatch_loop(self) -> None:
        while not self.stop_event.is_set():
            claimed = self.repo.claim_due_tasks(self.settings.claim_batch_size)
            if claimed:
                for task in claimed:
                    asyncio.create_task(self._handle_task(task.id, task.lock_token, task.payload))
                continue

            next_due = self.repo.next_due_time()
            timeout = self.settings.poll_fallback_seconds
            if next_due is not None:
                timeout = max(0.0, min(timeout, (next_due - utcnow()).total_seconds()))
            try:
                await asyncio.wait_for(self.wakeup_event.wait(), timeout=timeout)
                self.wakeup_event.clear()
            except asyncio.TimeoutError:
                pass

    async def _handle_task(self, task_id: str, lock_token: str | None, payload: dict) -> None:
        if not lock_token:
            return
        async with self.semaphore:
            try:
                allowed, reason, signed_payload = await self.kernel.validate(payload)
                if not allowed:
                    raise RuntimeError(f"Kernel rejected task: {reason}")
                if self.dispatcher is not None:
                    result = await self.dispatcher.execute(signed_payload)
                else:
                    result = await self.vault.execute(signed_payload)
                if not result.ok:
                    raise RuntimeError(result.summary)
                ok = self.repo.mark_success(task_id, lock_token, result.summary)
                if ok:
                    LOG.info(
                        "task succeeded",
                        extra={"task_id": task_id, "event_type": "task_succeeded"},
                    )
                return
            except Exception as exc:
                updated, status, actual_attempt_count = self.repo.mark_retry_or_dead_letter(
                    task_id=task_id,
                    lock_token=lock_token,
                    error_message=str(exc),
                    min_retry_seconds=self.settings.min_retry_seconds,
                    max_retry_seconds=self.settings.max_retry_seconds,
                    backoff_factor=self.settings.backoff_factor,
                )
                if updated and status.value == "dead_letter":
                    await self.vault.notify_failure(task_id, str(exc))
                    LOG.error(
                        "task moved to dead letter",
                        extra={"task_id": task_id, "event_type": "task_dead_letter"},
                    )
                else:
                    LOG.warning(
                        "task failed; retry scheduled",
                        extra={"task_id": task_id, "event_type": "task_retry"},
                    )
                self.wakeup_event.set()


async def _serve() -> None:
    configure_logging()
    orchestrator = Orchestrator()
    loop = asyncio.get_running_loop()
    for signame in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signame, orchestrator.stop_event.set)
    await orchestrator.run()


def main() -> None:
    asyncio.run(_serve())


if __name__ == "__main__":
    main()
