from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from datetime import datetime, time, timezone
from pathlib import Path
from typing import Any

import nacl.exceptions
import nacl.signing


@dataclass
class TimeWindow:
    """UTC hour range [start, end) within which an intent is allowed to fire."""
    start_hour: int
    end_hour: int

    def is_active(self, now: datetime) -> bool:
        utc_hour = now.astimezone(timezone.utc).hour
        if self.start_hour <= self.end_hour:
            return self.start_hour <= utc_hour < self.end_hour
        # Wraps midnight (e.g. 22–06)
        return utc_hour >= self.start_hour or utc_hour < self.end_hour


@dataclass
class Intent:
    id: str
    description: str
    allowed_modalities: list[str]
    allowed_recipients: list[str] | None  # None = unrestricted
    time_windows: list[TimeWindow] | None  # None = always allowed


@dataclass
class Manifest:
    manifest_id: str
    version: str
    intents: dict[str, Intent] = field(default_factory=dict)

    def get_intent(self, intent_id: str) -> Intent | None:
        return self.intents.get(intent_id)


class ManifestError(Exception):
    pass


def _canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def load_and_verify(
    manifest_path: str,
    sig_path: str,
    user_verify_key: nacl.signing.VerifyKey,
) -> Manifest:
    raw = Path(manifest_path).read_text()
    data = json.loads(raw)

    sig_b64 = Path(sig_path).read_text().strip()
    sig_bytes = base64.b64decode(sig_b64)

    try:
        user_verify_key.verify(_canonical(data), sig_bytes)
    except nacl.exceptions.BadSignatureError as exc:
        raise ManifestError("Manifest signature is invalid — file may have been tampered with.") from exc

    intents: dict[str, Intent] = {}
    for entry in data.get("intents", []):
        windows = None
        if entry.get("time_windows"):
            windows = [
                TimeWindow(start_hour=w["start_hour"], end_hour=w["end_hour"])
                for w in entry["time_windows"]
            ]
        intents[entry["id"]] = Intent(
            id=entry["id"],
            description=entry.get("description", ""),
            allowed_modalities=entry.get("allowed_modalities", []),
            allowed_recipients=entry.get("allowed_recipients"),
            time_windows=windows,
        )

    return Manifest(
        manifest_id=data["manifest_id"],
        version=str(data.get("version", "1")),
        intents=intents,
    )
