"""OpenAICompatibleProvider + Router over real sockets against a local stub server."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from unified_ai import (
    ChatRequest,
    OpenAICompatibleProvider,
    ProviderUnavailableError,
    RetryPolicy,
    Router,
    Target,
)


class StubServer(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.script: list[int] = []
        self.bodies: list[dict[str, object]] = []


class Handler(BaseHTTPRequestHandler):
    server: StubServer

    def do_POST(self) -> None:
        length = int(self.headers["content-length"])
        self.server.bodies.append(json.loads(self.rfile.read(length)))
        status = self.server.script.pop(0) if self.server.script else 200
        payload = (
            {"choices": [{"message": {"content": "pong"}, "finish_reason": "stop"}]}
            if status == 200
            else {"error": "busy"}
        )
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def server() -> Iterator[StubServer]:
    srv = StubServer()
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def base_url(srv: StubServer) -> str:
    return f"http://127.0.0.1:{srv.server_address[1]}/v1"


def test_round_trip_over_http(server: StubServer) -> None:
    p = OpenAICompatibleProvider("stub", base_url(server), timeout_s=5)
    resp = p.complete(ChatRequest.from_prompt("m", "ping"))
    assert resp.content == "pong"
    assert server.bodies[0]["messages"] == [{"role": "user", "content": "ping"}]


def test_router_retries_real_503_then_succeeds(server: StubServer) -> None:
    server.script = [503, 503]
    router = Router(
        {"stub": OpenAICompatibleProvider("stub", base_url(server), timeout_s=5)},
        {"default": [Target(provider="stub", model="m")]},
        RetryPolicy(max_attempts=3, base_delay_s=0.0, max_delay_s=0.0),
    )
    routed = router.complete(ChatRequest.from_prompt("default", "ping"))
    assert routed.response.content == "pong"
    assert [a.ok for a in routed.attempts] == [False, False, True]


def test_connection_refused_is_retryable_unavailable(server: StubServer) -> None:
    url = base_url(server)
    server.shutdown()
    server.server_close()
    with pytest.raises(ProviderUnavailableError) as info:
        OpenAICompatibleProvider("stub", url, timeout_s=2).complete(
            ChatRequest.from_prompt("m", "x")
        )
    assert info.value.retryable
