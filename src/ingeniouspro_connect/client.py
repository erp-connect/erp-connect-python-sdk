"""The clients: :class:`Connect` (synchronous) and :class:`AsyncConnect`, with the same
methods. Each call is written once, in ``_calls``; these only run them."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlsplit

import httpx

from ingeniouspro_connect import _calls
from ingeniouspro_connect._transport import Logger, log, send, send_async
from ingeniouspro_connect._version import __version__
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

DEFAULT_BASE_URL = "https://api.connect.erptools.in/v1"
ENV_KEY = "CONNECT_API_KEY"
ENV_BASE_URL = "CONNECT_BASE_URL"
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

R = TypeVar("R")


def _base_url(url: str) -> str:
    """The API's address. A key is never sent over plain HTTP, except to this machine."""
    parts = urlsplit(url)
    if parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in LOCAL_HOSTS):
        return url.rstrip("/") + "/"
    raise ValueError(f"base_url must be https:// (got {url!r})")


def _key(api_key: str | None) -> str:
    key = api_key or os.environ.get(ENV_KEY, "")
    if not key:
        raise ValueError(f"an API key is required: pass api_key or set {ENV_KEY}")
    return key


def _headers(key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
        "User-Agent": f"ingeniouspro-connect-python/{__version__}",
    }


class _Base:
    def __init__(
        self,
        api_key: str | None,
        base_url: str | None,
        max_retries: int,
        logger: Logger | None,
    ) -> None:
        self._key = _key(api_key)
        self.base_url = _base_url(base_url or os.environ.get(ENV_BASE_URL) or DEFAULT_BASE_URL)
        self.max_retries = max_retries
        self._log = log if logger is None else logger

    def __repr__(self) -> str:
        # Never the key: a repr ends up in logs.
        kind = "test key" if self._key.startswith("cnk_test_") else "key"
        return f"{type(self).__name__}(base_url={self.base_url!r}, {kind}=…)"

    @property
    def is_test_key(self) -> bool:
        """A test key (``cnk_test_…``) sends for real, but only to verified recipients."""
        return self._key.startswith("cnk_test_")


def _send_body(**kwargs: Any) -> dict[str, Any]:
    return _calls.compose_body(**kwargs)


