"""Security primitives."""

import asyncio
import hashlib
import hmac
import secrets
from concurrent.futures import ThreadPoolExecutor
from functools import cache

from pwdlib import PasswordHash

_password_hash = PasswordHash.recommended()

# Each Argon2 hash uses 64 MiB and a full core, so a burst of logins must queue instead of
# exhausting the machine.
_hashing_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="password-hash")


async def hash_password(password: str) -> str:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_hashing_pool, _password_hash.hash, password)


async def verify_password(password: str, hashed: str | None) -> tuple[bool, str | None]:
    """Check a password. The second value is a replacement hash if the stored one is outdated.

    Without a stored hash, the same work is done and the check fails, so that response times do
    not reveal which accounts exist.
    """
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_hashing_pool, _verify, password, hashed)


def _verify(password: str, hashed: str | None) -> tuple[bool, str | None]:
    if hashed is None:
        _password_hash.verify(password, _unusable_hash())
        return False, None
    return _password_hash.verify_and_update(password, hashed)


@cache
def _unusable_hash() -> str:
    return _password_hash.hash(secrets.token_urlsafe())


def new_token() -> str:
    """Return an unguessable token with 256 bits of randomness."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Hash a random token for storage. Tokens are long, so no slow hash is needed."""
    return hashlib.sha256(token.encode()).hexdigest()


def sign_webhook(secret: str, body: bytes) -> str:
    """Return the X-Hub-Signature-256 header value for a request body."""
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_webhook(secret: str, body: bytes, signature: str | None) -> bool:
    """Check a signature header in constant time."""
    if signature is None:
        return False
    # Comparing bytes, because compare_digest refuses text containing non-ASCII characters.
    return hmac.compare_digest(sign_webhook(secret, body).encode(), signature.encode())
