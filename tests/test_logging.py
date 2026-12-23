from __future__ import annotations

import logging
import subprocess
import sys

import httpx
import pytest

from ingeniouspro_connect import APIConnectionError, NotFoundError, ValidationError
from ingeniouspro_connect.oauth import OAuthApp, OAuthError
from tests.conftest import KEY, Recorder, make, make_async, ok, refused

NAME = "ingeniouspro_connect"


def lines(caplog: pytest.LogCaptureFixture, name: str = NAME) -> list[tuple[int, str]]:
    return [(r.levelno, r.getMessage()) for r in caplog.records if r.name == name]


def test_a_call_that_worked_is_one_debug_line(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger=NAME)
    answer = ok({"verification_id": "v", "expires_in": 300})
    answer.headers["x-request-id"] = "req-1"
    make(Recorder(answer)).request("GET", "/my-contacts")
    [(level, text)] = lines(caplog)
    assert level == logging.DEBUG
    assert text.startswith("GET /my-contacts: 200 in ")
    assert text.endswith(" ms (request req-1)")


def test_a_refusal_is_info_since_the_error_raised_tells_the_rest(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger=NAME)
    with pytest.raises(NotFoundError):
        make(Recorder(refused(404, "NOT_FOUND"))).get_send("s-1")
    [(level, text)] = lines(caplog)
    assert level == logging.INFO
    assert "/messaging/my-sends/s-1: 404" in text


def test_each_retry_is_a_warning_with_its_reason(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger=NAME)
    rec = Recorder(refused(503, "DOWN"), httpx.ReadTimeout("slow"), ok({}))
    make(rec).request("GET", "/x")
    logged = lines(caplog)
    assert [level for level, _ in logged] == [logging.WARNING, logging.WARNING, logging.DEBUG]
    assert "503; retry 1 of 2" in logged[0][1]
    assert "(ReadTimeout); retry 2 of 2" in logged[1][1]


@pytest.mark.parametrize("error", [httpx.ConnectError("no"), httpx.ReadTimeout("slow")])
def test_giving_up_is_an_error(caplog: pytest.LogCaptureFixture, error: Exception) -> None:
    caplog.set_level(logging.DEBUG, logger=NAME)
    with pytest.raises(APIConnectionError):
        make(Recorder(error), max_retries=0).request("POST", "/x")
    [(level, text)] = lines(caplog)
    assert level == logging.ERROR
    assert type(error).__name__ in text


def test_nothing_a_call_carries_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger=NAME)
    rec = Recorder(refused(422, "INVALID", "9800000001 is not valid"))
    connect = make(rec)
    with pytest.raises(ValidationError):
        connect.send_otp("9800000001", end_user_ip="203.0.113.7", idempotency_key="order-77")
    with pytest.raises(ValidationError):
        connect.verify_otp("ver-1", "482913")
    with pytest.raises(ValidationError):
        connect.request("GET", "/my-contacts?q=9800000001", params={"email": "a@example.org"})
    assert len(lines(caplog)) == 3
    text = "\n".join(t for _, t in lines(caplog))
    for private in (KEY, "9800000001", "203.0.113.7", "order-77", "482913", "a@example.org"):
        assert private not in text


async def test_a_logger_of_your_own_is_used_instead(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    mine = logging.getLogger("shop.connect")
    make(Recorder(ok({})), logger=mine).request("GET", "/x")
    await make_async(Recorder(ok({})), logger=mine).request("GET", "/x")
    assert len(lines(caplog, "shop.connect")) == 2
    assert lines(caplog) == []


def test_token_calls_are_logged_without_their_secrets(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger=NAME)
    answer = httpx.Response(400, json={"error": "invalid_grant"})
    app = OAuthApp(
        "cnapp_1",
        "cnas_secret",
        http_client=httpx.Client(transport=httpx.MockTransport(Recorder(answer))),
    )
    with pytest.raises(OAuthError):
        app.refresh("cnr_1")
    assert lines(caplog) == [(logging.INFO, "POST /oauth/token: 400 (request -)")]


def test_nothing_is_printed_until_logging_is_set_up() -> None:
    # In a fresh interpreter: pytest's own handlers would hide Python's stderr fallback.
    code = f"import logging, {NAME}; logging.getLogger({NAME!r}).error('x')"
    run = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert run.stderr == ""
