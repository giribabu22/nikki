"""Generate an Ed25519 key pair or sign/verify a Nikki update installer manifest.

Usage:
    python scripts/sign_update.py keygen --out-dir ./signing-keys
    python scripts/sign_update.py sign --version 4.2.2 --file dist/Nikki_Slim_Setup.exe --key signing-keys/ed25519_private.pem
    python scripts/sign_update.py verify --version 4.2.2 --sha256 <hex> --signature <b64> --pub-key <b64>

The generated private key MUST be stored offline or in CI secrets, never in Git.
The base64 public key goes into `NIKKI_UPDATE_PUBLIC_KEY`.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nikki.core import updater


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def cmd_keygen(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    priv_path = out_dir / "ed25519_private.pem"
    pub_path = out_dir / "ed25519_public.b64"
    if priv_path.exists() and not args.force:
        print(f"Refusing to overwrite existing key: {priv_path}", file=sys.stderr)
        return 1
    priv = Ed25519PrivateKey.generate()
    priv_pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_b64 = base64.b64encode(priv.public_key().public_bytes_raw()).decode("ascii")
    priv_path.write_bytes(priv_pem)
    pub_path.write_text(pub_b64 + "\n", encoding="utf-8")
    print(f"Private key saved to: {priv_path} (KEEP SECRET, DO NOT COMMIT)")
    print(f"Public key (NIKKI_UPDATE_PUBLIC_KEY): {pub_b64}")
    print(f"Public key saved to: {pub_path}")
    return 0


def cmd_sign(args: argparse.Namespace) -> int:
    installer = Path(args.file)
    if not installer.is_file():
        print(f"Installer not found: {installer}", file=sys.stderr)
        return 1
    priv_path = Path(args.key)
    if not priv_path.is_file():
        print(f"Private key not found: {priv_path}", file=sys.stderr)
        return 1
    priv = serialization.load_pem_private_key(priv_path.read_bytes(), password=None)
    if not isinstance(priv, Ed25519PrivateKey):
        print("Key must be an Ed25519 private key.", file=sys.stderr)
        return 1
    sha256 = _sha256_file(installer)
    payload = f"{args.version.strip()}:{sha256}".encode("ascii")
    sig_b64 = base64.b64encode(priv.sign(payload)).decode("ascii")
    pub_b64 = base64.b64encode(priv.public_key().public_bytes_raw()).decode("ascii")
    manifest = {
        "version": args.version.strip(),
        "url": args.url or "",
        "sha256": sha256,
        "signature": sig_b64,
        "notes": args.notes or "",
    }
    print(json.dumps(manifest, indent=2))
    print(f"\n# Verified locally: {updater.verify_signature(args.version, sha256, sig_b64, pub_b64)}", file=sys.stderr)
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    ok = updater.verify_signature(args.version, args.sha256, args.signature, args.pub_key)
    print("VALID" if ok else "INVALID")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Nikki Ed25519 update signing tool")
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("keygen", help="Generate a new Ed25519 signing key pair")
    p_gen.add_argument("--out-dir", required=True, help="Directory to write key files")
    p_gen.add_argument("--force", action="store_true", help="Overwrite existing private key")
    p_gen.set_defaults(func=cmd_keygen)

    p_sign = sub.add_parser("sign", help="Compute SHA-256 and Ed25519 signature for an installer")
    p_sign.add_argument("--version", required=True, help="Release version (e.g. 4.2.2)")
    p_sign.add_argument("--file", required=True, help="Path to installer binary")
    p_sign.add_argument("--key", required=True, help="Path to Ed25519 private PEM key")
    p_sign.add_argument("--url", default="", help="HTTPS download URL for the update feed JSON")
    p_sign.add_argument("--notes", default="", help="Optional release notes summary")
    p_sign.set_defaults(func=cmd_sign)

    p_ver = sub.add_parser("verify", help="Verify an update signature")
    p_ver.add_argument("--version", required=True)
    p_ver.add_argument("--sha256", required=True)
    p_ver.add_argument("--signature", required=True)
    p_ver.add_argument("--pub-key", required=True)
    p_ver.set_defaults(func=cmd_verify)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
