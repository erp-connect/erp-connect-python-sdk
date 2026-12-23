"""Sending one request: retries, error mapping and the log.

Retry rules (``max_retries`` extra attempts, exponential backoff with jitter):

* A connection that could not be made is always safe to retry: nothing reached Connect.
* ``429`` that is only a throttle (``RATE_LIMITED``) is retried after the wait it names
  (capped at 30 s): Connect did not act on it. Any other ``429`` is a limit with a reason —
  a one-time code sent to the number a moment ago, a daily cap — and is never retried.
* ``502/503/504``, read timeouts and broken connections are retried only for calls that are
  safe to repeat: reads, and the calls that carry an ``Idempotency-Key`` Connect honours
  (sending, one-time codes, email templates) — a repeat with the same key gets the first
  answer back instead of messaging anybody twice. Everything else is never repeated.

The log says what happened to a call, never what was in it: no key, header, query, body or
refusal message, since those hold phone numbers, email addresses and one-time codes.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, TypeAlias

import httpx

from ingeniouspro_connect.errors import (
    APIConnectionError,
    error_from_response,
    is_throttled,
    retry_after_seconds,
)

# Quoted: Python 3.10 cannot subscript LoggerAdapter when it runs, only when it is type-checked.
Logger: TypeAlias = "logging.Logger | logging.LoggerAdapter[Any]"

log = logging.getLogger("ingeniouspro_connect")
# A library stays silent until the application sets logging up: without this, Python prints
# warnings to stderr by itself.
log.addHandler(logging.NullHandler())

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
    """Decides, after each outcome, whether to try again and how long to wait — and logs it."""

    def __init__(self, max_retries: int, call: Call, logger: Logger) -> None:
        self.max_retries = max_retries
        self.call = call
        self.log = logger
        # A path given to ``request()`` may carry a query, and a query may hold a number.
        self.name = f"{call.method} {call.path.partition('?')[0]}"
        self.attempt = 0
        self.started = time.monotonic()

    def _retrying(self, why: str, wait: float) -> float:
        self.log.warning(
            "%s: %s; retry %d of %d in %.1f s",
            self.name,
            why,
            self.attempt + 1,
            self.max_retries,
            wait,
        )
        return wait

    def after_response(self, response: httpx.Response) -> float | None:
        """Seconds to wait before trying again, or None to return the response as it is."""
        wait = self._wait_after(response)
        if wait is not None:
            return self._retrying(str(response.status_code), wait)
        self.log.log(
            logging.DEBUG if response.is_success else logging.INFO,
            "%s: %d in %.0f ms (request %s)",
            self.name,
            response.status_code,
            (time.monotonic() - self.started) * 1000,
            response.headers.get("x-request-id", "-"),
        )
        return None

    def _wait_after(self, response: httpx.Response) -> float | None:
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
            self.log.error("%s: could not connect (%s)", self.name, type(exc).__name__)
            raise APIConnectionError(f"could not connect to Connect: {exc!r}") from exc
        why = f"could not connect ({type(exc).__name__})"
        return self._retrying(why, _backoff(self.attempt))

    def after_sent_error(self, exc: Exception) -> float:
        if not self.call.safe_to_repeat or self.attempt >= self.max_retries:
            self.log.error(
                "%s: failed after it was sent (%s); not repeated", self.name, type(exc).__name__
            )
            raise APIConnectionError(
                f"{self.call.method} {self.call.path} failed after the request was sent "
                f"({type(exc).__name__}); it was not repeated"
            ) from exc
        why = f"failed after it was sent ({type(exc).__name__})"
        return self._retrying(why, _backoff(self.attempt))


def _finish(response: httpx.Response) -> httpx.Response:
    if response.is_success:
        return response
    raise error_from_response(response)


def send(
    client: httpx.Client, max_retries: int, call: Call, logger: Logger = log
) -> httpx.Response:
    policy = _Policy(max_retries, call, logger)
    while True:
        try:
            response = client.send(build_request(client, call))
        except CONNECT_ERRORS as exc:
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


async def send_async(
    client: httpx.AsyncClient, max_retries: int, call: Call, logger: Logger = log
) -> httpx.Response:
    policy = _Policy(max_retries, call, logger)
    while True:
        try:
            response = await client.send(build_request(client, call))
        except CONNECT_ERRORS as exc:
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
