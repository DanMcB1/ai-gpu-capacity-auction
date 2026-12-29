"""Password hashing and session tokens (demo-grade, stdlib only).

Passwords: hashlib.pbkdf2_hmac("sha256", ..., salt, 200_000).
Sessions: a random token; only its SHA-256 is stored, with an expiry.
This is not production authentication (no MFA, rate limiting, or TLS here).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

ITERATIONS = 200_000
TOKEN_HOURS = 12


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str, salt_hex: str | None = None) -> tuple[str, str]:
    salt_hex = salt_hex or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), ITERATIONS)
    return digest.hex(), salt_hex


def verify_password(password: str, stored_hash: str, salt_hex: str) -> bool:
    digest, _ = hash_password(password, salt_hex)
    return hmac.compare_digest(digest, stored_hash)


def new_token() -> tuple[str, str, datetime]:
    token = secrets.token_urlsafe(32)
    return token, token_digest(token), utcnow() + timedelta(hours=TOKEN_HOURS)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
