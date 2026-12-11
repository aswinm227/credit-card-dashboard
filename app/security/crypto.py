"""Encryption at rest for stored secrets (bank PDF passwords, OAuth secrets/tokens)."""
import base64
import hashlib
import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from flask import current_app

PREFIX = "enc1:"


def _key_path() -> Path:
    return Path(current_app.config["INSTANCE_DIR"]) / "secret.key"


def _write_private(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def load_key() -> bytes:
    env = os.environ.get("CCD_ENCRYPTION_KEY")
    if env:
        return env.encode()
    path = _key_path()
    if not path.exists():
        _write_private(path, Fernet.generate_key())
    return path.read_bytes().strip()


def key_status() -> dict:
    env = bool(os.environ.get("CCD_ENCRYPTION_KEY"))
    path = _key_path()
    ok = env or path.exists()
    return {"configured": ok, "source": "environment" if env else str(path)}


def key_fingerprint() -> str:
    return hashlib.sha256(load_key()).hexdigest()[:10]


def encrypt(value: str) -> str:
    return PREFIX + Fernet(load_key()).encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    if not token.startswith(PREFIX):
        raise ValueError("Value is not encrypted")
    try:
        return Fernet(load_key()).decrypt(token[len(PREFIX):].encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Cannot decrypt value: encryption key mismatch") from exc


def passphrase_encrypt(data: bytes, passphrase: str) -> bytes:
    salt = secrets.token_bytes(16)
    key = base64.urlsafe_b64encode(
        Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(passphrase.encode())
    )
    return b"CCDENC1" + salt + Fernet(key).encrypt(data)


def passphrase_decrypt(blob: bytes, passphrase: str) -> bytes:
    if not blob.startswith(b"CCDENC1"):
        raise ValueError("Not an encrypted backup")
    salt, body = blob[7:23], blob[23:]
    key = base64.urlsafe_b64encode(
        Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(passphrase.encode())
    )
    try:
        return Fernet(key).decrypt(body)
    except InvalidToken as exc:
        raise ValueError("Wrong passphrase or corrupted backup") from exc
