from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from ingeniouspro_connect import AsyncConnect, Connect

BASE = "https://api.example.test/v1"
KEY = "cnk_live_example"

Handler = Callable[[httpx.Request], httpx.Response]


def ok(data: Any, status: int = 200, pagination: dict[str, int] | None = None) -> httpx.Response:
    meta: dict[str, Any] = {"request_id": "req-1", "timestamp": "2026-12-16T10:00:00Z"}
    if pagination:
        meta["pagination"] = pagination
    return httpx.Response(status, json={"success": True, "data": data, "meta": meta})


def refused(status: int, code: str, message: str = "No.", details: Any = None) -> httpx.Response:
    return httpx.Response(
        status,
        json={
            "success": False,
            "error": {"code": code, "message": message, "details": details or []},
            "meta": {"request_id": "req-err"},
        },
    )


def body(request: httpx.Request) -> Any:
    return json.loads(request.content)


class Recorder:
    """Answers each request with the next of ``answers`` and keeps every request."""

    def __init__(self, *answers: httpx.Response | Exception) -> None:
        self.answers = list(answers)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """Retries wait; the tests do not."""

    async def instant(_: float) -> None:
        return None

    monkeypatch.setattr("ingeniouspro_connect._transport.time.sleep", lambda _: None)
    monkeypatch.setattr("ingeniouspro_connect._transport.asyncio.sleep", instant)


def make(handler: Handler, **kwargs: Any) -> Connect:
    return Connect(
        KEY,
        base_url=BASE,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        **kwargs,
    )


def make_async(handler: Handler, **kwargs: Any) -> AsyncConnect:
    return AsyncConnect(
        KEY,
        base_url=BASE,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        **kwargs,
    )
