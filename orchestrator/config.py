from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv(
        "BETHATGHOST_DB_URL", "sqlite+pysqlite:///./orchestrator.db"
    )
    scheduler_registry_path: str = os.getenv(
        "BETHATGHOST_SCHEDULER_JSON", "./scheduler.json"
    )
    poll_fallback_seconds: float = float(os.getenv("BETHATGHOST_POLL_FALLBACK", "1.0"))
    heartbeat_seconds: int = int(os.getenv("BETHATGHOST_HEARTBEAT_SECONDS", "30"))
    claim_batch_size: int = int(os.getenv("BETHATGHOST_CLAIM_BATCH_SIZE", "50"))
    lease_seconds: int = int(os.getenv("BETHATGHOST_LEASE_SECONDS", "60"))
    max_parallel_tasks: int = int(os.getenv("BETHATGHOST_MAX_PARALLEL_TASKS", "10"))
    min_retry_seconds: int = int(os.getenv("BETHATGHOST_MIN_RETRY_SECONDS", "2"))
    max_retry_seconds: int = int(os.getenv("BETHATGHOST_MAX_RETRY_SECONDS", "300"))
    backoff_factor: float = float(os.getenv("BETHATGHOST_BACKOFF_FACTOR", "2.0"))
    vault_execute_url: str = os.getenv(
        "BETHATGHOST_VAULT_EXECUTE_URL", "http://127.0.0.1:8080/execute"
    )
    failure_webhook_url: str | None = os.getenv("BETHATGHOST_FAILURE_WEBHOOK_URL")
    kernel_public_key_b64: str | None = os.getenv("BETHATGHOST_KERNEL_PUBLIC_KEY")
    dispatcher_max_driver_attempts: int = int(os.getenv("BETHATGHOST_DISPATCHER_MAX_ATTEMPTS", "3"))
    dispatcher_base_backoff: float = float(os.getenv("BETHATGHOST_DISPATCHER_BASE_BACKOFF", "1.0"))


SETTINGS = Settings()
