"""The same send with asyncio - several at once.

CONNECT_API_KEY=cnk_... python examples/async_send.py <service> <template> <sender> <number>...
"""

import asyncio
import sys

from ingeniouspro_connect import AsyncConnect, form

if len(sys.argv) < 5:
    sys.exit(__doc__)  # how to run it


async def main(service_id: str, template_id: str, sender_id: str, numbers: list[str]) -> None:
    async with AsyncConnect() as connect:
        sms = connect.service(service_id)
        results = await asyncio.gather(
            *(
                sms.send(
                    template_id=template_id,
                    sender_id=sender_id,
                    numbers=[number],
                    variables=[form("10042")],
                    idempotency_key=f"order-10042-{number}",
                )
                for number in numbers
            )
        )
        for result in results:
            if result.send is not None:
                print(result.send.public_id, result.send.status)


asyncio.run(main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]))
