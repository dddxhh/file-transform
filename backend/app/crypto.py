from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import MASTER_KEY

_AES = AESGCM(MASTER_KEY)


def encrypt_secret(value: str | None, aad: str) -> str | None:
    if not value:
        return None
    nonce = os.urandom(12)
    ciphertext = _AES.encrypt(nonce, value.encode("utf-8"), aad.encode("utf-8"))
    return base64.b64encode(nonce + ciphertext).decode("ascii")


def decrypt_secret(token: str | None, aad: str) -> str | None:
    if not token:
        return None
    raw = base64.b64decode(token)
    nonce, ciphertext = raw[:12], raw[12:]
    return _AES.decrypt(nonce, ciphertext, aad.encode("utf-8")).decode("utf-8")
