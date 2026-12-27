"""Password hashing with Argon2id (argon2-cffi).

Why Argon2id: it is OWASP's first recommendation for storing passwords. It is slow
and memory-hungry on purpose, so someone who steals the users table can only try a
few guesses per second per CPU core instead of billions (as with plain SHA-256).

Each hash gets its own random salt, and the result is one string that contains the
algorithm, its settings, the salt and the hash, e.g. "$argon2id$v=19$m=65536,t=3,p=4$...".
So verifying needs nothing but that string, and two users with the same password
still get different hashes.
"""

from functools import lru_cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

# The library's defaults follow the current RFC 9106 recommendation.
_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Return the Argon2id hash string to store for `password`."""
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """True if `password` matches `password_hash`.

    The library raises an exception on a mismatch; we turn every failure into False
    so callers have one simple yes/no. VerificationError covers a wrong password,
    InvalidHashError a stored value that isn't an Argon2 hash at all.
    """
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


@lru_cache
def dummy_password_hash() -> str:
    """A real hash of a random-looking string, computed once and reused.

    Login verifies against it when the email doesn't exist. Without that, "unknown
    email" would answer in ~1 ms and "wrong password" in ~50 ms, and an attacker
    could time the responses to learn which emails have accounts.
    """
    return hash_password("dummy password that no account uses")
