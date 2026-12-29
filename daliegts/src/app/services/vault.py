"""Zugangsdaten verschlüsselt in der Datenbank (v0.38.33, zuerst für das Lidl-Token).

Schlüssel: aus dem Geheimnis der Installation (Datei .secret_key im Datenordner, nicht in der Datenbank) per HMAC-SHA256 abgeleitet.
Verfahren: HMAC-SHA256 im Zählermodus mit zufälliger Nonce, dazu ein HMAC über Nonce und Geheimtext (encrypt-then-MAC).
Wer nur die Datenbank oder ein Datenbank-Backup hat, kann damit nichts anfangen; wer den ganzen Datenordner hat, schon.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from ..config import settings

PREFIX = "v1:"


def _key(use: bytes) -> bytes:
    return hmac.new(settings.secret_key.encode(), b"daliegts-vault:" + use, hashlib.sha256).digest()


def _xor(data: bytes, nonce: bytes) -> bytes:
    key, out = _key(b"enc"), bytearray()
    for i in range(0, len(data), 32):
        block = hmac.new(key, nonce + (i // 32).to_bytes(8, "big"), hashlib.sha256).digest()
        out += bytes(a ^ b for a, b in zip(data[i:i + 32], block, strict=False))
    return bytes(out)


def seal(text: str) -> str:
    nonce = secrets.token_bytes(16)
    body = nonce + _xor(text.encode(), nonce)
    return PREFIX + base64.urlsafe_b64encode(hmac.new(_key(b"mac"), body, hashlib.sha256).digest() + body).decode()


def unseal(blob: str) -> str:
    """Klartext oder „“ (leer, verändert oder mit anderem Schlüssel verschlüsselt)."""
    if not (blob or "").startswith(PREFIX):
        return ""
    try:
        raw = base64.urlsafe_b64decode(blob[len(PREFIX):])
    except ValueError:
        return ""
    tag, body = raw[:32], raw[32:]
    if len(body) < 16 or not hmac.compare_digest(tag, hmac.new(_key(b"mac"), body, hashlib.sha256).digest()):
        return ""
    return _xor(body[16:], body[:16]).decode()
