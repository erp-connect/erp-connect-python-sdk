"""Every call the clients make, written once: what to send (:class:`Call`) and how to read
the answer. :class:`~ingeniouspro_connect.Connect` and
:class:`~ingeniouspro_connect.AsyncConnect` only run them, so the two cannot drift."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Generic, TypeVar
from urllib.parse import quote

import httpx
from pydantic import BaseModel, TypeAdapter

from ingeniouspro_connect._transport import Call
from ingeniouspro_connect.models import (
    Attachment,
    EmailSetup,
    EmailTemplate,
    FlowRun,
    OtpCheck,
    OtpSent,
    Page,
    Preview,
    Schedule,
    Send,
    SendOptions,
    SendResult,
    Template,
    UploadedFile,
)

R = TypeVar("R")
M = TypeVar("M", bound=BaseModel)


@dataclass(frozen=True)
class Planned(Generic[R]):
    call: Call
    read: Callable[[httpx.Response], R]


def seg(value: str) -> str:
    """One path segment, so an id can never reach another path."""
    if not value:
        raise ValueError("an id is required")
    return quote(str(value), safe="")


def data_of(response: httpx.Response) -> Any:
    if response.status_code == 204 or not response.content:
        return None
    body = response.json()
    return body.get("data") if isinstance(body, dict) and "data" in body else body


def _model(model: type[M]) -> Callable[[httpx.Response], M]:
    return lambda response: model.model_validate(data_of(response))


def _models(model: type[M]) -> Callable[[httpx.Response], list[M]]:
    adapter = TypeAdapter(list[model])  # type: ignore[valid-type]
    return lambda response: adapter.validate_python(data_of(response) or [])


def _page(model: type[M]) -> Callable[[httpx.Response], Page[M]]:
    adapter = TypeAdapter(list[model])  # type: ignore[valid-type]

    def read(response: httpx.Response) -> Page[M]:
        body = response.json()
        pagination = (body.get("meta") or {}).get("pagination") or {}
        items = adapter.validate_python(body.get("data") or [])
        return Page(
            items=items,
            page=int(pagination.get("page", 1)),
            page_size=int(pagination.get("page_size", len(items))),
            total=int(pagination.get("total", len(items))),
        )

    return read


def _nothing(response: httpx.Response) -> None:
    return None


def _idem(key: str | None) -> dict[str, str]:
    """An ``Idempotency-Key`` on every call Connect honours it for: the caller's own (one
    per intent, such as an order number) or a fresh one — which still makes the SDK's own
    retries of this call safe."""
    return {"Idempotency-Key": key or str(uuid.uuid4())}


def list_params(
    page: int, page_size: int, q: str | None, sort: str | None, filters: Mapping[str, Any] | None
) -> dict[str, Any]:
    return {
        "page": page,
        "page_size": page_size,
        "q": q,
        "sort": sort,
        "filters": json.dumps(filters) if filters else None,
    }


# ── sending on a service ────────────────────────────────────


def _service(service_id: str) -> str:
    return f"/messaging/my-services/{seg(service_id)}"


def compose_body(
    *,
    sender_id: str,
    template_id: str | None,
    template_external_id: str | None,
    variables: Sequence[Mapping[str, Any]] | None,
    values: Mapping[str, str] | None,
    numbers: Iterable[str] | None,
    emails: Iterable[str] | None,
    contact_ids: Iterable[str] | None,
    list_ids: Iterable[str] | None,
    schedule: Schedule | Mapping[str, Any] | None,
    delivery: Mapping[str, Any] | None,
    cc: Iterable[str] | None,
    bcc: Iterable[str] | None,
    attachments: Iterable[Attachment] | None,
    reply_to: str | None,
    from_name: str | None,
    sms_type: str | None,
    encoding: str | None,
    extra: Mapping[str, Any] | None,
) -> dict[str, Any]:
    if bool(template_id) == bool(template_external_id):
        raise ValueError("give exactly one of template_id or template_external_id")
    if variables is not None and values is not None:
        raise ValueError("give variables (in slot order) or values (by name), not both")
    body: dict[str, Any] = {"sender_id": sender_id}
    optional: dict[str, Any] = {
        "template_public_id": template_id,
        "template_external_id": template_external_id,
        "variables": list(variables) if variables is not None else None,
        "values": dict(values) if values is not None else None,
        "numbers": list(numbers) if numbers is not None else None,
        "emails": list(emails) if emails is not None else None,
        "contact_public_ids": list(contact_ids) if contact_ids is not None else None,
        "list_public_ids": list(list_ids) if list_ids is not None else None,
        "schedule": schedule.to_json() if isinstance(schedule, Schedule) else schedule,
        "delivery": dict(delivery) if delivery is not None else None,
        "cc": list(cc) if cc is not None else None,
        "bcc": list(bcc) if bcc is not None else None,
        "attachments": [a.to_json() for a in attachments] if attachments is not None else None,
        "reply_to": reply_to,
        "from_name": from_name,
        "sms_type": sms_type,
        "encoding": encoding,
    }
    body.update({k: v for k, v in optional.items() if v is not None})
    body.update(extra or {})
    return body


def send(service_id: str, body: dict[str, Any], idempotency_key: str | None) -> Planned[SendResult]:
    return Planned(
        Call(
            "POST",
            f"{_service(service_id)}/compose",
            json=body,
            headers=_idem(idempotency_key),
            safe_to_repeat=True,
        ),
        _model(SendResult),
    )


def preview(service_id: str, body: dict[str, Any]) -> Planned[Preview]:
    # A preview sends nothing, so it is safe to repeat.
    return Planned(
        Call("POST", f"{_service(service_id)}/compose/preview", json=body, safe_to_repeat=True),
        _model(Preview),
    )


def send_options(service_id: str) -> Planned[SendOptions]:
    return Planned(
        Call("GET", f"{_service(service_id)}/compose/options", safe_to_repeat=True),
        _model(SendOptions),
    )


def templates(service_id: str) -> Planned[list[Template]]:
    return Planned(
        Call("GET", f"{_service(service_id)}/templates", safe_to_repeat=True), _models(Template)
    )


def senders(service_id: str) -> Planned[Any]:
    return Planned(Call("GET", f"{_service(service_id)}/senders", safe_to_repeat=True), data_of)


def sends(service_id: str, params: dict[str, Any]) -> Planned[Page[Send]]:
    return Planned(
        Call("GET", f"{_service(service_id)}/sends", params=params, safe_to_repeat=True),
        _page(Send),
    )


def get_send(send_id: str) -> Planned[Send]:
    return Planned(
        Call("GET", f"/messaging/my-sends/{seg(send_id)}", safe_to_repeat=True), _model(Send)
    )


def start_flow(
    service_id: str,
    flow_id: str,
    number: str,
    variables: Mapping[str, Any] | None,
    sender_id: str | None,
) -> Planned[FlowRun]:
    body: dict[str, Any] = {"number": number, "variables": dict(variables or {})}
    if sender_id:
        body["sender_id"] = sender_id
    # Not repeated on a broken connection: a flow start carries no Idempotency-Key.
    return Planned(
        Call("POST", f"{_service(service_id)}/flows/{seg(flow_id)}/start", json=body),
        _model(FlowRun),
    )


# ── one-time codes ──────────────────────────────────────────


def otp_send(
    mobile: str, purpose: str | None, end_user_ip: str | None, idempotency_key: str | None
) -> Planned[OtpSent]:
    body = {"mobile": mobile, "purpose": purpose, "end_user_ip": end_user_ip}
    return Planned(
        Call(
            "POST",
            "/otp/send",
            json={k: v for k, v in body.items() if v is not None},
            headers=_idem(idempotency_key),
            safe_to_repeat=True,
        ),
        _model(OtpSent),
    )


def otp_verify(verification_id: str, code: str) -> Planned[OtpCheck]:
    # Not repeated after it was sent: a second check of the same code is an attempt of its own.
    return Planned(
        Call("POST", "/otp/verify", json={"verification_id": verification_id, "code": code}),
        _model(OtpCheck),
    )


# ── opt-outs ────────────────────────────────────────────────


def suppressions(params: dict[str, Any]) -> Planned[Page[Any]]:
    return Planned(
        Call("GET", "/messaging/my-suppressions", params=params, safe_to_repeat=True),
        _page(_Row),
    )


def add_suppressions(numbers: Iterable[str], reason: str, note: str | None) -> Planned[Any]:
    body: dict[str, Any] = {"numbers": list(numbers), "reason": reason}
    if note:
        body["note"] = note
    return Planned(Call("POST", "/messaging/my-suppressions", json=body), data_of)


def remove_suppression(suppression_id: str) -> Planned[None]:
    return Planned(
        # Not repeated after it was sent: a second DELETE of a removed entry answers 404.
        Call("DELETE", f"/messaging/my-suppressions/{seg(suppression_id)}"),
        _nothing,
    )


class _Row(BaseModel):
    """A row of a list the SDK does not type yet: every field kept."""

    model_config = {"extra": "allow"}


# ── email ───────────────────────────────────────────────────


def email_setup() -> Planned[EmailSetup]:
    return Planned(Call("GET", "/my-email/integration", safe_to_repeat=True), _model(EmailSetup))


def email_templates(external_id: str | None) -> Planned[list[EmailTemplate]]:
    return Planned(
        Call(
            "GET",
            "/my-email/templates",
            params={"external_id": external_id},
            safe_to_repeat=True,
        ),
        _list_or_page_items(EmailTemplate),
    )


def _list_or_page_items(model: type[M]) -> Callable[[httpx.Response], list[M]]:
    adapter = TypeAdapter(list[model])  # type: ignore[valid-type]

    def read(response: httpx.Response) -> list[M]:
        data = data_of(response) or []
        return adapter.validate_python(data.get("items", []) if isinstance(data, dict) else data)

    return read


def upsert_email_template(
    external_id: str, body: dict[str, Any], idempotency_key: str | None
) -> Planned[EmailTemplate]:
    return Planned(
        Call(
            "PUT",
            f"/my-email/templates/by-external-id/{seg(external_id)}",
            json=body,
            headers=_idem(idempotency_key),
            safe_to_repeat=True,
        ),
        _model(EmailTemplate),
    )


def submit_email_template(
    template_id: str, accounts: Iterable[str] | None, idempotency_key: str | None
) -> Planned[EmailTemplate]:
    body = {"accounts": list(accounts)} if accounts is not None else {}
    return Planned(
        Call(
            "POST",
            f"/my-email/templates/{seg(template_id)}/submit",
            json=body,
            headers=_idem(idempotency_key),
            safe_to_repeat=True,
        ),
        _model(EmailTemplate),
    )


def upload_email_file(filename: str, content: bytes, content_type: str) -> Planned[UploadedFile]:
    return Planned(
        Call("POST", "/my-email/files", files={"file": (filename, content, content_type)}),
        _model(UploadedFile),
    )


# ── anything else ───────────────────────────────────────────


def raw(
    method: str,
    path: str,
    *,
    params: Mapping[str, Any] | None,
    json_body: Any,
    idempotency_key: str | None,
    repeatable: bool,
) -> Planned[Any]:
    method = method.upper()
    headers = {"Idempotency-Key": idempotency_key} if idempotency_key else {}
    return Planned(
        Call(
            method,
            path,
            params=params,
            json=json_body,
            headers=headers,
            # A read is safe to repeat; anything else only when the caller says so — a call
            # whose route honours its Idempotency-Key, say.
            safe_to_repeat=method == "GET" or repeatable,
        ),
        data_of,
    )