class Connect(_Base):
    """The Connect API, synchronously.

    >>> connect = Connect(api_key="cnk_…")          # or CONNECT_API_KEY in the environment
    >>> sms = connect.service("<your SMS service id>")
    >>> result = sms.send(template_id="…", sender_id="…", numbers=["98XXXXXXXX"],
    ...                   variables=[form("10042")], idempotency_key="order-10042")

    Call from your server, never from a browser or a customer's phone. Use it as a context
    manager, or call :meth:`close`, to release its connections.

    Calls are logged to the standard ``ingeniouspro_connect`` logger, or to your own
    ``logger``: never the key, nor what a call or its answer carried.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 2,
        http_client: httpx.Client | None = None,
        logger: Logger | None = None,
    ) -> None:
        super().__init__(api_key, base_url, max_retries, logger)
        self._http = http_client or httpx.Client(timeout=timeout)
        self._http.base_url = httpx.URL(self.base_url)
        self._http.headers.update(_headers(self._key))

    def _run(self, planned: _calls.Planned[R]) -> R:
        return planned.read(send(self._http, self.max_retries, planned.call, self._log))

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Connect:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ── services ─────────────────────────────────────────

    def service(self, service_id: str) -> Service:
        """One of your messaging services — SMS, WhatsApp, email … — by its id, shown in your
        portal's Developer guide (for email, also :meth:`email_setup`)."""
        return Service(self, service_id)

    def get_send(self, send_id: str) -> Send:
        """One send and how each of its messages did."""
        return self._run(_calls.get_send(send_id))

    # ── one-time codes ───────────────────────────────────

    def send_otp(
        self,
        mobile: str,
        *,
        purpose: str | None = None,
        end_user_ip: str | None = None,
        idempotency_key: str | None = None,
    ) -> OtpSent:
        """Send a one-time code; Connect keeps and checks it — it never comes back to you.
        Pass the customer's IP as ``end_user_ip``."""
        return self._run(_calls.otp_send(mobile, purpose, end_user_ip, idempotency_key))

    def verify_otp(self, verification_id: str, code: str) -> OtpCheck:
        """Check what the customer typed. ``bool(result)`` is whether it was right."""
        return self._run(_calls.otp_verify(verification_id, code))

    # ── opt-outs ─────────────────────────────────────────

    def suppressions(
        self, *, page: int = 1, page_size: int = 25, q: str | None = None
    ) -> Page[Any]:
        """Your opt-out list (numbers that are never sent to)."""
        return self._run(_calls.suppressions(_calls.list_params(page, page_size, q, None, None)))

    def add_suppressions(
        self, numbers: Iterable[str], *, reason: str = "manual", note: str | None = None
    ) -> Any:
        """Report opt-outs: ``reason`` ``manual`` or ``stop`` (the person asked)."""
        return self._run(_calls.add_suppressions(numbers, reason, note))

    def remove_suppression(self, suppression_id: str) -> None:
        self._run(_calls.remove_suppression(suppression_id))

    # ── email ────────────────────────────────────────────

    def email_setup(self) -> EmailSetup:
        """Everything a system needs to send email, in one call."""
        return self._run(_calls.email_setup())

    def email_templates(self, *, external_id: str | None = None) -> list[EmailTemplate]:
        return self._run(_calls.email_templates(external_id))

    def upsert_email_template(
        self,
        external_id: str,
        *,
        name: str,
        subject: str,
        html: str,
        text: str | None = None,
        category: str = "transactional",
        project: str | None = None,
        submit: bool = False,
        accounts: Sequence[str] | None = None,
        idempotency_key: str | None = None,
        **extra: Any,
    ) -> EmailTemplate:
        """Make or change one of your email templates by your own reference (the account's
        ``template_api``), and submit it too with ``submit=True``. An approved template
        keeps sending while its next version is checked."""
        body = _template_body(
            name=name,
            subject=subject,
            html=html,
            text=text,
            category=category,
            project=project,
            submit=submit,
            accounts=accounts,
        )
        body.update(extra)
        return self._run(_calls.upsert_email_template(external_id, body, idempotency_key))

    def submit_email_template(
        self,
        template_id: str,
        *,
        accounts: Sequence[str] | None = None,
        idempotency_key: str | None = None,
    ) -> EmailTemplate:
        return self._run(_calls.submit_email_template(template_id, accounts, idempotency_key))

    def upload_email_file(
        self, path: str | Path, *, content_type: str | None = None
    ) -> UploadedFile:
        """Upload a file to send with emails (the account's ``attachments``); name it in a
        send as ``Attachment.uploaded(file.public_id)``."""
        a = Attachment.from_path(path, content_type)
        return self._run(
            _calls.upload_email_file(a.filename or "file", a.content or b"", a.content_type or "")
        )

    # ── everything else ──────────────────────────────────

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json: Any = None,
        idempotency_key: str | None = None,
        repeatable: bool = False,
    ) -> Any:
        """Any other call in the reference, by its path relative to the base address
        (``"/my-contacts"``). Returns the response's ``data``. A ``GET`` is retried on a
        broken connection; anything else only with ``repeatable=True`` — say so only for a
        call whose route honours ``Idempotency-Key``."""
        return self._run(
            _calls.raw(
                method,
                path,
                params=params,
                json_body=json,
                idempotency_key=idempotency_key,
                repeatable=repeatable,
            )
        )


def _template_body(
    *,
    name: str,
    subject: str,
    html: str,
    text: str | None,
    category: str,
    project: str | None,
    submit: bool,
    accounts: Sequence[str] | None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": name,
        "subject": subject,
        "html": html,
        "category": category,
        "submit": submit,
    }
    if text is not None:
        body["text"] = text
    if project is not None:
        body["project"] = project
    if accounts is not None:
        body["accounts"] = list(accounts)
    return body


