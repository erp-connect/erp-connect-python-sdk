"""Python client for the Connect API: send messages, check one-time codes, keep email
templates and verify webhooks from your own systems.

    from ingeniouspro_connect import Connect, form, contact

    with Connect(api_key="cnk_…") as connect:
        sms = connect.service("<your SMS service id>")
        sms.send(template_id="…", sender_id="…", numbers=["98XXXXXXXX"],
                 variables=[contact("first_name", default="Customer"), form("10042")],
                 idempotency_key="order-10042")
"""

from ingeniouspro_connect._version import __version__
from ingeniouspro_connect.client import (
    DEFAULT_BASE_URL,
    AsyncConnect,
    AsyncService,
    Connect,
    Service,
)
from ingeniouspro_connect.errors import (
    APIConnectionError,
    APIError,
    AuthenticationError,
    ConflictError,
    ConnectError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
    ValidationError,
)
from ingeniouspro_connect.models import (
    Attachment,
    EmailSetup,
    EmailTemplate,
    FlowRun,
    OtpCheck,
    OtpSent,
    Page,
    Preview,
    Recipient,
    Schedule,
    ScheduledSend,
    Send,
    SendOptions,
    SendResult,
    Template,
    UploadedFile,
    contact,
    form,
    immediate,
)
from ingeniouspro_connect.webhooks import (
    WebhookVerificationError,
    challenge_answer,
    is_from_connect,
    verify_webhook,
)

__all__ = [
    "DEFAULT_BASE_URL",
    "APIConnectionError",
    "APIError",
    "AsyncConnect",
    "AsyncService",
    "Attachment",
    "AuthenticationError",
    "ConflictError",
    "Connect",
    "ConnectError",
    "EmailSetup",
    "EmailTemplate",
    "FlowRun",
    "NotFoundError",
    "OtpCheck",
    "OtpSent",
    "Page",
    "PermissionDeniedError",
    "Preview",
    "RateLimitError",
    "Recipient",
    "Schedule",
    "ScheduledSend",
    "Send",
    "SendOptions",
    "SendResult",
    "ServerError",
    "Service",
    "Template",
    "UploadedFile",
    "ValidationError",
    "WebhookVerificationError",
    "__version__",
    "challenge_answer",
    "contact",
    "form",
    "immediate",
    "is_from_connect",
    "verify_webhook",
]
