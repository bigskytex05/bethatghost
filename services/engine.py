from __future__ import annotations

import asyncio
import base64
import json
import logging
from typing import Any

import nacl.exceptions
import nacl.signing

from shared.result import ExecutionResult
from .base_driver import BaseDriver, DriverResult

LOG = logging.getLogger("services.engine")

_TRANSIENT_ERROR_TYPES = {"network", "timeout", "rate_limit", "server_error"}


class SignatureError(Exception):
    pass


class DispatchEngine:
    """Routes kernel-signed payloads to registered communication drivers.

    Each payload must include:
      - kernel_signature: base64 Ed25519 signature over the canonical JSON of
                          all other fields (keys sorted, no whitespace).
      - modality:         Which driver to invoke ('text', 'voice', 'a2a').
      - data:             Driver-specific parameters dict.

    Driver-level retries (up to max_driver_attempts) apply only to transient
    error types. Permanent failures (auth, config, client_error) are not retried.
    Orchestrator-level retries are handled upstream by the Orchestrator.
    """

    def __init__(
        self,
        kernel_public_key_b64: str,
        max_driver_attempts: int = 3,
        base_backoff_seconds: float = 1.0,
    ) -> None:
        raw_key = base64.b64decode(kernel_public_key_b64)
        self._verify_key = nacl.signing.VerifyKey(raw_key)
        self._drivers: dict[str, BaseDriver] = {}
        self._max_attempts = max_driver_attempts
        self._base_backoff = base_backoff_seconds

    def register(self, driver: BaseDriver) -> None:
        self._drivers[driver.modality] = driver
        LOG.debug("driver registered", extra={"modality": driver.modality})

    def _verify_and_extract(self, payload: dict[str, Any]) -> dict[str, Any]:
        sig_b64 = payload.get("kernel_signature")
        if not sig_b64:
            raise SignatureError("Missing 'kernel_signature' in payload.")
        unsigned = {k: v for k, v in payload.items() if k != "kernel_signature"}
        canonical = json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode()
        try:
            sig_bytes = base64.b64decode(sig_b64)
            self._verify_key.verify(canonical, sig_bytes)
        except (nacl.exceptions.BadSignatureError, nacl.exceptions.ValueError) as exc:
            raise SignatureError("Kernel signature verification failed.") from exc
        return unsigned

    async def execute(self, payload: dict[str, Any]) -> ExecutionResult:
        try:
            verified = self._verify_and_extract(payload)
        except SignatureError as exc:
            LOG.error("signature verification failed", extra={"error": str(exc)})
            return ExecutionResult(ok=False, summary=str(exc))

        modality = verified.get("modality")
        if not modality:
            return ExecutionResult(ok=False, summary="Payload missing 'modality' field.")

        driver = self._drivers.get(modality)
        if not driver:
            return ExecutionResult(ok=False, summary=f"No driver registered for modality '{modality}'.")

        data = verified.get("data", {})
        last: DriverResult | None = None

        for attempt in range(1, self._max_attempts + 1):
            result = await driver.send(data)
            last = result

            if result.ok:
                LOG.info(
                    "dispatch succeeded",
                    extra={"modality": modality, "attempt": attempt},
                )
                return ExecutionResult(ok=True, summary=result.diagnostic)

            if result.error_type not in _TRANSIENT_ERROR_TYPES:
                LOG.error(
                    "dispatch permanent failure",
                    extra={"modality": modality, "error_type": result.error_type, "status_code": result.status_code},
                )
                break

            if attempt < self._max_attempts:
                delay = self._base_backoff * (2 ** (attempt - 1))
                LOG.warning(
                    "dispatch transient failure; retrying",
                    extra={"modality": modality, "attempt": attempt, "retry_in_seconds": delay, "error_type": result.error_type},
                )
                await asyncio.sleep(delay)

        summary = f"[{last.error_type}:{last.status_code}] {last.diagnostic}" if last else "unknown dispatch failure"
        return ExecutionResult(ok=False, summary=summary)