_SEND_DOC = """Send now, or later with ``schedule``.

    The message is a template — ``template_id``, or on email ``template_external_id`` — with
    what fills each slot: ``variables`` in slot order (:func:`form`, :func:`contact`) or, on
    email, ``values`` by name. It goes to ``numbers`` / ``emails`` and to your contacts
    (``contact_ids``) and lists (``list_ids``).

    Give every send an ``idempotency_key`` of your own, such as your order number: a retry
    with the same key returns the first send instead of messaging everybody again. Without
    one the SDK makes one per call, so its own retries are still safe.

    Features your account manager switches on: ``delivery=immediate()``, ``cc``/``bcc``,
    ``attachments``, ``reply_to``/``from_name``, ``form(..., sensitive=True)``. Check
    :meth:`options` ``.capabilities`` first; one that is off raises
    :class:`PermissionDeniedError` naming it in ``detail_codes``."""


class Service:
    """One messaging service of yours (synchronous)."""

    def __init__(self, connect: Connect, service_id: str) -> None:
        self._connect = connect
        self.id = service_id

    def __repr__(self) -> str:
        return f"Service({self.id!r})"

    def send(
        self,
        *,
        sender_id: str,
        template_id: str | None = None,
        template_external_id: str | None = None,
        variables: Sequence[Mapping[str, Any]] | None = None,
        values: Mapping[str, str] | None = None,
        numbers: Iterable[str] | None = None,
        emails: Iterable[str] | None = None,
        contact_ids: Iterable[str] | None = None,
        list_ids: Iterable[str] | None = None,
        schedule: Schedule | Mapping[str, Any] | None = None,
        delivery: Mapping[str, Any] | None = None,
        cc: Iterable[str] | None = None,
        bcc: Iterable[str] | None = None,
        attachments: Iterable[Attachment] | None = None,
        reply_to: str | None = None,
        from_name: str | None = None,
        sms_type: str | None = None,
        encoding: str | None = None,
        idempotency_key: str | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> SendResult:
        body = _send_body(**_kw(locals()))
        return self._connect._run(_calls.send(self.id, body, idempotency_key))

    send.__doc__ = _SEND_DOC

    def preview(
        self,
        *,
        sender_id: str,
        template_id: str | None = None,
        template_external_id: str | None = None,
        variables: Sequence[Mapping[str, Any]] | None = None,
        values: Mapping[str, str] | None = None,
        numbers: Iterable[str] | None = None,
        emails: Iterable[str] | None = None,
        contact_ids: Iterable[str] | None = None,
        list_ids: Iterable[str] | None = None,
        schedule: Schedule | Mapping[str, Any] | None = None,
        delivery: Mapping[str, Any] | None = None,
        cc: Iterable[str] | None = None,
        bcc: Iterable[str] | None = None,
        attachments: Iterable[Attachment] | None = None,
        reply_to: str | None = None,
        from_name: str | None = None,
        sms_type: str | None = None,
        encoding: str | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> Preview:
        """The same arguments as :meth:`send`: who it would reach, who it would skip and
        why, and what it would say. Nothing is sent."""
        return self._connect._run(_calls.preview(self.id, _send_body(**_kw(locals()))))

    def options(self) -> SendOptions:
        """What a send here takes, and ``capabilities``: what your account can use now."""
        return self._connect._run(_calls.send_options(self.id))

    def templates(self) -> list[Template]:
        return self._connect._run(_calls.templates(self.id))

    def senders(self) -> Any:
        return self._connect._run(_calls.senders(self.id))

    def sends(
        self,
        *,
        page: int = 1,
        page_size: int = 25,
        q: str | None = None,
        sort: str | None = None,
        filters: Mapping[str, Any] | None = None,
    ) -> Page[Send]:
        """Your sends on this service, newest first."""
        params = _calls.list_params(page, page_size, q, sort, filters)
        return self._connect._run(_calls.sends(self.id, params))

    def iter_sends(self, *, page_size: int = 100, q: str | None = None) -> Iterator[Send]:
        """Every send, page after page."""
        page = 1
        while True:
            batch = self.sends(page=page, page_size=page_size, q=q)
            yield from batch
            if not batch.has_more:
                return
            page += 1

    def start_flow(
        self,
        flow_id: str,
        *,
        number: str,
        variables: Mapping[str, Any] | None = None,
        sender_id: str | None = None,
    ) -> FlowRun:
        """Start one of your WhatsApp automation flows for a customer, with values the flow
        reads as variables. The flow must be on."""
        return self._connect._run(_calls.start_flow(self.id, flow_id, number, variables, sender_id))


_SEND_FIELDS = frozenset(
    {
        "sender_id",
        "template_id",
        "template_external_id",
        "variables",
        "values",
        "numbers",
        "emails",
        "contact_ids",
        "list_ids",
        "schedule",
        "delivery",
        "cc",
        "bcc",
        "attachments",
        "reply_to",
        "from_name",
        "sms_type",
        "encoding",
        "extra",
    }
)


def _kw(scope: Mapping[str, Any]) -> dict[str, Any]:
    """A send method's own arguments, as ``compose_body`` takes them."""
    return {k: scope.get(k) for k in _SEND_FIELDS}


# ── asynchronous ────────────────────────────────────────────


class AsyncConnect(_Base):
    """The Connect API for ``asyncio`` — the same methods as :class:`Connect`, awaited."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 2,
        http_client: httpx.AsyncClient | None = None,
        logger: Logger | None = None,
    ) -> None:
        super().__init__(api_key, base_url, max_retries, logger)
        self._http = http_client or httpx.AsyncClient(timeout=timeout)
        self._http.base_url = httpx.URL(self.base_url)
        self._http.headers.update(_headers(self._key))

    async def _run(self, planned: _calls.Planned[R]) -> R:
        return planned.read(await send_async(self._http, self.max_retries, planned.call, self._log))

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> AsyncConnect:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    def service(self, service_id: str) -> AsyncService:
        return AsyncService(self, service_id)

    async def get_send(self, send_id: str) -> Send:
        return await self._run(_calls.get_send(send_id))

    async def send_otp(
        self,
        mobile: str,
        *,
        purpose: str | None = None,
        end_user_ip: str | None = None,
        idempotency_key: str | None = None,
    ) -> OtpSent:
        return await self._run(_calls.otp_send(mobile, purpose, end_user_ip, idempotency_key))

    async def verify_otp(self, verification_id: str, code: str) -> OtpCheck:
        return await self._run(_calls.otp_verify(verification_id, code))

    async def suppressions(
        self, *, page: int = 1, page_size: int = 25, q: str | None = None
    ) -> Page[Any]:
        params = _calls.list_params(page, page_size, q, None, None)
        return await self._run(_calls.suppressions(params))

    async def add_suppressions(
        self, numbers: Iterable[str], *, reason: str = "manual", note: str | None = None
    ) -> Any:
        return await self._run(_calls.add_suppressions(numbers, reason, note))

    async def remove_suppression(self, suppression_id: str) -> None:
        await self._run(_calls.remove_suppression(suppression_id))

    async def email_setup(self) -> EmailSetup:
        return await self._run(_calls.email_setup())

    async def email_templates(self, *, external_id: str | None = None) -> list[EmailTemplate]:
        return await self._run(_calls.email_templates(external_id))

    async def upsert_email_template(
        self,
        external_id: str,
        *,
        name: str,
        subject: str,
        html: str,
        text: str | None = None,
        category: str = "transactional",
        project: str | None = None,
        submit: bool = False,
        accounts: Sequence[str] | None = None,
        idempotency_key: str | None = None,
        **extra: Any,
    ) -> EmailTemplate:
        body = _template_body(
            name=name,
            subject=subject,
            html=html,
            text=text,
            category=category,
            project=project,
            submit=submit,
            accounts=accounts,
        )
        body.update(extra)
        return await self._run(_calls.upsert_email_template(external_id, body, idempotency_key))

    async def submit_email_template(
        self,
        template_id: str,
        *,
        accounts: Sequence[str] | None = None,
        idempotency_key: str | None = None,
    ) -> EmailTemplate:
        return await self._run(_calls.submit_email_template(template_id, accounts, idempotency_key))

    async def upload_email_file(
        self, path: str | Path, *, content_type: str | None = None
    ) -> UploadedFile:
        a = Attachment.from_path(path, content_type)
        return await self._run(
            _calls.upload_email_file(a.filename or "file", a.content or b"", a.content_type or "")
        )

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json: Any = None,
        idempotency_key: str | None = None,
        repeatable: bool = False,
    ) -> Any:
        return await self._run(
            _calls.raw(
                method,
                path,
                params=params,
                json_body=json,
                idempotency_key=idempotency_key,
                repeatable=repeatable,
            )
        )


class AsyncService:
    """One messaging service of yours (``asyncio``)."""

    def __init__(self, connect: AsyncConnect, service_id: str) -> None:
        self._connect = connect
        self.id = service_id

    def __repr__(self) -> str:
        return f"AsyncService({self.id!r})"

    async def send(
        self,
        *,
        sender_id: str,
        template_id: str | None = None,
        template_external_id: str | None = None,
        variables: Sequence[Mapping[str, Any]] | None = None,
        values: Mapping[str, str] | None = None,
        numbers: Iterable[str] | None = None,
        emails: Iterable[str] | None = None,
        contact_ids: Iterable[str] | None = None,
        list_ids: Iterable[str] | None = None,
        schedule: Schedule | Mapping[str, Any] | None = None,
        delivery: Mapping[str, Any] | None = None,
        cc: Iterable[str] | None = None,
        bcc: Iterable[str] | None = None,
        attachments: Iterable[Attachment] | None = None,
        reply_to: str | None = None,
        from_name: str | None = None,
        sms_type: str | None = None,
        encoding: str | None = None,
        idempotency_key: str | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> SendResult:
        body = _send_body(**_kw(locals()))
        return await self._connect._run(_calls.send(self.id, body, idempotency_key))

    send.__doc__ = _SEND_DOC

    async def preview(
        self,
        *,
        sender_id: str,
        template_id: str | None = None,
        template_external_id: str | None = None,
        variables: Sequence[Mapping[str, Any]] | None = None,
        values: Mapping[str, str] | None = None,
        numbers: Iterable[str] | None = None,
        emails: Iterable[str] | None = None,
        contact_ids: Iterable[str] | None = None,
        list_ids: Iterable[str] | None = None,
        schedule: Schedule | Mapping[str, Any] | None = None,
        delivery: Mapping[str, Any] | None = None,
        cc: Iterable[str] | None = None,
        bcc: Iterable[str] | None = None,
        attachments: Iterable[Attachment] | None = None,
        reply_to: str | None = None,
        from_name: str | None = None,
        sms_type: str | None = None,
        encoding: str | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> Preview:
        return await self._connect._run(_calls.preview(self.id, _send_body(**_kw(locals()))))

    async def options(self) -> SendOptions:
        return await self._connect._run(_calls.send_options(self.id))

    async def templates(self) -> list[Template]:
        return await self._connect._run(_calls.templates(self.id))

    async def senders(self) -> Any:
        return await self._connect._run(_calls.senders(self.id))

    async def sends(
        self,
        *,
        page: int = 1,
        page_size: int = 25,
        q: str | None = None,
        sort: str | None = None,
        filters: Mapping[str, Any] | None = None,
    ) -> Page[Send]:
        params = _calls.list_params(page, page_size, q, sort, filters)
        return await self._connect._run(_calls.sends(self.id, params))

    async def iter_sends(
        self, *, page_size: int = 100, q: str | None = None
    ) -> AsyncIterator[Send]:
        page = 1
        while True:
            batch = await self.sends(page=page, page_size=page_size, q=q)
            for item in batch:
                yield item
            if not batch.has_more:
                return
            page += 1

    async def start_flow(
        self,
        flow_id: str,
        *,
        number: str,
        variables: Mapping[str, Any] | None = None,
        sender_id: str | None = None,
    ) -> FlowRun:
        return await self._connect._run(
            _calls.start_flow(self.id, flow_id, number, variables, sender_id)
        )
