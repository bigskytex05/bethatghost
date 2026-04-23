from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .manifest import Intent, Manifest


class PolicyViolation(Exception):
    pass


def check(manifest: Manifest, proposal: dict[str, Any]) -> Intent:
    """Validate proposal against the manifest. Returns the matched Intent or raises PolicyViolation."""
    intent_id = proposal.get("intent_id", "")
    modality = proposal.get("modality", "")
    now = datetime.now(timezone.utc)

    intent = manifest.get_intent(intent_id)
    if intent is None:
        raise PolicyViolation(f"Intent '{intent_id}' not found in manifest '{manifest.manifest_id}'.")

    if modality not in intent.allowed_modalities:
        raise PolicyViolation(
            f"Modality '{modality}' is not allowed for intent '{intent_id}'. "
            f"Allowed: {intent.allowed_modalities}."
        )

    if intent.time_windows is not None:
        if not any(w.is_active(now) for w in intent.time_windows):
            raise PolicyViolation(
                f"Intent '{intent_id}' is outside its allowed time windows (current UTC hour: {now.hour})."
            )

    recipient = (proposal.get("data") or {}).get("to")
    if intent.allowed_recipients is not None and recipient is not None:
        normalized_recipient = recipient.replace("whatsapp:", "")
        allowed = [r.replace("whatsapp:", "") for r in intent.allowed_recipients]
        if normalized_recipient not in allowed:
            raise PolicyViolation(
                f"Recipient '{recipient}' is not in the allowed list for intent '{intent_id}'."
            )

    return intent
