"""Receive Connect's webhooks - with nothing but the standard library.

    CONNECT_WEBHOOK_SECRET=whsec_... python examples/webhook_receiver.py 8080

Put it behind your HTTPS address and add that address as a webhook endpoint in your portal.
In your own framework the steps are the same: read the raw body, verify, answer a new
endpoint's challenge, handle each event once.
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

from ingeniouspro_connect import WebhookVerificationError, challenge_answer, verify_webhook

SECRET = os.environ["CONNECT_WEBHOOK_SECRET"]
handled: set[str] = set()  # keep these in your database: a retry has the same id


class Webhook(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        try:
            event = verify_webhook(raw, dict(self.headers), SECRET)
        except WebhookVerificationError:
            self.send_response(400)
            self.end_headers()
            return

        answer = challenge_answer(event)  # a new endpoint's first event
        if answer is None and event["id"] not in handled:
            handled.add(event["id"])
            print(event["type"], json.dumps(event.get("data"))[:200])

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(answer or {"ok": True}).encode())


HTTPServer(("0.0.0.0", int(sys.argv[1]) if len(sys.argv) > 1 else 8080), Webhook).serve_forever()  # noqa: S104
