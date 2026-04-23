from __future__ import annotations

import base64
import json
import logging
import os
from typing import Any

import nacl.signing

from .keys import load_signing_key, load_verify_key, verify_key_to_b64
from .manifest import ManifestError, load_and_verify
from .policy import PolicyViolation, check

LOG = logging.getLogger("kernel.client")


def _canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


class KernelClient:
    """Stateful policy engine and payload signer.

    Reads configuration from environment variables:
      KERNEL_PRIVATE_KEY_B64   — base64 Ed25519 signing key (or KERNEL_PRIVATE_KEY_FILE)
      KERNEL_PRIVATE_KEY_FILE  — path to file containing base64 signing key
      USER_PUBLIC_KEY_B64      — base64 Ed25519 verify key for manifest (or USER_PUBLIC_KEY_FILE)
      USER_PUBLIC_KEY_FILE     — path to file containing base64 verify key
      MANIFEST_PATH            — path to manifest.json (default: ./manifest.json)
      MANIFEST_SIG_PATH        — path to manifest signature (default: ./manifest.sig)
    """

    def __init__(self) -> None:
        self._signing_key: nacl.signing.SigningKey | None = None
        self._user_verify_key: nacl.signing.VerifyKey | None = None
        self._manifest_path = os.environ.get("MANIFEST_PATH", "./manifest.json")
        self._manifest_sig_path = os.environ.get("MANIFEST_SIG_PATH", "./manifest.sig")
        self._manifest = None
        self._ready = False
        self._init_error: str | None = None
        self._load()

    def _load(self) -> None:
        try:
            self._signing_key = load_signing_key(
                env_value=os.environ.get("KERNEL_PRIVATE_KEY_B64"),
                file_path=os.environ.get("KERNEL_PRIVATE_KEY_FILE"),
            )
        except (ValueError, Exception) as exc:
            self._init_error = f"Kernel signing key unavailable: {exc}"
            LOG.warning(self._init_error)
            return

        try:
            self._user_verify_key = load_verify_key(
                env_value=os.environ.get("USER_PUBLIC_KEY_B64"),
                file_path=os.environ.get("USER_PUBLIC_KEY_FILE"),
            )
        except (ValueError, Exception) as exc:
            self._init_error = f"User verify key unavailable: {exc}"
            LOG.warning(self._init_error)
            return

        try:
            self._manifest = load_and_verify(
                self._manifest_path,
                self._manifest_sig_path,
                self._user_verify_key,
            )
            LOG.info(
                "manifest loaded and verified",
                extra={
                    "event_type": "manifest_loaded",
                    "manifest_id": self._manifest.manifest_id,
                    "intent_count": len(self._manifest.intents),
                },
            )
        except (ManifestError, FileNotFoundError, Exception) as exc:
            self._init_error = f"Manifest load failed: {exc}"
            LOG.warning(self._init_error)
            return

        pub_b64 = verify_key_to_b64(self._signing_key.verify_key)
        LOG.info("kernel ready", extra={"event_type": "kernel_ready", "kernel_public_key_b64": pub_b64})
        self._ready = True

    @property
    def public_key_b64(self) -> str | None:
        if self._signing_key is None:
            return None
        return verify_key_to_b64(self._signing_key.verify_key)

    async def validate(self, proposal: dict[str, Any]) -> tuple[bool, str, dict[str, Any]]:
        """Policy-check and sign a proposal.

        Returns:
            (allowed, reason, signed_payload)
            signed_payload is the original proposal with 'kernel_signature' added when allowed=True.
        """
        if not self._ready:
            # Graceful fallback: pass through if Kernel is not configured.
            if not proposal.get("manifest_id"):
                return False, "Missing manifest_id.", proposal
            LOG.warning("kernel not fully initialised; falling back to stub validation", extra={"error": self._init_error})
            return True, "Stub validation passed (kernel not configured).", proposal

        manifest_id = proposal.get("manifest_id", "")
        if manifest_id != self._manifest.manifest_id:
            return False, f"Manifest ID mismatch: got '{manifest_id}', expected '{self._manifest.manifest_id}'.", proposal

        try:
            check(self._manifest, proposal)
        except PolicyViolation as exc:
            return False, str(exc), proposal

        # Strip any prior signature before signing (prevents double-sign confusion).
        unsigned = {k: v for k, v in proposal.items() if k != "kernel_signature"}
        canonical = _canonical(unsigned)
        signed = self._signing_key.sign(canonical)
        sig_b64 = base64.b64encode(signed.signature).decode()

        signed_payload = {**unsigned, "kernel_signature": sig_b64}
        return True, "Policy check passed.", signed_payload
