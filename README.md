# IngeniousPro Connect — Python SDK

Send messages, check one-time codes, keep your email templates and verify webhooks from your own
Python systems, with the Connect API.

- Synchronous `Connect` and `asyncio` `AsyncConnect`, with the same methods.
- **Safe retries**: every send and one-time code carries an `Idempotency-Key`, so a retry after a
  dropped connection never messages anybody twice. Calls that cannot be repeated safely never are.
- Typed results (`py.typed`) that keep any field Connect adds later.
- Errors you can branch on: each carries Connect's `code`, `message`, `details` and `request_id`.
- Python 3.10+; depends only on `httpx` and `pydantic`.

The full guide to the API, and its reference, come in the Connect API pack from your account
manager. The same guide is in your Connect portal under **Settings → API keys → Developer guide**.

## Install

Python 3.10 or later. Install a released version straight from GitHub — pin the version you
tested:

```bash
pip install "git+https://github.com/erp-connect/erp-connect-python-sdk@v0.3.0"
```

```
# requirements.txt
ingeniouspro-connect @ git+https://github.com/erp-connect/erp-connect-python-sdk@v0.3.0
```

Or download the wheel and its `SHA256SUMS` from the repository's **Releases** page (also in the
Connect API pack from your account manager), check it, and install the file:

```bash
sha256sum -c SHA256SUMS --ignore-missing
pip install ingeniouspro_connect-0.3.0-py3-none-any.whl
```

## Start

Create a key in your portal under **Settings → API keys** and keep it on your server — never in a
browser or an app on a customer's phone.

```python
from ingeniouspro_connect import Connect, contact, form

connect = Connect(api_key="cnk_…")  # or set CONNECT_API_KEY

sms = connect.service("<your SMS service id>")  # shown in the portal's Developer guide

result = sms.send(
    template_id="<template id>",
    sender_id="<sender ID>",
    numbers=["98XXXXXXXX"],
    variables=[contact("first_name", default="Customer"), form("10042")],
    idempotency_key="order-10042",  # one per intent: a retry with it sends nothing twice
)
print(result.send.status)
```

Check a send before it goes — who it reaches, who is skipped and why:

```python
preview = sms.preview(
    template_id="…", sender_id="…", numbers=["98XXXXXXXX"], variables=[form("10042")]
)
```

Later, or on repeat, in your own time zone:

```python
from ingeniouspro_connect import Schedule

sms.send(
    ...,
    schedule=Schedule(
        "2027-01-01T10:00:00", timezone="Asia/Kolkata", recurrence="monthly", until="2027-06-30"
    ),
)
```

Read results:

```python
send = connect.get_send(result.send.public_id)
for recipient in send.recipients:
    print(recipient.mobile, recipient.status, recipient.error)

for send in sms.iter_sends():
    ...
```

## One-time codes

Connect sends the code by SMS through your SMS service and checks it; it never comes back to you.
One-time codes are switched on for your account by your account manager; then choose, in your
portal under **Messages → One-time codes**, the SMS service, the registered OTP template and the
sender ID the codes go with, and the code's length, validity and attempts. The key needs
**Send and check one-time codes** (`otp`).

```python
from ingeniouspro_connect import APIError, Connect, RateLimitError

connect = Connect()  # CONNECT_API_KEY

# 1. When your customer asks for a code — keep verification_id with their session:
try:
    sent = connect.send_otp("98XXXXXXXX", purpose="login", end_user_ip=customer_ip)
except RateLimitError as error:
    # OTP_COOLDOWN (a code was just sent), OTP_NUMBER_LIMIT, OTP_IP_LIMIT, OTP_DAILY_CAP
    show(f"{error.message} Try again in {error.retry_after} seconds.")
except APIError as error:
    show(error.message)  # e.g. OTP_PAUSED, or not a mobile number

# 2. When they type it in:
check = connect.verify_otp(sent.verification_id, typed_code)
if check:
    ...  # verified
else:
    show(f"Wrong code ({check.reason}); {check.attempts_left} tries left.")
```

Pass the customer's IP as `end_user_ip`, and put a CAPTCHA or a limit of your own on the button
that asks for a code: codes nobody uses pause your codes automatically. A limit is never retried
by the SDK — `retry_after` says when the customer may ask again.

## Email

```python
email = connect.service(connect.email_setup().channel_public_id)

# Your template, kept in step with your system by your own reference (template_api):
connect.upsert_email_template(
    "order-receipt",
    name="Order receipt",
    subject="Your receipt for {{order}}",
    html="<p>Hello {{name}}, thanks for order {{order}}.</p>",
    submit=True,
    accounts=["orders@yourshop.example"],
)

# Sent by reference, values by name, with a file:
from ingeniouspro_connect import Attachment

email.send(
    template_external_id="order-receipt",
    sender_id="orders@yourshop.example",
    emails=["asha@example.org"],
    values={"name": "Asha", "order": "10042"},
    attachments=[Attachment.from_path("receipt-10042.pdf")],
    idempotency_key="order-10042-receipt",
)
```

