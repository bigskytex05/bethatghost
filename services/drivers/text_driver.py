from __future__ import annotations

import os
from typing import Any

import httpx

from ..base_driver import BaseDriver, DriverResult

_TWILIO_BASE = "https://api.twilio.com/2010-04-01"

_TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}


def _twilio_auth() -> tuple[str, str]:
    sid = os.environ["TWILIO_ACCOUNT_SID"]
    token = os.environ["TWILIO_AUTH_TOKEN"]
    return sid, token


class TextDriver(BaseDriver):
    """SMS and WhatsApp via Twilio REST API.

    Expected payload data fields:
      - to:      E.164 phone number or 'whatsapp:+1...'
      - body:    Message text
      - channel: 'sms' (default) or 'whatsapp'
    """

    @property
    def modality(self) -> str:
        return "text"

    async def send(self, data: dict[str, Any]) -> DriverResult:
        try:
            account_sid, auth_token = _twilio_auth()
        except KeyError as exc:
            return DriverResult(
                ok=False,
                status_code=0,
                error_type="config",
                diagnostic=f"Missing Twilio credential: {exc}",
            )

        from_number = os.environ.get("TWILIO_FROM_NUMBER", "")
        if not from_number:
            return DriverResult(ok=False, status_code=0, error_type="config", diagnostic="TWILIO_FROM_NUMBER not set.")

        channel = data.get("channel", "sms")
        to = data.get("to", "")
        body = data.get("body", "")

        if channel == "whatsapp":
            from_number = f"whatsapp:{from_number}" if not from_number.startswith("whatsapp:") else from_number
            to = f"whatsapp:{to}" if not to.startswith("whatsapp:") else to

        url = f"{_TWILIO_BASE}/Accounts/{account_sid}/Messages.json"
        form = {"From": from_number, "To": to, "Body": body}

        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.post(url, data=form, auth=(account_sid, auth_token))
        except httpx.TimeoutException:
            return DriverResult(ok=False, status_code=0, error_type="timeout", diagnostic="Twilio request timed out.")
        except httpx.RequestError as exc:
            return DriverResult(ok=False, status_code=0, error_type="network", diagnostic=str(exc))

        if resp.status_code in (200, 201):
            sid = resp.json().get("sid", "")
            return DriverResult(ok=True, status_code=resp.status_code, error_type=None, diagnostic=f"Message queued: {sid}")

        error_type = "rate_limit" if resp.status_code == 429 else (
            "server_error" if resp.status_code in _TRANSIENT_STATUS_CODES else "client_error"
        )
        return DriverResult(
            ok=False,
            status_code=resp.status_code,
            error_type=error_type,
            diagnostic=resp.text[:500],
        )
