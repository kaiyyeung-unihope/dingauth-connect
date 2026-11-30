"""Directory webhook signature check (docs/04-directory-consumer.md).

Call with the RAW request body bytes. On success only record "catch-up needed" and return 2xx;
the worker fetches /api/directory/v1/changes from its persisted cursor.
"""
from __future__ import annotations

import hashlib
import hmac
import time

MAX_SKEW_SECONDS = 300


def verify_notification(body: bytes, *, timestamp: str, signature: str, client: str,
                        expected_client: str, secret: str, now: float | None = None) -> bool:
    if not secret or not hmac.compare_digest(client.encode(), expected_client.encode()):
        return False
    try:
        sent = int(timestamp)
    except ValueError:
        return False
    if abs((time.time() if now is None else now) - sent) > MAX_SKEW_SECONDS:
        return False
    expected = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.lower())
