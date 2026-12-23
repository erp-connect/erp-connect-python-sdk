"""For an **application other Connect clients connect to their accounts** ("Sign in with
Connect"): OAuth 2.0, authorization code with PKCE. Your own systems need none of this —
an API key is enough.

1. :func:`start_authorization` — the address to send the person to, and the ``state`` and
   ``code_verifier`` to keep until they come back.
2. Connect sends them back to your ``redirect_uri`` with ``code`` and your ``state`` (check
   it is yours), or ``error=access_denied`` when they cancel.
3. :meth:`OAuthApp.exchange_code` — within ten minutes, from your server.
4. The access token (``cna_…``) lasts an hour; use it as ``Connect(api_key=token)``.
   :meth:`OAuthApp.refresh` before it runs out or on a ``401`` — each refresh token works
   **once**: keep the new one it returns.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel, ConfigDict

from ingeniouspro_connect._transport import Logger, log
from ingeniouspro_connect.client import DEFAULT_BASE_URL
from ingeniouspro_connect.errors import APIConnectionError, ConnectError


class OAuthError(ConnectError):
    """The token endpoint refused: ``error`` is RFC 6749's (``invalid_grant``,
    ``invalid_client``, ``slow_down`` …)."""

    def __init__(self, status: int, error: str, description: str | None) -> None:
        self.status = status
        self.error = error
        self.description = description
        super().__init__(f"{status} {error}" + (f": {description}" if description else ""))


class Tokens(BaseModel):
    model_config = ConfigDict(extra="allow")

    access_token: str
    token_type: str = "Bearer"  # noqa: S105 - the scheme's name, not a secret
    expires_in: int
    refresh_token: str
    scope: str = ""
    #: The account that connected: ``{"public_id", "name"}``.
    account: dict[str, Any] = {}

    @property
    def scopes(self) -> list[str]:
        return self.scope.split()


@dataclass(frozen=True)
class Authorization:
    """Where to send the person, and what to keep (server-side, tied to their session)
    until they come back."""

    url: str
    state: str
    code_verifier: str


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def start_authorization(
    *,
    portal_url: str,
    client_id: str,
    redirect_uri: str,
    scopes: Iterable[str],
) -> Authorization:
    """``portal_url`` is the Connect portal's address Connect gave you with your
    ``client_id``; ``redirect_uri`` must be one registered for the application, exactly."""
    verifier = secrets.token_urlsafe(64)[:96]
    state = secrets.token_urlsafe(24)
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(scopes),
            "state": state,
            "code_challenge": _challenge(verifier),
            "code_challenge_method": "S256",
        }
    )
    return Authorization(f"{portal_url.rstrip('/')}/oauth/authorize?{query}", state, verifier)


class OAuthApp:
    """Your application's token calls. Synchronous: they happen once an hour at most."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 30.0,
        http_client: httpx.Client | None = None,
        logger: Logger | None = None,
    ) -> None:
        self.client_id = client_id
        self._secret = client_secret
        self._base = base_url.rstrip("/")
        self._http = http_client or httpx.Client(timeout=timeout)
        self._log = log if logger is None else logger

    def __repr__(self) -> str:
        return f"OAuthApp(client_id={self.client_id!r})"

    def _post(self, path: str, form: dict[str, str]) -> httpx.Response:
        body = {**form, "client_id": self.client_id, "client_secret": self._secret}
        try:
            response = self._http.post(f"{self._base}{path}", data=body)
        except httpx.HTTPError as exc:
            self._log.error("POST %s: could not reach Connect (%s)", path, type(exc).__name__)
            raise APIConnectionError(f"could not reach Connect: {exc!r}") from exc
        self._log.log(
            logging.DEBUG if response.is_success else logging.INFO,
            "POST %s: %d (request %s)",
            path,
            response.status_code,
            response.headers.get("x-request-id", "-"),
        )
        if response.is_success:
            return response
        try:
            problem = response.json()
        except ValueError:
            problem = {}
        raise OAuthError(
            response.status_code,
            str(problem.get("error") or f"http_{response.status_code}"),
            problem.get("error_description"),
        )

    def exchange_code(self, code: str, *, redirect_uri: str, code_verifier: str) -> Tokens:
        """Trade the ``code`` from the redirect for tokens. A code works once."""
        response = self._post(
            "/oauth/token",
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": code_verifier,
            },
        )
        return Tokens.model_validate(response.json())

    def refresh(self, refresh_token: str) -> Tokens:
        """A new pair. Keep the new refresh token: the old one never works again, and using
        it a minute or more later ends the connection."""
        response = self._post(
            "/oauth/token", {"grant_type": "refresh_token", "refresh_token": refresh_token}
        )
        return Tokens.model_validate(response.json())

    def revoke(self, token: str) -> None:
        """Disconnect: either token ends the connection."""
        self._post("/oauth/revoke", {"token": token})

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> OAuthApp:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
