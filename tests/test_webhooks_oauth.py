from __future__ import annotations

import base64
import hashlib
import hmac
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from ingeniouspro_connect import (
    WebhookVerificationError,
    challenge_answer,
    is_from_connect,
    verify_webhook,
)
from ingeniouspro_connect.oauth import OAuthApp, OAuthError, start_authorization

SECRET = "whsec_test"
NOW = 1_800_000_000


def sign(body: bytes, *secrets: str, t: int = NOW) -> str:
    """Exactly as Connect signs its webhooks."""
    message = f"{t}.".encode() + body
    return ",".join(
        [f"t={t}"]
        + ["v1=" + hmac.new(s.encode(), message, hashlib.sha256).hexdigest() for s in secrets]
    )


EVENT = json.dumps({"id": "e1", "type": "message.updated", "data": {}}).encode()


def test_a_signed_fresh_event_is_accepted() -> None:
    event = verify_webhook(EVENT, {"x-connect-signature": sign(EVENT, SECRET)}, SECRET, now=NOW + 5)
    assert event["id"] == "e1"


def test_either_signature_is_enough_while_a_new_secret_comes_in() -> None:
    assert is_from_connect(EVENT, sign(EVENT, "whsec_new", SECRET), SECRET, now=NOW)


@pytest.mark.parametrize(
    ("body", "header", "now"),
    [
        (EVENT, sign(EVENT, "another"), NOW),  # another secret
        (EVENT + b" ", sign(EVENT, SECRET), NOW),  # changed on the way
        (EVENT, sign(EVENT, SECRET), NOW + 300),  # too old
        (EVENT, "v1=abc", NOW),  # no time
        (EVENT, "", NOW),
    ],
)
def test_anything_else_is_refused(body: bytes, header: str, now: int) -> None:
    assert not is_from_connect(body, header, SECRET, now=now)
    with pytest.raises(WebhookVerificationError):
        verify_webhook(body, {"X-Connect-Signature": header}, SECRET, now=now)


def test_the_challenge_is_answered_back() -> None:
    assert challenge_answer({"type": "webhook.verify", "data": {"challenge": "abc"}}) == {
        "challenge": "abc"
    }
    assert challenge_answer({"type": "message.updated"}) is None


def test_authorization_uses_pkce() -> None:
    auth = start_authorization(
        portal_url="https://connect.example.test/app/",
        client_id="cnapp_1",
        redirect_uri="https://yourapp.example/callback",
        scopes=["email.send", "email.templates"],
    )
    parts = urlsplit(auth.url)
    query = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert parts.path == "/app/oauth/authorize"
    assert query["scope"] == "email.send email.templates"
    assert query["state"] == auth.state
    assert 43 <= len(auth.code_verifier) <= 128
    digest = hashlib.sha256(auth.code_verifier.encode()).digest()
    assert query["code_challenge"] == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert query["code_challenge_method"] == "S256"


def test_tokens_are_traded_and_refusals_read_as_rfc_6749() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        form = parse_qs(request.content.decode())
        if form["grant_type"] == ["refresh_token"]:
            return httpx.Response(
                400, json={"error": "invalid_grant", "error_description": "Used."}
            )
        return httpx.Response(
            200,
            json={
                "access_token": "cna_1",
                "token_type": "Bearer",
                "expires_in": 3600,
                "refresh_token": "cnr_1",
                "scope": "email.send",
                "account": {"public_id": "a"},
            },
        )

    app = OAuthApp(
        "cnapp_1",
        "cnas_secret",
        base_url="https://api.example.test/v1",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    tokens = app.exchange_code(
        "code", redirect_uri="https://yourapp.example/callback", code_verifier="v" * 50
    )
    assert tokens.scopes == ["email.send"]
    assert str(seen[0].url) == "https://api.example.test/v1/oauth/token"
    assert "authorization" not in seen[0].headers
    assert parse_qs(seen[0].content.decode())["client_secret"] == ["cnas_secret"]
    with pytest.raises(OAuthError) as caught:
        app.refresh("cnr_1")
    assert caught.value.error == "invalid_grant"
    assert "cnas_secret" not in repr(app)
