"""Checking that a webhook call came from Connect.

``X-Connect-Signature: t=<unix seconds>,v1=<hex>[,v1=<hex>]`` — HMAC-SHA256 of
``t + "." + body`` with the endpoint's signing secret. While a new secret is coming in the
header carries two ``v1`` values: either matching is enough. A call more than five minutes
old is refused, so a captured one cannot be replayed later.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from collections.abc import Mapping
from typing import Any

from ingeniouspro_connect.errors import ConnectError

SIGNATURE_HEADER = "X-Connect-Signature"
TOLERANCE_SECONDS = 300


class WebhookVerificationError(ConnectError):
    """The call is not from Connect, was changed on the way, or is too old."""


def _header(headers: Mapping[str, str], name: str) -> str | None:
    lowered = name.lower()
    return next((v for k, v in headers.items() if k.lower() == lowered), None)


def is_from_connect(
    raw_body: bytes | str,
    signature_header: str | None,
    secret: str,
    *,
    tolerance: int = TOLERANCE_SECONDS,
    now: float | None = None,
) -> bool:
    """Whether ``raw_body`` — the request body exactly as received, before any JSON
    parsing — carries a fresh signature made with ``secret``."""
    if not signature_header or not secret:
        return False
    body = raw_body.encode() if isinstance(raw_body, str) else raw_body
    parts = [p.split("=", 1) for p in signature_header.split(",") if "=" in p]
    stamp = next((v.strip() for k, v in parts if k.strip() == "t"), "")
    if not stamp.isdigit():
        return False
    moment = time.time() if now is None else now
    if abs(moment - int(stamp)) >= tolerance:
        return False
    expected = hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
    return any(k.strip() == "v1" and hmac.compare_digest(expected, v.strip()) for k, v in parts)


def verify_webhook(
    raw_body: bytes | str,
    headers: Mapping[str, str],
    secret: str,
    *,
    tolerance: int = TOLERANCE_SECONDS,
    now: float | None = None,
) -> dict[str, Any]:
    """The event, once its signature is checked; :class:`WebhookVerificationError` if not.

    Answer the call with any 2xx once you have it. The event's ``id`` is the same on every
    retry and repeat: keep the ones you have handled. A new endpoint's first event is
    ``webhook.verify``: answer its ``data.challenge`` back (see :func:`challenge_answer`).
    """
    header = _header(headers, SIGNATURE_HEADER)
    if not is_from_connect(raw_body, header, secret, tolerance=tolerance, now=now):
        raise WebhookVerificationError("webhook signature does not match, or it is too old")
    event = json.loads(raw_body)
    if not isinstance(event, dict):
        raise WebhookVerificationError("webhook body is not an event")
    return event


def challenge_answer(event: Mapping[str, Any]) -> dict[str, Any] | None:
    """The body to answer a ``webhook.verify`` event with; ``None`` for any other event."""
    if event.get("type") != "webhook.verify":
        return None
    data = event.get("data")
    return {"challenge": data.get("challenge") if isinstance(data, Mapping) else None}
