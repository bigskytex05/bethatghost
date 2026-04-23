from __future__ import annotations

import base64
from pathlib import Path

import nacl.signing


def generate_keypair() -> tuple[nacl.signing.SigningKey, nacl.signing.VerifyKey]:
    signing_key = nacl.signing.SigningKey.generate()
    return signing_key, signing_key.verify_key


def signing_key_to_b64(key: nacl.signing.SigningKey) -> str:
    return base64.b64encode(bytes(key)).decode()


def verify_key_to_b64(key: nacl.signing.VerifyKey) -> str:
    return base64.b64encode(bytes(key)).decode()


def signing_key_from_b64(b64: str) -> nacl.signing.SigningKey:
    return nacl.signing.SigningKey(base64.b64decode(b64))


def verify_key_from_b64(b64: str) -> nacl.signing.VerifyKey:
    return nacl.signing.VerifyKey(base64.b64decode(b64))


def load_signing_key(env_value: str | None, file_path: str | None) -> nacl.signing.SigningKey:
    """Load a signing key from a base64 env var or a file containing base64."""
    if env_value:
        return signing_key_from_b64(env_value)
    if file_path:
        raw = Path(file_path).read_text().strip()
        return signing_key_from_b64(raw)
    raise ValueError("No signing key source provided (env or file).")


def load_verify_key(env_value: str | None, file_path: str | None) -> nacl.signing.VerifyKey:
    """Load a verify key from a base64 env var or a file containing base64."""
    if env_value:
        return verify_key_from_b64(env_value)
    if file_path:
        raw = Path(file_path).read_text().strip()
        return verify_key_from_b64(raw)
    raise ValueError("No verify key source provided (env or file).")
