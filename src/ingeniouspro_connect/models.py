"""What the SDK returns, and the small helpers that build what a send takes.

Every model keeps fields it does not name (``extra="allow"``): Connect adds fields without
notice, and an SDK that dropped them would hide what your account can already see. Read an
unnamed one as ``model.model_extra["field"]`` or ``model.model_dump()``.
"""

from __future__ import annotations

import base64
import mimetypes
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class Model(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


@dataclass(frozen=True)
class Page(Generic[T]):
    """One page of a list, with what a pager needs. Iterate it for its items."""

    items: list[T]
    page: int
    page_size: int
    total: int

    @property
    def has_more(self) -> bool:
        return self.page * self.page_size < self.total

    def __iter__(self) -> Iterator[T]:
        return iter(self.items)

    def __len__(self) -> int:
        return len(self.items)


# ── sending ─────────────────────────────────────────────────


class Recipient(Model):
    name: str = ""
    mobile: str = ""
    email: str | None = None
    #: ``to``, ``cc`` or ``bcc`` on one email sent with copies; ``None`` otherwise.
    role: str | None = None
    text: str = ""
    parts: int = 0
    #: ``queued`` (not handed over yet), ``submitted`` (taken, no report yet),
    #: ``delivered``, ``undelivered`` (taken, and reported not to have arrived),
    #: ``unconfirmed`` (handed over and never confirmed — it may or may not have
    #: gone; do not send it again blindly), ``failed`` (never handed over) or
    #: ``expired``.
    status: str
    error: str | None = None
    status_at: datetime | None = None


class Send(Model):
    """A send: one template (or email) to everybody it named, and how each message did."""

    public_id: str
    kind: str = "template"
    template_name: str = ""
    sender_id: str = ""
    status: str
    recipient_count: int = 0
    submitted_count: int = 0
    delivered_count: int = 0
    #: Taken, and reported not to have arrived.
    undelivered_count: int = 0
    #: Handed over and never confirmed: they may or may not have gone.
    unconfirmed_count: int = 0
    #: Never handed over.
    failed_count: int = 0
    created_at: datetime | None = None
    #: One plain sentence about this send, when there is one — e.g. why it is queued.
    notice: str | None = None
    #: Sent with a test key, to verified recipients only.
    sandbox: bool = False
    #: An immediate send's deadline; a message not taken by then is ``expired``.
    expires_at: datetime | None = None
    #: Each recipient — present on a single send, not in a list of sends.
    recipients: list[Recipient] = Field(default_factory=list)


class ScheduledSend(Model):
    """A send that waits for its time — or repeats."""

    public_id: str
    status: str
    run_at: datetime
    timezone: str
    recurrence: str | None = None
    template_name: str = ""
    sender_id: str = ""


class SendResult(Model):
    """What a send call returns: the send itself, or — with a schedule — the scheduled send."""

    kind: Literal["send", "job"]
    send: Send | None = None
    job: ScheduledSend | None = None


class Preview(Model):
    """Who a send would reach, who it would skip and why, and what it would say."""


class Template(Model):
    public_id: str
    name: str = ""


class SendOptions(Model):
    """What a send on a service takes, and ``capabilities``: what your account can use there
    right now (``immediate_delivery``, ``email_cc_bcc``, ``sensitive_variables``,
    ``sandbox``, ``template_api`` …)."""

    capabilities: dict[str, bool] = Field(default_factory=dict)


# ── one-time codes ──────────────────────────────────────────


class OtpSent(Model):
    verification_id: str
    mobile: str = ""
    expires_at: datetime
    #: Seconds before another code to this number is accepted.
    resend_after: int = 0
    max_attempts: int = 0


class OtpCheck(Model):
    verified: bool
    #: Why not: ``incorrect``, ``expired``, ``too_many_attempts``, ``already_used`` or
    #: ``replaced`` (a newer code went to the number).
    reason: str | None = None
    attempts_left: int = 0

    def __bool__(self) -> bool:
        return self.verified


# ── flows, email ────────────────────────────────────────────


class FlowRun(Model):
    run_public_id: str
    conversation_public_id: str | None = None
    status: str
    error: str | None = None


class EmailTemplate(Model):
    public_id: str
    external_id: str | None = None
    name: str = ""
    version: int | None = None
    #: ``checking``, ``approved`` or ``changes_needed``.
    sending_status: str | None = None
    pending_version: int | None = None
    pending_status: str | None = None


class EmailSetup(Model):
    """Everything a system needs to send email: the service, whether sending is ready, the
    addresses it may send from, what the account can use and what the credential holds."""

    channel_public_id: str
    sending: str
    notice: str | None = None
    default_sender: str | None = None
    capabilities: dict[str, bool] = Field(default_factory=dict)


class UploadedFile(Model):
    public_id: str


# ── what a send takes ───────────────────────────────────────


def form(value: str, *, sensitive: bool = False, save: bool = False) -> dict[str, Any]:
    """A template slot filled with one value, the same for everybody.

    ``sensitive=True`` (with the account's ``sensitive_variables``) masks it everywhere it is
    read back afterwards; ``save=True`` keeps it among your saved values for next time.
    """
    binding: dict[str, Any] = {"source": "form", "value": value}
    if sensitive:
        binding["sensitive"] = True
    if save:
        binding["save"] = True
    return binding


def contact(field: str, *, default: str = "") -> dict[str, Any]:
    """A template slot read from each recipient's contact record — ``first_name`` and so
    on — with ``default`` for anybody without it."""
    return {"source": "contact", "field": field, "value": default}


@dataclass(frozen=True)
class Schedule:
    """Send later, or on repeat, in your own time zone."""

    run_at: datetime | str
    timezone: str | None = None
    recurrence: Literal["daily", "weekly", "monthly"] | None = None
    until: str | None = None

    def to_json(self) -> dict[str, Any]:
        run_at = self.run_at.isoformat() if isinstance(self.run_at, datetime) else self.run_at
        body: dict[str, Any] = {"run_at": run_at}
        if self.timezone:
            body["timezone"] = self.timezone
        if self.recurrence:
            body["recurrence"] = self.recurrence
        if self.until:
            body["until"] = self.until
        return body


def immediate(max_age_seconds: int | None = None) -> dict[str, Any]:
    """``delivery`` for a message that is no use late (the account's ``immediate_delivery``):
    tried at once, and ``expired`` if the network has not taken it within ``max_age_seconds``
    (300 if left out, at most 600)."""
    body: dict[str, Any] = {"mode": "immediate"}
    if max_age_seconds is not None:
        body["max_age_seconds"] = max_age_seconds
    return body


@dataclass(frozen=True)
class Attachment:
    """A file sent with an email (the account's ``attachments``): its bytes in the request,
    or one uploaded first with ``upload_email_file`` and named by its ``file_public_id``."""

    filename: str | None = None
    content_type: str | None = None
    content: bytes | None = None
    file_public_id: str | None = None

    @classmethod
    def from_path(cls, path: str | Path, content_type: str | None = None) -> Attachment:
        file = Path(path)
        kind = content_type or mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        return cls(filename=file.name, content_type=kind, content=file.read_bytes())

    @classmethod
    def uploaded(cls, file_public_id: str) -> Attachment:
        return cls(file_public_id=file_public_id)

    def to_json(self) -> dict[str, Any]:
        if self.file_public_id:
            return {"file_public_id": self.file_public_id}
        if self.content is None or not self.filename:
            raise ValueError("an attachment needs a filename and content, or a file_public_id")
        return {
            "filename": self.filename,
            "content_type": self.content_type or "application/octet-stream",
            "content_base64": base64.b64encode(self.content).decode("ascii"),
        }
