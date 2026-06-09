"""Password hashing and session tokens — stdlib only (no extra dependencies).

Passwords are stored as PBKDF2-HMAC-SHA256 with a per-user random salt. Sessions
are opaque random tokens kept server-side (see the `sessions` table), so they can
be revoked and carry an expiry — simpler and safer for an MVP than self-encoded
JWTs.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

_ITERATIONS = 200_000


def hash_password(password: str) -> tuple[str, str]:
    """Return (salt_hex, hash_hex) for a new password."""
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return salt.hex(), dk.hex()


def verify_password(password: str, salt_hex: str, hash_hex: str) -> bool:
    """Constant-time check of a password against a stored salt+hash."""
    try:
        salt = bytes.fromhex(salt_hex)
    except (ValueError, TypeError):
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return hmac.compare_digest(dk.hex(), hash_hex or "")


def new_token() -> str:
    return secrets.token_urlsafe(32)