## Features your account manager switches on

`service.options().capabilities` says what your account can use on a service right now, so your
system can check first and fall back without a code change:

| Feature | In the SDK |
|---|---|
| `immediate_delivery` | `delivery=immediate(120)` — tried at once, `expired` if not taken in time |
| `sensitive_variables` | `form("482913", sensitive=True)` — masked everywhere it is read back |
| `email_cc_bcc` | `cc=[…]`, `bcc=[…]` — one email, copied |
| `attachments` | `attachments=[Attachment.from_path(…)]` |
| `reply_to` | `reply_to=…`, `from_name=…` |
| `template_api` | `upsert_email_template(…)` |
| `sandbox` | a test key (`cnk_test_…`): sends for real, only to recipients you verified |

One that is off raises `PermissionDeniedError` with the feature's own code in `detail_codes`.

## Automation flows

```python
whatsapp = connect.service("<your WhatsApp service id>")
whatsapp.start_flow("<flow id>", number="98XXXXXXXX", variables={"order_id": "A-42"})
```

## Webhooks

```python
from ingeniouspro_connect import WebhookVerificationError, challenge_answer, verify_webhook

# In your web framework — raw_body is the request body exactly as received:
try:
    event = verify_webhook(raw_body, request.headers, signing_secret)
except WebhookVerificationError:
    return 400

if answer := challenge_answer(event):  # a new endpoint's first event
    return answer  # as JSON, with a 2xx

handle(event)  # keep event["id"]: a retry of the same event has the same id
return 200
```

## Errors

```python
from ingeniouspro_connect import APIError, RateLimitError, ValidationError

try:
    sms.send(...)
except ValidationError as error:
    for detail in error.details:
        print(detail["field"], detail["message"])
except RateLimitError as error:
    print("try again in", error.retry_after)
except APIError as error:
    print(error.status, error.code, error.message, error.request_id)
```

| Error | Status |
|---|---|
| `AuthenticationError` | 401 — no key, a wrong or revoked key |
| `PermissionDeniedError` | 403 — the key does not hold this, or a feature is off |
| `NotFoundError` | 404 |
| `ConflictError` | 409 |
| `ValidationError` | 422 — `details` names each field |
| `RateLimitError` | 429 — `retry_after` |
| `ServerError` | 5xx |
| `APIConnectionError` | Connect could not be reached |

Quote `request_id` when you write to us.

## Logging

The SDK logs to Python's standard `ingeniouspro_connect` logger, and says nothing until you set
logging up:

```python
import logging

logging.basicConfig()
logging.getLogger("ingeniouspro_connect").setLevel(logging.DEBUG)
# DEBUG:ingeniouspro_connect:POST /otp/send: 201 in 184 ms (request 5f0c…)
```

| Level | What |
|---|---|
| `DEBUG` | Every call that worked: method, path, status, time and `request_id` |
| `INFO` | A call Connect refused — the error raised says why |
| `WARNING` | A call about to be retried, why, and after how long |
| `ERROR` | Connect could not be reached, or the connection broke and the call was not repeated |

To send them to a logger of your own, pass it: `Connect(logger=my_logger)` (`AsyncConnect` and
`OAuthApp` too).

Your key, phone numbers, email addresses, message text and one-time codes are never logged by the
SDK; the ids and template references in a path are. `httpx`, which the SDK uses, has a logger of
its own that writes full addresses at `INFO`, including what you search for:
`logging.getLogger("httpx").setLevel(logging.WARNING)` quietens it.

## Everything else

Every other call in the reference — contacts, leads, tickets, schedules, orders, your team,
projects, webhooks, invoices — by its path:

```python
contacts = connect.request("GET", "/my-contacts", params={"page": 1, "page_size": 50})
```

## Asyncio

```python
from ingeniouspro_connect import AsyncConnect

async with AsyncConnect() as connect:
    sms = connect.service("<service id>")
    await sms.send(...)
    async for send in sms.iter_sends():
        ...
```

## Connected apps

For an application other Connect clients connect to their accounts — not needed for your own
systems — `ingeniouspro_connect.oauth` has the "Sign in with Connect" steps:
`start_authorization(...)`, then `OAuthApp(client_id, client_secret).exchange_code(...)`,
`.refresh(...)` and `.revoke(...)`. Use the access token as `Connect(api_key=token)`.

## Examples

Runnable scripts in `examples/` — set `CONNECT_API_KEY` first:

| Script | What it shows |
|---|---|
| `send_sms.py` | One templated SMS, then how each message did |
| `one_time_code.py` | Send a code, check what the customer typed |
| `send_email.py` | An email template to one address, set up from `email_setup()` |
| `webhook_receiver.py` | Verify webhooks and answer a new endpoint's challenge (standard library only) |
| `async_send.py` | Several sends at once with `asyncio` |

## Support

Questions and problems go through your Connect portal's **Support** page, or to your account
manager — quote the `request_id` of any refused call. This repository does not take issues or
pull requests.

## Licence

Free to use, copy and change to work with your IngeniousPro Connect account — see `LICENSE`.
