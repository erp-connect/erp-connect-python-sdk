from __future__ import annotations

import base64
from pathlib import Path

import httpx
import pytest

from ingeniouspro_connect import (
    APIConnectionError,
    Attachment,
    AuthenticationError,
    Connect,
    PermissionDeniedError,
    RateLimitError,
    Schedule,
    ServerError,
    ValidationError,
    contact,
    form,
    immediate,
)
from tests.conftest import BASE, KEY, Recorder, body, make, make_async, ok, refused

SEND = {
    "public_id": "s-1",
    "kind": "compose",
    "template_name": "Order",
    "sender_id": "SHOPIN",
    "status": "submitted",
    "recipient_count": 1,
    "submitted_count": 1,
    "delivered_count": 0,
    "failed_count": 0,
    "created_at": "2026-12-16T10:00:00Z",
    "recipients": [
        {"name": "", "mobile": "98XXXXXXXX", "text": "Hi", "parts": 1, "status": "submitted"}
    ],
    "a_field_added_later": 7,
}


def test_a_send_goes_to_the_service_with_the_key_and_an_idempotency_key() -> None:
    rec = Recorder(ok({"kind": "send", "send": SEND, "job": None}, 201))
    with make(rec) as connect:
        result = connect.service("svc-1").send(
            template_id="t-1",
            sender_id="SHOPIN",
            numbers=["98XXXXXXXX"],
            variables=[contact("first_name", default="Customer"), form("10042")],
            idempotency_key="order-10042",
        )
    request = rec.requests[0]
    assert request.method == "POST"
    assert str(request.url) == f"{BASE}/messaging/my-services/svc-1/compose"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert request.headers["idempotency-key"] == "order-10042"
    assert body(request) == {
        "sender_id": "SHOPIN",
        "template_public_id": "t-1",
        "numbers": ["98XXXXXXXX"],
        "variables": [
            {"source": "contact", "field": "first_name", "value": "Customer"},
            {"source": "form", "value": "10042"},
        ],
    }
    assert result.kind == "send"
    assert result.send is not None
    assert result.send.recipients[0].mobile == "98XXXXXXXX"
    # A field Connect adds later is kept, not dropped.
    assert result.send.model_extra == {"a_field_added_later": 7}


def test_without_its_own_key_a_send_still_carries_one() -> None:
    rec = Recorder(ok({"kind": "send", "send": SEND}, 201))
    make(rec).service("svc").send(template_id="t", sender_id="S", numbers=["1"])
    assert len(rec.requests[0].headers["idempotency-key"]) == 36


def test_a_send_takes_every_feature_as_connect_names_it(tmp_path: object) -> None:
    rec = Recorder(
        ok(
            {
                "kind": "job",
                "job": {
                    "public_id": "j",
                    "status": "scheduled",
                    "run_at": "2027-01-01T10:00:00Z",
                    "timezone": "Asia/Kolkata",
                },
            },
            201,
        )
    )
    make(rec).service("email").send(
        template_external_id="order-receipt",
        sender_id="orders@shop.example",
        emails=["a@example.org"],
        values={"order": "42"},
        cc=["b@example.org"],
        bcc=["c@example.org"],
        attachments=[
            Attachment(filename="r.pdf", content_type="application/pdf", content=b"%PDF"),
            Attachment.uploaded("f-1"),
        ],
        reply_to="help@shop.example",
        from_name="Shop",
        delivery=immediate(120),
        schedule=Schedule("2027-01-01T10:00:00", timezone="Asia/Kolkata", recurrence="monthly"),
        contact_ids=["c-1"],
        list_ids=["l-1"],
    )
    sent = body(rec.requests[0])
    assert sent["template_external_id"] == "order-receipt"
    assert sent["values"] == {"order": "42"}
    assert sent["cc"] == ["b@example.org"]
    assert sent["bcc"] == ["c@example.org"]
    assert sent["attachments"] == [
        {
            "filename": "r.pdf",
            "content_type": "application/pdf",
            "content_base64": base64.b64encode(b"%PDF").decode(),
        },
        {"file_public_id": "f-1"},
    ]
    assert sent["delivery"] == {"mode": "immediate", "max_age_seconds": 120}
    assert sent["schedule"] == {
        "run_at": "2027-01-01T10:00:00",
        "timezone": "Asia/Kolkata",
        "recurrence": "monthly",
    }
    assert sent["contact_public_ids"] == ["c-1"]
    assert sent["list_public_ids"] == ["l-1"]


def test_a_send_names_exactly_one_template() -> None:
    service = make(Recorder(ok({}))).service("svc")
    with pytest.raises(ValueError, match="exactly one"):
        service.send(sender_id="S", numbers=["1"])
    with pytest.raises(ValueError, match="exactly one"):
        service.send(sender_id="S", template_id="a", template_external_id="b")
    with pytest.raises(ValueError, match="not both"):
        service.send(sender_id="S", template_id="a", variables=[], values={})


