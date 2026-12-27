"""Security primitives."""

import hashlib
import hmac


def sign_webhook(secret: str, body: bytes) -> str:
    """Return the X-Hub-Signature-256 header value for a request body."""
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_webhook(secret: str, body: bytes, signature: str | None) -> bool:
    """Check a signature header in constant time."""
    if signature is None:
        return False
    # Comparing bytes, because compare_digest refuses text containing non-ASCII characters.
    return hmac.compare_digest(sign_webhook(secret, body).encode(), signature.encode())
