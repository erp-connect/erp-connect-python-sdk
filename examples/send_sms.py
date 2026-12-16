"""Send one templated SMS and print how it went.

CONNECT_API_KEY=cnk_... python examples/send_sms.py <service id> <template id> <sender ID> <number>
"""

import sys
import time

from ingeniouspro_connect import Connect, contact, form

if len(sys.argv) < 5:
    sys.exit(__doc__)  # how to run it

service_id, template_id, sender_id, number = sys.argv[1:5]

with Connect() as connect:
    sms = connect.service(service_id)
    result = sms.send(
        template_id=template_id,
        sender_id=sender_id,
        numbers=[number],
        variables=[contact("first_name", default="Customer"), form("10042")],
        idempotency_key=f"example-{number}-{int(time.time())}",
    )
    send = result.send
    if send is None:  # only a scheduled send has none
        sys.exit("scheduled, not sent")
    print("send", send.public_id, send.status)
    time.sleep(10)
    for recipient in connect.get_send(send.public_id).recipients:
        print(recipient.mobile, recipient.status, recipient.error or "")