def test_a_private_value_is_marked() -> None:
    assert form("482913", sensitive=True) == {
        "source": "form",
        "value": "482913",
        "sensitive": True,
    }


def test_a_feature_that_is_off_names_itself() -> None:
    rec = Recorder(
        refused(
            403,
            "FEATURE_DISABLED",
            "Not on.",
            [{"field": "cc", "code": "EMAIL_CC_BCC_NOT_ENABLED", "message": "…"}],
        )
    )
    with pytest.raises(PermissionDeniedError) as caught:
        make(rec).service("svc").send(template_id="t", sender_id="S", emails=["a@x"], cc=["b@x"])
    assert caught.value.code == "FEATURE_DISABLED"
    assert caught.value.detail_codes == ["EMAIL_CC_BCC_NOT_ENABLED"]
    assert caught.value.request_id == "req-err"


def test_each_refusal_is_its_own_error() -> None:
    for status, cls in ((401, AuthenticationError), (422, ValidationError), (500, ServerError)):
        with pytest.raises(cls):
            make(Recorder(refused(status, "X")), max_retries=0).get_send("s")


def test_a_send_is_retried_on_a_busy_gateway_with_the_same_key() -> None:
    rec = Recorder(httpx.Response(503), ok({"kind": "send", "send": SEND}, 201))
    make(rec).service("svc").send(template_id="t", sender_id="S", numbers=["1"])
    assert len(rec.requests) == 2
    assert rec.requests[0].headers["idempotency-key"] == rec.requests[1].headers["idempotency-key"]


def test_a_flow_start_is_never_repeated_once_sent() -> None:
    rec = Recorder(httpx.ReadTimeout("slow"))
    with pytest.raises(APIConnectionError, match="not repeated"):
        make(rec).service("wa").start_flow("f-1", number="98XXXXXXXX")
    assert len(rec.requests) == 1


def test_a_flow_start_is_retried_when_nothing_was_sent() -> None:
    rec = Recorder(httpx.ConnectError("down"), ok({"run_public_id": "r", "status": "waiting"}, 201))
    run = make(rec).service("wa").start_flow("f-1", number="98XXXXXXXX", variables={"a": 1})
    assert run.status == "waiting"
    assert body(rec.requests[1]) == {"number": "98XXXXXXXX", "variables": {"a": 1}}


def test_too_many_calls_waits_and_then_gives_up() -> None:
    rec = Recorder(
        httpx.Response(
            429,
            headers={"Retry-After": "1"},
            json={"success": False, "error": {"code": "RATE_LIMITED", "message": "Slow down."}},
        )
    )
    with pytest.raises(RateLimitError) as caught:
        make(rec, max_retries=2).get_send("s")
    assert len(rec.requests) == 3
    assert caught.value.retry_after == 1.0


def test_one_time_codes() -> None:
    rec = Recorder(
        ok(
            {
                "verification_id": "v-1",
                "mobile": "98XXXXXXXX",
                "expires_at": "2026-12-16T10:05:00Z",
                "resend_after": 30,
                "max_attempts": 5,
            },
            201,
        ),
        ok({"verified": False, "reason": "incorrect", "attempts_left": 4}),
    )
    connect = make(rec)
    sent = connect.send_otp("98XXXXXXXX", purpose="login", end_user_ip="203.0.113.9")
    check = connect.verify_otp(sent.verification_id, "123456")
    assert body(rec.requests[0]) == {
        "mobile": "98XXXXXXXX",
        "purpose": "login",
        "end_user_ip": "203.0.113.9",
    }
    assert "idempotency-key" in rec.requests[0].headers
    assert not check
    assert check.reason == "incorrect"


def test_a_list_pages_through() -> None:
    rec = Recorder(
        ok([SEND, SEND], pagination={"page": 1, "page_size": 2, "total": 3}),
        ok([SEND], pagination={"page": 2, "page_size": 2, "total": 3}),
    )
    sends = list(make(rec).service("svc").iter_sends(page_size=2))
    assert len(sends) == 3
    assert rec.requests[1].url.params["page"] == "2"


def test_an_id_cannot_reach_another_path() -> None:
    rec = Recorder(ok(SEND))
    make(rec).get_send("../my-team")
    assert rec.requests[0].url.raw_path == b"/v1/messaging/my-sends/..%2Fmy-team"


def test_any_other_call_returns_its_data_and_is_not_repeated_unless_said() -> None:
    rec = Recorder(httpx.Response(502), ok({"public_id": "c"}))
    with pytest.raises(ServerError):
        make(rec).request("POST", "/my-contacts", json={"name": "A"})
    assert len(rec.requests) == 1
    rec = Recorder(ok([{"public_id": "c"}]))
    assert make(rec).request("GET", "/my-contacts", params={"page": 1}) == [{"public_id": "c"}]


