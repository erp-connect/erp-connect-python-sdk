"""Sending one request: retries and error mapping.

Retry rules (``max_retries`` extra attempts, exponential backoff with jitter):

* A connection that could not be made is always safe to retry: nothing reached Connect.
* ``429`` that is only a throttle (``RATE_LIMITED``) is retried after the wait it names
  (capped at 30 s): Connect did not act on it. Any other ``429`` is a limit with a reason —
  a one-time code sent to the number a moment ago, a daily cap — and is never retried.
* ``502/503/504``, read timeouts and broken connections are retried only for calls that are
  safe to repeat: reads, and the calls that carry an ``Idempotency-Key`` Connect honours
  (sending, one-time codes, email templates) — a repeat with the same key gets the first
  answer back instead of messaging anybody twice. Everything else is never repeated.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx

from ingeniouspro_connect.errors import (
    APIConnectionError,
    error_from_response,
    is_throttled,
    retry_after_seconds,
)

log = logging.getLogger("ingeniouspro_connect")

RETRY_STATUS = frozenset({502, 503, 504})
MAX_RETRY_AFTER = 30.0
CONNECT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout)
#: Errors after the request may have reached Connect: retried only when safe to repeat.
SENT_ERRORS = (
    httpx.ReadTimeout,
    httpx.WriteTimeout,
    httpx.RemoteProtocolError,
    httpx.ReadError,
    httpx.WriteError,
    httpx.PoolTimeout,
)


@dataclass(frozen=True)
class Call:
    method: str
    path: str
    params: Mapping[str, Any] | None = None
    json: Any = None
    data: Mapping[str, Any] | None = None
    files: Mapping[str, Any] | None = None
    headers: Mapping[str, str] = field(default_factory=dict)
    safe_to_repeat: bool = False


def _backoff(attempt: int) -> float:
    return float(min(8.0, 0.5 * 2**attempt) * (0.5 + random.random() / 2))  # noqa: S311


def build_request(client: httpx.Client | httpx.AsyncClient, call: Call) -> httpx.Request:
    params = {k: v for k, v in (call.params or {}).items() if v is not None}
    return client.build_request(
        call.method,
        call.path.lstrip("/"),
        params=params,
        json=call.json,
        data=call.data,
        files=call.files,
        headers=dict(call.headers),
    )


class _Policy:
    """Decides, after each outcome, whether to try again and how long to wait."""

    def __init__(self, max_retries: int, call: Call) -> None:
        self.max_retries = max_retries
        self.call = call
        self.attempt = 0

    def after_response(self, response: httpx.Response) -> float | None:
        """Seconds to wait before trying again, or None to return the response as it is."""
        if self.attempt >= self.max_retries:
            return None
        if response.status_code == 429:
            if not is_throttled(response):
                return None  # a limit with a reason: the caller decides, never a quiet retry
            wait = retry_after_seconds(response)
            return min(MAX_RETRY_AFTER, wait if wait is not None else _backoff(self.attempt))
        if response.status_code in RETRY_STATUS and self.call.safe_to_repeat:
            return _backoff(self.attempt)
        return None

    def after_unreachable(self, exc: Exception) -> float:
        if self.attempt >= self.max_retries:
            raise APIConnectionError(f"could not connect to Connect: {exc!r}") from exc
        return _backoff(self.attempt)

    def after_sent_error(self, exc: Exception) -> float:
        if not self.call.safe_to_repeat or self.attempt >= self.max_retries:
            raise APIConnectionError(
                f"{self.call.method} {self.call.path} failed after the request was sent "
                f"({type(exc).__name__}); it was not repeated"
            ) from exc
        return _backoff(self.attempt)


def _finish(response: httpx.Response) -> httpx.Response:
    if response.is_success:
        return response
    raise error_from_response(response)


def send(client: httpx.Client, max_retries: int, call: Call) -> httpx.Response:
    policy = _Policy(max_retries, call)
    while True:
        try:
            response = client.send(build_request(client, call))
        except CONNECT_ERRORS as exc:
            log.warning("Connect unreachable: %s", exc)
            wait = policy.after_unreachable(exc)
        except SENT_ERRORS as exc:
            wait = policy.after_sent_error(exc)
        else:
            maybe = policy.after_response(response)
            if maybe is None:
                return _finish(response)
            response.close()
            wait = maybe
        policy.attempt += 1
        time.sleep(wait)


async def send_async(client: httpx.AsyncClient, max_retries: int, call: Call) -> httpx.Response:
    policy = _Policy(max_retries, call)
    while True:
        try:
            response = await client.send(build_request(client, call))
        except CONNECT_ERRORS as exc:
            log.warning("Connect unreachable: %s", exc)
            wait = policy.after_unreachable(exc)
        except SENT_ERRORS as exc:
            wait = policy.after_sent_error(exc)
        else:
            maybe = policy.after_response(response)
            if maybe is None:
                return _finish(response)
            await response.aclose()
            wait = maybe
        policy.attempt += 1
        await asyncio.sleep(wait)
