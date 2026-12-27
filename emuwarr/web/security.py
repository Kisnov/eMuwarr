"""Cryptographic helpers for local authentication.

Password format: pbkdf2_sha256$<iterations>$<salt_b64>$<hash_b64> (600000 iterations for new hashes; a hash with
fewer still verifies and is redone at the next good login, see needs_rehash)
Token format:    secrets.token_urlsafe(48) — stored as SHA-256 hex in DB.

Rules enforced by validate_password_strength():
  - min 12 characters
  - at least one lowercase letter
  - at least one uppercase letter
  - at least one digit
  - at least one non-alphanumeric character (symbol)
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from typing import Optional

from ..i18n import t

_ITERATIONS = 600_000  # OWASP's figure for PBKDF2-HMAC-SHA256
_ALGO = "sha256"
_PREFIX = "pbkdf2_sha256"
_HASH_LEN = 32
_TOKEN_BYTES = 48
# Checked against when the user does not exist, so that answer takes as long as a wrong password (same iterations).
DUMMY_PASSWORD_HASH = f"{_PREFIX}${_ITERATIONS}${base64.b64encode(bytes(32)).decode('ascii')}$" \
    f"{base64.b64encode(bytes(_HASH_LEN)).decode('ascii')}"

_RE_LOWER = re.compile(r"[a-z]")
_RE_UPPER = re.compile(r"[A-Z]")
_RE_DIGIT = re.compile(r"\d")
_RE_SYMBOL = re.compile(r"[^a-zA-Z0-9]")


def strength_messages() -> dict[str, str]:
    """Public guidance, independent of the value being checked."""
    return {
        "length": t("La contraseña debe tener al menos 12 caracteres"),
        "lower": t("La contraseña debe contener al menos una letra minúscula"),
        "upper": t("La contraseña debe contener al menos una letra mayúscula"),
        "digit": t("La contraseña debe contener al menos un número"),
        "symbol": t("La contraseña debe contener al menos un símbolo"),
    }


def validate_password_strength(password: str) -> Optional[str]:
    """Return an error message if weak, or None if strong enough."""
    if len(password) < 12:
        return strength_messages()["length"]
    if not _RE_LOWER.search(password):
        return strength_messages()["lower"]
    if not _RE_UPPER.search(password):
        return strength_messages()["upper"]
    if not _RE_DIGIT.search(password):
        return strength_messages()["digit"]
    if not _RE_SYMBOL.search(password):
        return strength_messages()["symbol"]
    return None


def hash_password(password: str) -> str:
    """Return a salted PBKDF2-SHA256 hash string."""
    salt = secrets.token_bytes(32)
    dk = hashlib.pbkdf2_hmac(_ALGO, password.encode("utf-8"), salt, _ITERATIONS, dklen=_HASH_LEN)
    salt_b64 = base64.b64encode(salt).decode("ascii")
    hash_b64 = base64.b64encode(dk).decode("ascii")
    return f"{_PREFIX}${_ITERATIONS}${salt_b64}${hash_b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification of password against stored hash string."""
    try:
        algo, iterations_s, salt_b64, hash_b64 = stored_hash.split("$")
    except ValueError:
        return False
    if algo != _PREFIX:
        return False
    try:
        iterations = int(iterations_s)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
    except Exception:
        return False
    dk = hashlib.pbkdf2_hmac(_ALGO, password.encode("utf-8"), salt, iterations, dklen=_HASH_LEN)
    return hmac.compare_digest(dk, expected)


def pad_failed_verify(stored_hash: str) -> None:
    """After a wrong password against a hash with fewer iterations than new ones get, runs the missing ones, so the
    answer takes as long as for a name that does not exist (checked against DUMMY_PASSWORD_HASH)."""
    try:
        done = int(stored_hash.split("$")[1])
    except (IndexError, ValueError):
        done = 0
    if done < _ITERATIONS:
        hashlib.pbkdf2_hmac(_ALGO, b"", bytes(32), _ITERATIONS - done, dklen=_HASH_LEN)


def needs_rehash(stored_hash: str) -> bool:
    """Whether a hash that verified was made with fewer iterations than new ones get: redo it with the password."""
    try:
        algo, iterations_s, _, _ = stored_hash.split("$")
        return algo != _PREFIX or int(iterations_s) < _ITERATIONS
    except ValueError:
        return True


def create_token() -> str:
    """Return a new random opaque token (clear — hand to caller, never log)."""
    return secrets.token_urlsafe(_TOKEN_BYTES)


def hash_token(token: str) -> str:
    """Return SHA-256 hex digest of a clear token — this is what goes into DB."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_token(token: str, stored_hash: str) -> bool:
    """Constant-time comparison of a clear token against its stored hash."""
    return hmac.compare_digest(hash_token(token), stored_hash)


__all__ = [
    "validate_password_strength",
    "hash_password",
    "verify_password",
    "needs_rehash",
    "pad_failed_verify",
    "create_token",
    "hash_token",
    "verify_token",
]
