"""The HTTP gateway end to end through FastAPI's test client (real ASGI stack, no network)."""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

from unified_ai import (
    ChatRequest,
    ChatResponse,
    ConfigurationError,
    EchoProvider,
    InvalidRequestError,
    ProviderUnavailableError,
    RetryPolicy,
    Router,
    ScriptedFailureProvider,
    Target,
    ToolCall,
)
from unified_ai.config import GatewayConfig
from unified_ai.gateway import create_app
from unified_ai.keys import hash_key

KEY = "sk-test-key"
AUTH = {"authorization": f"Bearer {KEY}"}


class ToolCallingModel:
    name = "tooly"

    def complete(self, request: ChatRequest) -> ChatResponse:
        assert request.tools, "tools should be forwarded"
        return ChatResponse(
            provider=self.name,
            model=request.model,
            content="",
            finish_reason="tool_calls",
            tool_calls=(ToolCall(id="c1", name=request.tools[0].name, arguments={"x": 1}),),
        )


def make_client(**gw: object) -> TestClient:
    down = ScriptedFailureProvider(
        EchoProvider("down"), [lambda p: ProviderUnavailableError("x", provider=p)] * 100
    )
    bad = ScriptedFailureProvider(
        EchoProvider("bad"), [lambda p: InvalidRequestError("400", provider=p)] * 100
    )
    router = Router(
        {"echo": EchoProvider("echo"), "down": down, "bad": bad, "tooly": ToolCallingModel()},
        {
            "default": [Target(provider="echo", model="e")],
            "broken": [Target(provider="down", model="d")],
            "invalid": [Target(provider="bad", model="b")],
            "tools": [Target(provider="tooly", model="t")],
        },
        RetryPolicy(max_attempts=1, base_delay_s=0, max_delay_s=0),
    )
    settings = {"keys": {"tester": hash_key(KEY)}} | gw
    return TestClient(create_app(router, GatewayConfig.model_validate(settings)))


def chat(client: TestClient, model: str = "default", **extra: object) -> object:
    body = {"model": model, "messages": [{"role": "user", "content": "hello gateway"}]} | extra
    return client.post("/v1/chat/completions", json=body, headers=AUTH)


def test_healthz_needs_no_auth() -> None:
    assert make_client().get("/healthz").json() == {"status": "ok"}


@pytest.mark.parametrize(
    "headers", [{}, {"authorization": "Bearer wrong"}, {"authorization": f"Basic {KEY}"}]
)
def test_v1_requires_valid_bearer_key(headers: dict[str, str]) -> None:
    r = make_client().get("/v1/models", headers=headers)
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"
    assert r.json() == {"error": {"message": "invalid or missing API key"}}


def test_models_lists_routes() -> None:
    ids = [m["id"] for m in make_client().get("/v1/models", headers=AUTH).json()["data"]]
    assert ids == ["default", "broken", "invalid", "tools"]


def test_chat_completion_openai_shape() -> None:
    r = chat(make_client())
    assert r.status_code == 200  # type: ignore[attr-defined]
    body = r.json()  # type: ignore[attr-defined]
    assert body["object"] == "chat.completion"
    assert body["choices"][0]["message"] == {"role": "assistant", "content": "hello gateway"}
    assert body["usage"]["total_tokens"] == 4
    assert body["x_unified_ai"]["provider"] == "echo"
    assert body["id"] == f"chatcmpl-{r.headers['x-request-id']}"  # type: ignore[attr-defined]


def test_tools_are_forwarded_and_tool_calls_returned() -> None:
    tools = [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}]
    msg = chat(make_client(), model="tools", tools=tools).json()["choices"][0]["message"]  # type: ignore[attr-defined]
    assert msg["tool_calls"] == [
        {"id": "c1", "type": "function", "function": {"name": "lookup", "arguments": '{"x": 1}'}}
    ]


def test_tool_messages_are_accepted() -> None:
    client = make_client()
    body = {
        "model": "default",
        "messages": [
            {"role": "user", "content": "q"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}
                ],
            },
            {"role": "tool", "content": "result", "tool_call_id": "c1"},
        ],
    }
    assert client.post("/v1/chat/completions", json=body, headers=AUTH).status_code == 200


@pytest.mark.parametrize(
    ("model", "extra", "status"),
    [
        ("nope", {}, 404),
        ("broken", {}, 502),
        ("invalid", {}, 400),
        ("default", {"stream": True}, 400),
        ("default", {"n": 2}, 400),
        ("default", {"temperature": 9}, 400),
    ],
)
def test_error_mapping(model: str, extra: dict[str, object], status: int) -> None:
    r = chat(make_client(), model=model, **extra)
    assert r.status_code == status  # type: ignore[attr-defined]
    assert "message" in r.json()["error"]  # type: ignore[attr-defined]


def test_rate_limit_per_key_with_retry_after() -> None:
    client = make_client(burst=2, requests_per_minute=1)
    assert [chat(client).status_code for _ in range(3)] == [200, 200, 429]  # type: ignore[attr-defined]
    r = chat(client)
    assert int(r.headers["retry-after"]) >= 1  # type: ignore[attr-defined]


def test_oversized_body_rejected_before_parsing() -> None:
    client = make_client(max_body_bytes=1024)
    r = chat(client, messages=[{"role": "user", "content": "x" * 5000}])
    assert r.status_code == 413  # type: ignore[attr-defined]


def test_requires_keys_unless_explicitly_unauthenticated() -> None:
    router = Router({"echo": EchoProvider()}, {"default": [Target(provider="echo", model="e")]})
    with pytest.raises(ConfigurationError, match="no API keys"):
        create_app(router, GatewayConfig())
    open_client = TestClient(create_app(router, GatewayConfig(allow_unauthenticated=True)))
    assert open_client.get("/v1/models").status_code == 200


def test_access_log_has_ids_but_never_prompt_text(caplog: pytest.LogCaptureFixture) -> None:
    client = make_client()
    with caplog.at_level(logging.INFO, logger="unified_ai.gateway"):
        chat(client)
    records = [r for r in caplog.records if r.name == "unified_ai.gateway"]
    assert records
    assert records[-1].__dict__["key_id"] == "tester"
    assert records[-1].__dict__["status"] == 200
    dumped = " ".join(str(r.__dict__) for r in records)
    assert "hello gateway" not in dumped
    assert KEY not in dumped
