from __future__ import annotations

from typing import Any

import httpx

from ..base_driver import BaseDriver, DriverResult

_TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}


class A2ADriver(BaseDriver):
    """Agent-to-Agent structured JSON communication over HTTP.

    Expected payload data fields:
      - target_url:   Full URL of the receiving agent's endpoint
      - message_type: Arbitrary string identifying the message kind
      - body:         JSON-serializable dict with the message payload
      - timeout:      Request timeout in seconds (default: 30)
      - headers:      Optional dict of extra HTTP headers
    """

    @property
    def modality(self) -> str:
        return "a2a"

    async def send(self, data: dict[str, Any]) -> DriverResult:
        target_url = data.get("target_url", "")
        if not target_url:
            return DriverResult(ok=False, status_code=0, error_type="client_error", diagnostic="'target_url' is required.")

        envelope = {
            "message_type": data.get("message_type", "generic"),
            "body": data.get("body", {}),
        }

        timeout = float(data.get("timeout", 30))
        extra_headers = data.get("headers", {})
        headers = {"Content-Type": "application/json", "User-Agent": "bethatghost-a2a/1.0", **extra_headers}

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(target_url, json=envelope, headers=headers)
        except httpx.TimeoutException:
            return DriverResult(ok=False, status_code=0, error_type="timeout", diagnostic=f"A2A request to {target_url} timed out.")
        except httpx.RequestError as exc:
            return DriverResult(ok=False, status_code=0, error_type="network", diagnostic=str(exc))

        if 200 <= resp.status_code < 300:
            return DriverResult(
                ok=True,
                status_code=resp.status_code,
                error_type=None,
                diagnostic=f"Agent at {target_url} responded {resp.status_code}.",
            )

        error_type = "rate_limit" if resp.status_code == 429 else (
            "server_error" if resp.status_code in _TRANSIENT_STATUS_CODES else "client_error"
        )
        return DriverResult(
            ok=False,
            status_code=resp.status_code,
            error_type=error_type,
            diagnostic=resp.text[:500],
        )
