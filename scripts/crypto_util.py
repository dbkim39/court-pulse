"""AES-256-GCM + PBKDF2-HMAC-SHA256 encryption compatible with browser Web Crypto API."""

from __future__ import annotations

import base64
import json
import os
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

DEFAULT_ITERATIONS = 210_000
SALT_BYTES = 16
IV_BYTES = 12
KEY_BYTES = 32


def _derive_key(passcode: str, salt: bytes, iterations: int = DEFAULT_ITERATIONS) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=KEY_BYTES,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(passcode.encode("utf-8"))


def encrypt_payload(data: Any, passcode: str, iterations: int = DEFAULT_ITERATIONS) -> dict[str, Any]:
    """Serialize data as compact JSON and encrypt with AES-256-GCM."""
    if not passcode or not passcode.strip():
        raise ValueError("Passcode must be a non-empty string.")

    salt = os.urandom(SALT_BYTES)
    iv = os.urandom(IV_BYTES)
    key = _derive_key(passcode, salt, iterations)

    plaintext = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(iv, plaintext, None)

    return {
        "v": 1,
        "kdf": "PBKDF2-SHA256",
        "iter": iterations,
        "salt": base64.b64encode(salt).decode("ascii"),
        "iv": base64.b64encode(iv).decode("ascii"),
        "ct": base64.b64encode(ciphertext).decode("ascii"),
    }


def decrypt_payload(envelope: dict[str, Any], passcode: str) -> Any:
    """Decrypt an AES-256-GCM envelope produced by encrypt_payload."""
    if envelope.get("v") != 1:
        raise ValueError(f"Unsupported envelope version: {envelope.get('v')}")

    iterations = int(envelope["iter"])
    salt = base64.b64decode(envelope["salt"])
    iv = base64.b64decode(envelope["iv"])
    ciphertext = base64.b64decode(envelope["ct"])

    key = _derive_key(passcode, salt, iterations)
    plaintext = AESGCM(key).decrypt(iv, ciphertext, None)
    return json.loads(plaintext.decode("utf-8"))
