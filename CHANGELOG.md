# Changelog

Versions follow [semantic versioning](https://semver.org): a patch fixes, a minor adds without
breaking, a major may need a change on your side — and says which.

## 0.3.1 — 2026-12-23

A fix. On Python 3.10, use this instead of 0.3.0; nothing else to change on your side.

- 0.3.0 could not be imported on Python 3.10. It works there again.

## 0.3.0 — 2026-12-23

Adds logging. Nothing to change on your side.

- Calls are logged to the standard `ingeniouspro_connect` logger: each call with its status, time
  and `request_id`, every retry with its reason, and connections that failed. Never your key, nor
  the numbers, addresses, text or codes a call carries. See **Logging** in the README.
- `Connect`, `AsyncConnect` and `OAuthApp` take a `logger` of your own.
- Nothing is printed unless your application sets logging up; before, a failed connection could
  print a warning by itself.

## 0.2.0 — 2026-12-18

Adds to what a send says. Nothing to change on your side, unless you read `failed_count` or a
`failed` message as "did not arrive".

- `Send.undelivered_count` — messages taken and reported not to have arrived — and
  `Send.unconfirmed_count` — messages handed over and never confirmed, which may or may not have
  gone. `failed_count` now counts only messages never handed over; what did not arrive is the
  three together.
- A message's `status` may now be `undelivered` or `unconfirmed` beside `failed`, and the
  `message.updated` webhook says the same. Never send an `unconfirmed` message again blindly.

## 0.1.4 — 2026-12-18

Documentation only. Nothing to change on your side.

- The README says where to ask for help: your Connect portal's **Support** page, or your account
  manager, quoting the `request_id` of any refused call.

## 0.1.3 — 2026-12-16

A fix. Nothing to change on your side.

- A one-time code refused for a limit (`OTP_COOLDOWN`, `OTP_NUMBER_LIMIT`, `OTP_IP_LIMIT`,
  `OTP_DAILY_CAP`) now says how long to wait in `RateLimitError.retry_after`, and is never retried
  by itself; only a plain `RATE_LIMITED` throttle is.
- The README shows sending and checking SMS one-time codes from start to end.

## 0.1.2 — 2026-12-16

The first public release. Nothing to change on your side.

- Install it straight from GitHub, or download the wheel from the repository's Releases page.
- The licence is in `LICENSE`: free to use and change to work with your Connect account.

## 0.1.1 — 2026-12-16

A fix. Nothing to change on your side.

- The examples say how to run them when an argument is missing, instead of stopping with an
  error.

## 0.1.0 — 2026-12-16

- First version: `Connect` and `AsyncConnect`, with the same methods.
- Sending on a service: `send` (now, scheduled or repeating; by template id or, on email, by your
  own reference with values by name), `preview`, `options` (what your account can use),
  `templates`, `senders`, `sends` / `iter_sends`; `get_send`.
- One-time codes: `send_otp`, `verify_otp`. Opt-outs: `suppressions`, `add_suppressions`,
  `remove_suppression`. Automation flows: `start_flow`.
- Email: `email_setup`, `email_templates`, `upsert_email_template`, `submit_email_template`,
  `upload_email_file`; `Attachment`, `cc`/`bcc`, `reply_to`/`from_name`.
- `request()` for every other call in the reference.
- Safe retries: an `Idempotency-Key` on every send, one-time code and template call; a call that
  cannot be repeated safely is never repeated.
- Typed errors with Connect's `code`, `message`, `details` and `request_id`.
- Webhooks: `verify_webhook`, `is_from_connect`, `challenge_answer`.
- Connected apps: `oauth.start_authorization` (PKCE) and `oauth.OAuthApp`.
- Examples: an SMS, a one-time code, an email, a webhook receiver, asyncio.
