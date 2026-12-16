"""Against a running Connect API — read-only, nothing is sent or charged.

CONNECT_TEST_URL=https://<your Connect API>/v1 CONNECT_TEST_KEY=cnk_test_…
CONNECT_TEST_SERVICE=<service id> [CONNECT_TEST_CA=<dev CA .crt>] uv run pytest -m integration
"""

from __future__ import annotations

import os
import ssl

import httpx
import pytest

from ingeniouspro_connect import AuthenticationError, Connect

URL = os.environ.get("CONNECT_TEST_URL")
KEY = os.environ.get("CONNECT_TEST_KEY")
SERVICE = os.environ.get("CONNECT_TEST_SERVICE")
CA = os.environ.get("CONNECT_TEST_CA")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (URL and KEY), reason="CONNECT_TEST_URL and CONNECT_TEST_KEY not set"),
]


def _connect(key: str | None = KEY) -> Connect:
    verify: ssl.SSLContext | bool = ssl.create_default_context(cafile=CA) if CA else True
    http = httpx.Client(verify=verify, timeout=30)
    return Connect(key, base_url=URL, http_client=http, max_retries=0)


def test_a_wrong_key_is_refused_as_connect_says() -> None:
    with _connect("cnk_not_a_real_key") as connect, pytest.raises(AuthenticationError) as caught:
        connect.get_send("00000000-0000-0000-0000-000000000000")
    assert caught.value.request_id


@pytest.mark.skipif(not SERVICE, reason="CONNECT_TEST_SERVICE not set")
def test_a_service_reads() -> None:
    assert SERVICE
    with _connect() as connect:
        service = connect.service(SERVICE)
        options = service.options()
        assert isinstance(options.capabilities, dict)
        service.templates()
        page = service.sends(page_size=5)
        assert page.page == 1
