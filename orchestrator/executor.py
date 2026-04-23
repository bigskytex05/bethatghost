from __future__ import annotations

import logging
from typing import Any

import httpx

from .config import Settings
from shared.result import ExecutionResult  # noqa: F401 — re-exported for callers

LOG = logging.getLogger("orchestrator.executor")

# KernelClient is provided by kernel.client; this re-export keeps imports stable.
from kernel.client import KernelClient  # noqa: E402, F401


class VaultClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def execute(self, payload: dict[str, Any]) -> ExecutionResult:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(self.settings.vault_execute_url, json=payload)
            response.raise_for_status()
            data = response.json() if response.content else {}
            return ExecutionResult(ok=True, summary=str(data.get("summary", "ok")))

    async def notify_failure(self, task_id: str, message: str) -> None:
        if not self.settings.failure_webhook_url:
            return
        body = {"task_id": task_id, "error": message}
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(self.settings.failure_webhook_url, json=body)
        except Exception:
            LOG.exception("failure webhook notification failed", extra={"task_id": task_id})
