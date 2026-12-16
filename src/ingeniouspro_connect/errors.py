"""Errors. Every refusal from Connect carries a stable ``code`` to branch on, a ``message``
written for a person, ``details`` naming each field (and, for a feature that is off, the
feature's own code), and a ``request_id`` to quote when you ask for help."""

from __future__ import annotations

from typing import Any

import httpx


class ConnectError(Exception):
    """Base class of every error this SDK raises."""


class APIConnectionError(ConnectError):
    """Connect could not be reached (after retries), or the connection broke after the
    request was sent and the call was not safe to repeat."""


class APIError(ConnectError):
    """Connect answered with an error status."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        request_id: str | None = None,
        details: list[dict[str, Any]] | None = None,
        body: Any = None,
    ) -> None:
        self.status = status
        self.code = code
        self.message = message
        self.request_id = request_id
        self.details = details or []
        self.body = body
        suffix = f" (request {request_id})" if request_id else ""
        super().__init__(f"{status} {code}: {message}{suffix}")

    @property
    def detail_codes(self) -> list[str]:
        """The ``code`` of each entry in ``details`` — where a switched-off feature
        (``SANDBOX_NOT_ENABLED``, ``EMAIL_CC_BCC_NOT_ENABLED`` …) is named."""
        return [str(d["code"]) for d in self.details if isinstance(d, dict) and d.get("code")]


class AuthenticationError(APIError):
    """401: no key, a wrong or revoked key, or an expired application token."""


class PermissionDeniedError(APIError):
    """403: the key does not hold what this call needs, or a feature is not switched on
    for the account (see :attr:`APIError.detail_codes`)."""


class NotFoundError(APIError):
    """404: nothing with that id in what the key can see."""


class ConflictError(APIError):
    """409: it conflicts with how things stand — the same ``Idempotency-Key`` still being
    worked on, or with another body; a state the record cannot move from."""


class ValidationError(APIError):
    """422: a value is not valid; ``details`` names each field."""


class RateLimitError(APIError):
    """429: too many calls; wait ``retry_after`` seconds."""

    def __init__(self, *args: Any, retry_after: float | None = None, **kwargs: Any) -> None:
        self.retry_after = retry_after
        super().__init__(*args, **kwargs)


class ServerError(APIError):
    """5xx: Connect failed; calls that are safe to repeat were already retried."""


_BY_STATUS: dict[int, type[APIError]] = {
    401: AuthenticationError,
    403: PermissionDeniedError,
    404: NotFoundError,
    409: ConflictError,
    422: ValidationError,
    429: RateLimitError,
}


def retry_after_seconds(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def error_from_response(response: httpx.Response) -> APIError:
    """The error for a refused call, read from Connect's envelope:
    ``{"success": false, "error": {"code", "message", "details"}, "meta": {"request_id"}}``."""
    body: Any
    try:
        body = response.json()
    except ValueError:
        body = response.text
    envelope: dict[str, Any] = body if isinstance(body, dict) else {}
    error = _mapping(envelope.get("error"))
    meta = _mapping(envelope.get("meta"))
    status = response.status_code
    code = str(error.get("code") or f"HTTP_{status}")
    message = str(error.get("message") or response.reason_phrase or "Request refused.")
    request_id = meta.get("request_id") or response.headers.get("x-request-id")
    details = error.get("details") if isinstance(error.get("details"), list) else None
    cls = _BY_STATUS.get(status, ServerError if status >= 500 else APIError)
    kwargs: dict[str, Any] = {"request_id": request_id, "details": details, "body": body}
    if cls is RateLimitError:
        kwargs["retry_after"] = retry_after_seconds(response)
    return cls(status, code, message, **kwargs)
