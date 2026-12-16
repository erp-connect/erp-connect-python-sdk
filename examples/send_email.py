"""Send one of your approved email templates to one address.

    CONNECT_API_KEY=cnk_... python examples/send_email.py <template external id or id> <to address>

The email service, the address you send from and what your account can use come from one
call, ``email_setup()``.
"""

import sys
import time
import uuid

from ingeniouspro_connect import Connect

if len(sys.argv) < 3:
    sys.exit(__doc__)  # how to run it

template, to = sys.argv[1], sys.argv[2]

with Connect() as connect:
    setup = connect.email_setup()
    if setup.sending != "ready" or not setup.default_sender:
        sys.exit(f"Email is not ready to send yet: {setup.notice}")

    email = connect.service(setup.channel_public_id)
    # A template made in the portal is named by its id; one your system keeps, by your own
    # reference (its external_id).
    try:
        uuid.UUID(template)
        by_reference = False
    except ValueError:
        by_reference = True
    result = email.send(
        template_external_id=template if by_reference else None,
        template_id=None if by_reference else template,
        sender_id=setup.default_sender,
        emails=[to],
        idempotency_key=f"example-{to}-{int(time.time())}",
    )
    if result.send is not None:
        print("send", result.send.public_id, result.send.status)
