from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from typing import Any

import httpx

from ..base_driver import BaseDriver, DriverResult

_TWILIO_BASE = "https://api.twilio.com/2010-04-01"
_ELEVENLABS_BASE = "https://api.elevenlabs.io/v1"

_TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}


def _build_say_twiml(text: str) -> str:
    response = ET.Element("Response")
    say = ET.SubElement(response, "Say")
    say.text = text
    return ET.tostring(response, encoding="unicode", xml_declaration=False)


class VoiceDriver(BaseDriver):
    """Outbound phone calls via Twilio.

    Expected payload data fields:
      - to:         E.164 destination number
      - text:       Text to speak (converted to TwiML <Say>)
      - twiml:      Raw TwiML string (takes precedence over 'text')
      - twiml_url:  URL Twilio will fetch for TwiML (takes precedence over both)
      - voice_id:   ElevenLabs voice ID — if set, TTS audio is generated and the
                    resulting `audio_url` must be provided or stored externally;
                    this driver uses ELEVENLABS_API_KEY to call ElevenLabs and
                    returns the audio bytes as 'audio_bytes' in a NotImplemented
                    result (storage/CDN integration is out of scope for v1).

    Minimum required env vars: TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER
    Optional: ELEVENLABS_API_KEY
    """

    @property
    def modality(self) -> str:
        return "voice"

    async def _elevenlabs_tts(self, text: str, voice_id: str) -> bytes | DriverResult:
        api_key = os.environ.get("ELEVENLABS_API_KEY", "")
        if not api_key:
            return DriverResult(ok=False, status_code=0, error_type="config", diagnostic="ELEVENLABS_API_KEY not set.")
        url = f"{_ELEVENLABS_BASE}/text-to-speech/{voice_id}"
        headers = {"xi-api-key": api_key, "Content-Type": "application/json", "Accept": "audio/mpeg"}
        body = {"text": text, "model_id": "eleven_monolingual_v1"}
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(url, json=body, headers=headers)
        except httpx.TimeoutException:
            return DriverResult(ok=False, status_code=0, error_type="timeout", diagnostic="ElevenLabs request timed out.")
        except httpx.RequestError as exc:
            return DriverResult(ok=False, status_code=0, error_type="network", diagnostic=str(exc))
        if resp.status_code != 200:
            error_type = "rate_limit" if resp.status_code == 429 else (
                "server_error" if resp.status_code in _TRANSIENT_STATUS_CODES else "client_error"
            )
            return DriverResult(ok=False, status_code=resp.status_code, error_type=error_type, diagnostic=resp.text[:300])
        return resp.content

    async def send(self, data: dict[str, Any]) -> DriverResult:
        try:
            account_sid = os.environ["TWILIO_ACCOUNT_SID"]
            auth_token = os.environ["TWILIO_AUTH_TOKEN"]
        except KeyError as exc:
            return DriverResult(ok=False, status_code=0, error_type="config", diagnostic=f"Missing Twilio credential: {exc}")

        from_number = os.environ.get("TWILIO_FROM_NUMBER", "")
        if not from_number:
            return DriverResult(ok=False, status_code=0, error_type="config", diagnostic="TWILIO_FROM_NUMBER not set.")

        to = data.get("to", "")
        if not to:
            return DriverResult(ok=False, status_code=0, error_type="client_error", diagnostic="'to' field required.")

        voice_id = data.get("voice_id")
        if voice_id:
            tts_result = await self._elevenlabs_tts(data.get("text", ""), voice_id)
            if isinstance(tts_result, DriverResult):
                return tts_result
            return DriverResult(
                ok=False,
                status_code=501,
                error_type="not_implemented",
                diagnostic=(
                    "ElevenLabs audio generated but CDN upload is not implemented in v1. "
                    "Provide 'twiml_url' pointing to hosted audio instead."
                ),
            )

        call_params: dict[str, str] = {"To": to, "From": from_number}

        if "twiml_url" in data:
            call_params["Url"] = data["twiml_url"]
        elif "twiml" in data:
            call_params["Twiml"] = data["twiml"]
        elif "text" in data:
            call_params["Twiml"] = _build_say_twiml(data["text"])
        else:
            return DriverResult(ok=False, status_code=0, error_type="client_error", diagnostic="Provide 'twiml_url', 'twiml', or 'text'.")

        url = f"{_TWILIO_BASE}/Accounts/{account_sid}/Calls.json"
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.post(url, data=call_params, auth=(account_sid, auth_token))
        except httpx.TimeoutException:
            return DriverResult(ok=False, status_code=0, error_type="timeout", diagnostic="Twilio call API timed out.")
        except httpx.RequestError as exc:
            return DriverResult(ok=False, status_code=0, error_type="network", diagnostic=str(exc))

        if resp.status_code in (200, 201):
            sid = resp.json().get("sid", "")
            return DriverResult(ok=True, status_code=resp.status_code, error_type=None, diagnostic=f"Call initiated: {sid}")

        error_type = "rate_limit" if resp.status_code == 429 else (
            "server_error" if resp.status_code in _TRANSIENT_STATUS_CODES else "client_error"
        )
        return DriverResult(ok=False, status_code=resp.status_code, error_type=error_type, diagnostic=resp.text[:500])
