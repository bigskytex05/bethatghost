#!/usr/bin/env python3
"""
bethatghost keygen — generate and manage Ed25519 keypairs.

Usage:
  python tools/keygen.py gen-user     # generate user keypair
  python tools/keygen.py gen-kernel   # generate kernel keypair
  python tools/keygen.py sign-manifest [manifest.json] [user_private.key]
                                       # sign a manifest with the user's private key
  python tools/keygen.py verify-manifest [manifest.json] [manifest.sig] [user_public.key]
                                       # verify a manifest signature
"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kernel.keys import generate_keypair, signing_key_from_b64, signing_key_to_b64, verify_key_to_b64


def _canonical(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def cmd_gen_user() -> None:
    sk, vk = generate_keypair()
    priv_b64 = signing_key_to_b64(sk)
    pub_b64 = verify_key_to_b64(vk)
    Path("user_private.key").write_text(priv_b64)
    Path("user_public.key").write_text(pub_b64)
    print("Generated user keypair:")
    print(f"  Private key → user_private.key  (KEEP SECRET)")
    print(f"  Public key  → user_public.key")
    print(f"\nSet in service env:")
    print(f"  USER_PUBLIC_KEY_B64={pub_b64}")


def cmd_gen_kernel() -> None:
    sk, vk = generate_keypair()
    priv_b64 = signing_key_to_b64(sk)
    pub_b64 = verify_key_to_b64(vk)
    Path("kernel_private.key").write_text(priv_b64)
    Path("kernel_public.key").write_text(pub_b64)
    print("Generated kernel keypair:")
    print(f"  Private key → kernel_private.key  (KEEP SECRET)")
    print(f"  Public key  → kernel_public.key")
    print(f"\nSet in service env:")
    print(f"  KERNEL_PRIVATE_KEY_B64={priv_b64}")
    print(f"  BETHATGHOST_KERNEL_PUBLIC_KEY={pub_b64}  (for dispatcher fallback)")


def cmd_sign_manifest(manifest_path: str, key_path: str) -> None:
    import nacl.signing
    data = json.loads(Path(manifest_path).read_text())
    sk_b64 = Path(key_path).read_text().strip()
    sk = signing_key_from_b64(sk_b64)
    canonical = _canonical(data)
    signed = sk.sign(canonical)
    sig_b64 = base64.b64encode(signed.signature).decode()
    sig_file = Path(manifest_path).with_suffix(".sig")
    sig_file.write_text(sig_b64)
    print(f"Manifest signed → {sig_file}")
    print(f"Signature: {sig_b64}")


def cmd_verify_manifest(manifest_path: str, sig_path: str, pub_key_path: str) -> None:
    import nacl.exceptions
    import nacl.signing
    from kernel.keys import verify_key_from_b64
    data = json.loads(Path(manifest_path).read_text())
    sig_b64 = Path(sig_path).read_text().strip()
    pub_b64 = Path(pub_key_path).read_text().strip()
    vk = verify_key_from_b64(pub_b64)
    sig_bytes = base64.b64decode(sig_b64)
    try:
        vk.verify(_canonical(data), sig_bytes)
        print("✓ Manifest signature is VALID.")
    except nacl.exceptions.BadSignatureError:
        print("✗ Manifest signature is INVALID.")
        sys.exit(1)


def main() -> None:
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(0)

    cmd = args[0]
    if cmd == "gen-user":
        cmd_gen_user()
    elif cmd == "gen-kernel":
        cmd_gen_kernel()
    elif cmd == "sign-manifest":
        manifest = args[1] if len(args) > 1 else "manifest.json"
        key = args[2] if len(args) > 2 else "user_private.key"
        cmd_sign_manifest(manifest, key)
    elif cmd == "verify-manifest":
        manifest = args[1] if len(args) > 1 else "manifest.json"
        sig = args[2] if len(args) > 2 else "manifest.sig"
        pub = args[3] if len(args) > 3 else "user_public.key"
        cmd_verify_manifest(manifest, sig, pub)
    else:
        print(f"Unknown command: {cmd}")
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