def test_the_key_is_never_sent_over_plain_http_nor_shown() -> None:
    with pytest.raises(ValueError, match="https"):
        Connect(KEY, base_url="http://api.example.test/v1")
    Connect(KEY, base_url="http://localhost:8000/v1").close()
    connect = Connect("cnk_test_secret", base_url=BASE)
    assert "secret" not in repr(connect)
    assert connect.is_test_key
    connect.close()


def test_the_key_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CONNECT_API_KEY", raising=False)
    with pytest.raises(ValueError, match="CONNECT_API_KEY"):
        Connect()
    monkeypatch.setenv("CONNECT_API_KEY", "cnk_env")
    monkeypatch.setenv("CONNECT_BASE_URL", BASE)
    connect = Connect()
    assert connect.base_url == BASE + "/"
    connect.close()


def test_email_templates_by_your_own_reference() -> None:
    rec = Recorder(
        ok(
            {
                "public_id": "t",
                "external_id": "order-receipt",
                "version": 3,
                "sending_status": "approved",
                "pending_status": "checking",
            }
        )
    )
    template = make(rec).upsert_email_template(
        "order-receipt",
        name="Order receipt",
        subject="Receipt {{order}}",
        html="<p>{{order}}</p>",
        submit=True,
        accounts=["orders@shop.example"],
    )
    request = rec.requests[0]
    assert request.method == "PUT"
    assert request.url.path == "/v1/my-email/templates/by-external-id/order-receipt"
    assert body(request)["accounts"] == ["orders@shop.example"]
    assert template.pending_status == "checking"


def test_a_file_is_uploaded_as_multipart(tmp_path: pytest.TempPathFactory) -> None:
    file = Path(str(tmp_path)) / "invoice.pdf"
    file.write_bytes(b"%PDF-1.4")
    rec = Recorder(ok({"public_id": "f-9"}, 201))
    uploaded = make(rec).upload_email_file(file)
    assert uploaded.public_id == "f-9"
    assert b'filename="invoice.pdf"' in rec.requests[0].content
    assert b"application/pdf" in rec.requests[0].content


async def test_the_async_client_does_the_same() -> None:
    rec = Recorder(
        httpx.Response(504),
        ok({"kind": "send", "send": SEND}, 201),
        ok([SEND], pagination={"page": 1, "page_size": 25, "total": 1}),
    )
    async with make_async(rec) as connect:
        service = connect.service("svc")
        result = await service.send(template_id="t", sender_id="S", numbers=["1"])
        sends = [s async for s in service.iter_sends()]
    assert result.send is not None
    assert result.send.public_id == "s-1"
    assert len(sends) == 1
    assert rec.requests[0].headers["idempotency-key"] == rec.requests[1].headers["idempotency-key"]


def test_a_code_limit_is_reported_with_its_wait_and_never_retried() -> None:
    """A one-time code sent to the number a moment ago is a rule, not a hiccup:
    repeating the call would only hit it again, or send a code nobody asked for."""
    rec = Recorder(
        refused(
            429,
            "OTP_COOLDOWN",
            "A code was just sent to this number. Wait before sending another.",
            [{"field": "retry_after", "code": "SECONDS", "message": "27"}],
        )
    )
    with pytest.raises(RateLimitError) as caught:
        make(rec, max_retries=2).send_otp("98XXXXXXXX")
    assert len(rec.requests) == 1
    assert caught.value.code == "OTP_COOLDOWN"
    assert caught.value.retry_after == 27.0


def test_a_plain_throttle_is_waited_out_as_it_says() -> None:
    rec = Recorder(
        refused(
            429, "RATE_LIMITED", "Too many requests.", [{"field": "retry_after", "message": "2"}]
        ),
        ok({"verified": True, "attempts_left": 4}),
    )
    assert make(rec).verify_otp("v-1", "123456").verified
    assert len(rec.requests) == 2


def test_a_send_says_what_did_not_arrive_and_why() -> None:
    """Connect counts what was taken and not delivered, what was never confirmed
    and what never went, apart (2026-12-18); an older answer without the first
    two still reads."""
    told = {
        **SEND,
        "recipient_count": 3,
        "submitted_count": 1,
        "undelivered_count": 1,
        "unconfirmed_count": 1,
        "failed_count": 1,
        "recipients": [
            {"mobile": "98XXXXXXX1", "status": "undelivered", "error": "Not delivered"},
            {"mobile": "98XXXXXXX2", "status": "unconfirmed"},
            {"mobile": "98XXXXXXX3", "status": "failed"},
        ],
    }
    with make(Recorder(ok(told))) as connect:
        send = connect.get_send("s-1")
    assert (send.undelivered_count, send.unconfirmed_count, send.failed_count) == (1, 1, 1)
    assert [r.status for r in send.recipients] == ["undelivered", "unconfirmed", "failed"]
    with make(Recorder(ok(SEND))) as connect:
        older = connect.get_send("s-1")
    assert (older.undelivered_count, older.unconfirmed_count) == (0, 0)
