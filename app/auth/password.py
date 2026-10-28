"""Password hashing with scrypt from the standard library.

Layer: auth. ``ScryptPasswordHasher`` hashes with a random 16-byte salt and stores
``scrypt$N$r$p$salt$key`` (base64 parts), so the cost parameters travel with each hash and can
be raised later. ``verify`` re-derives the key with the stored parameters, compares in constant
time (``hmac.compare_digest``) and returns False for any malformed or non-scrypt hash instead of
raising. Passwords are never logged or stored in clear. ``PasswordHasher`` is the interface used
by the login service.

Depends on:
    - No project modules (``hashlib``, ``hmac``, ``base64``, ``os`` from the standard library).

Used by:
    - ``app.auth.login_service``: type of the hasher it is given.
    - ``app.auth.factory``: creates the production hasher.
    - ``scripts/hash_password.py``: produces hashes for new control-database users.
    - ``tests.auth_support``, ``tests.test_auth_tokens``.

Notes:
    - ``verify`` trusts the cost parameters stored in the hash; they come from the control
      database, which the application only reads.
"""

import base64
import hashlib
import hmac
import os
from typing import Protocol

SCHEME = "scrypt"
SCRYPT_COST = 2**14
SCRYPT_BLOCK_SIZE = 8
SCRYPT_PARALLELISM = 1
SALT_BYTES = 16
KEY_BYTES = 32
SCRYPT_MAX_MEMORY_BYTES = 64 * 1024 * 1024


class PasswordHasher(Protocol):
    """Interface for password hashing so the login service does not depend on one algorithm."""

    def hash(self, password: str) -> str:
        """Returns a salted, self-describing hash of the password."""
        ...

    def verify(self, password: str, stored_hash: str) -> bool:
        """True only if the password matches the stored hash; malformed hashes give False."""
        ...


def _encode(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


class ScryptPasswordHasher:
    """scrypt from the standard library. Stored form: scrypt$N$r$p$salt$key (base64 parts)."""

    def hash(self, password: str) -> str:
        """Hashes with a fresh random salt and the module's scrypt cost settings."""
        salt = os.urandom(SALT_BYTES)
        key = self._derive(password, salt, SCRYPT_COST, SCRYPT_BLOCK_SIZE, SCRYPT_PARALLELISM)
        return "$".join(
            [
                SCHEME,
                str(SCRYPT_COST),
                str(SCRYPT_BLOCK_SIZE),
                str(SCRYPT_PARALLELISM),
                _encode(salt),
                _encode(key),
            ]
        )

    def verify(self, password: str, stored_hash: str) -> bool:
        """Re-derives the key with the stored parameters and compares in constant time.

        Never raises on a malformed hash; returns False instead.
        """
        try:
            scheme, cost, block, parallel, salt_b64, key_b64 = stored_hash.split("$")
            if scheme != SCHEME:
                return False
            salt = base64.b64decode(salt_b64, validate=True)
            expected = base64.b64decode(key_b64, validate=True)
            actual = self._derive(
                password, salt, int(cost), int(block), int(parallel), len(expected)
            )
        except (ValueError, TypeError):
            return False
        return hmac.compare_digest(actual, expected)

    @staticmethod
    def _derive(
        password: str,
        salt: bytes,
        cost: int,
        block: int,
        parallel: int,
        length: int = KEY_BYTES,
    ) -> bytes:
        """Runs scrypt with a memory cap so hostile stored parameters cannot exhaust memory."""
        return hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=cost,
            r=block,
            p=parallel,
            dklen=length,
            maxmem=SCRYPT_MAX_MEMORY_BYTES,
        )
