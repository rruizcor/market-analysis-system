"""Password hashing.

Uses ``bcrypt`` directly rather than passlib: passlib 1.7.4 breaks against
bcrypt 5.x, and it imports the ``crypt`` module, which was removed in Python
3.13. Neither is a problem worth inheriting.

Passwords are SHA-256'd and base64-encoded before hashing. bcrypt ignores
everything past 72 bytes, so without this a long passphrase would silently
collapse to its first 72 bytes and two different passwords could authenticate
the same account. Pre-hashing gives every password a fixed 44-byte input.
"""
from __future__ import annotations

import base64
import hashlib

import bcrypt

# Work factor. Higher is slower to brute-force and slower to log in with.
BCRYPT_ROUNDS = 12


def _prepare(password: str) -> bytes:
    """Reduce a password to a fixed-length digest bcrypt cannot truncate."""
    return base64.b64encode(hashlib.sha256(password.encode("utf-8")).digest())


def hash_password(password: str) -> str:
    """Hash a password for storage. Each call salts independently."""
    if not password:
        raise ValueError("password must not be empty")
    return bcrypt.hashpw(_prepare(password), bcrypt.gensalt(rounds=BCRYPT_ROUNDS)).decode()


def verify_password(password: str, password_hash: str) -> bool:
    """Check a password against a stored hash.

    Returns False rather than raising on a malformed hash, so a corrupted row
    denies access instead of returning a 500 that distinguishes it from a wrong
    password.
    """
    if not password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(_prepare(password), password_hash.encode())
    except (ValueError, TypeError):
        return False
