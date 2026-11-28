"""
StockPile — Security: Argon2id Password Hashing (with Legacy Bcrypt Migration) & JWT
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import bcrypt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from jose import JWTError, jwt  # noqa: F401  # re-exported cleanly for callers

from backend.app.config import settings

_argon2_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Hash password with Argon2id (supports full length without 72-byte truncation)."""
    return _argon2_hasher.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    """Verify Argon2id hashes or legacy bcrypt ($2a$/$2b$/$2y$) hashes."""
    if not plain or not hashed:
        return False
    if hashed.startswith("$argon2"):
        try:
            return bool(_argon2_hasher.verify(hashed, plain))
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
    if hashed.startswith(("$2a$", "$2b$", "$2y$")):
        pw_bytes = plain.encode("utf-8")
        # Legacy bcrypt hashes only cover <= 72 UTF-8 bytes; fail closed if longer
        if len(pw_bytes) > 72:
            return False
        try:
            return bcrypt.checkpw(pw_bytes, hashed.encode("utf-8"))
        except ValueError:
            return False
    return False


def password_needs_rehash(hashed: str) -> bool:
    """Return True when a stored password hash should be upgraded to current Argon2id."""
    if hashed.startswith("$argon2"):
        try:
            return bool(_argon2_hasher.check_needs_rehash(hashed))
        except InvalidHashError:
            return True
    return True


def create_access_token(
    user_id: UUID, expires_delta: timedelta | None = None
) -> str:
    expire = datetime.now(UTC) + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    payload = {"sub": str(user_id), "exp": expire, "type": "access", "jti": str(uuid4())}
    return str(jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm))


def create_refresh_token(user_id: UUID) -> str:
    expire = datetime.now(UTC) + timedelta(
        days=settings.refresh_token_expire_days
    )
    payload = {"sub": str(user_id), "exp": expire, "type": "refresh", "jti": str(uuid4())}
    return str(jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm))


def decode_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT token. Raises JWTError on failure."""
    decoded = jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
    return dict(decoded)
