"""AnthropicProvider through the real anthropic SDK over a mock transport (no network, no cost)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import anthropic
import httpx2
import pytest

from unified_ai import (
    AuthenticationError,
    ChatRequest,
    InvalidRequestError,
    Message,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
    ResponseFormatError,
    ToolCall,
    ToolSpec,
)
from unified_ai.providers.anthropic_provider import AnthropicProvider

MODEL = "claude-opus-5-5"


def message(content: list[dict[str, Any]], stop: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": 11, "output_tokens": 7},
    }


def provider(
    handler: Callable[[httpx2.Request], httpx2.Response], *, fallbacks: bool = True
) -> AnthropicProvider:
    client = anthropic.Anthropic(
        api_key="test-key",
        base_url="http://anthropic.test",
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    return AnthropicProvider(
        "claude", client=client, refusal_fallbacks="default" if fallbacks else None
    )


def test_request_mapping_and_text_response() -> None:
    seen: list[dict[str, Any]] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(req.content))
        return httpx2.Response(
            200,
            json=message(
                [
                    {"type": "thinking", "thinking": "", "signature": "sig"},
                    {"type": "text", "text": "Hello "},
                    {"type": "text", "text": "there."},
                ]
            ),
        )

    req = ChatRequest(
        model=MODEL,
        messages=(
            Message(role="system", content="Be brief."),
            Message(role="system", content="Use British spelling."),
            Message(role="user", content="hi"),
        ),
        temperature=0.7,
        stop=("END",),
    )
    resp = provider(handler).complete(req)

    assert (resp.content, resp.finish_reason, resp.model) == ("Hello there.", "end_turn", MODEL)
    assert (resp.usage.prompt_tokens, resp.usage.completion_tokens) == (11, 7)
    body = seen[0]
    assert body["system"] == "Be brief.\n\nUse British spelling."
    assert body["messages"] == [{"role": "user", "content": "hi"}]
    assert body["max_tokens"] == 16_000
    assert body["stop_sequences"] == ["END"]
    assert "temperature" not in body  # current Claude models reject sampling params


def test_tool_round_trip_merges_parallel_results_into_one_user_turn() -> None:
    seen: list[dict[str, Any]] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(req.content))
        return httpx2.Response(
            200,
            json=message(
                [
                    {
                        "type": "tool_use",
                        "id": "toolu_2",
                        "name": "weather",
                        "input": {"city": "Oslo"},
                    }
                ],
                stop="tool_use",
            ),
        )

    calls = (
        ToolCall(id="toolu_a", name="weather", arguments={"city": "Gothenburg"}),
        ToolCall(id="toolu_b", name="weather", arguments={"city": "Malmo"}),
    )
    history = (
        Message(role="user", content="Weather in three cities?"),
        Message(role="assistant", content="Checking.", tool_calls=calls),
        Message(role="tool", content="11C", tool_call_id="toolu_a"),
        Message(role="tool", content="9C", tool_call_id="toolu_b"),
    )
    tool = ToolSpec(
        name="weather", parameters={"type": "object", "properties": {"city": {"type": "string"}}}
    )
    resp = provider(handler).complete(
        ChatRequest(model=MODEL, messages=history, tools=(tool,), max_tokens=512)
    )

    assert resp.tool_calls == (ToolCall(id="toolu_2", name="weather", arguments={"city": "Oslo"}),)
    assert resp.finish_reason == "tool_use"
    body = seen[0]
    assert body["max_tokens"] == 512
    assert body["tools"] == [
        {"name": "weather", "description": "", "input_schema": tool.parameters}
    ]
    assert body["messages"][1] == {
        "role": "assistant",
        "content": [
            {"type": "text", "text": "Checking."},
            {
                "type": "tool_use",
                "id": "toolu_a",
                "name": "weather",
                "input": {"city": "Gothenburg"},
            },
            {"type": "tool_use", "id": "toolu_b", "name": "weather", "input": {"city": "Malmo"}},
        ],
    }
    assert body["messages"][2] == {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": "toolu_a", "content": "11C"},
            {"type": "tool_result", "tool_use_id": "toolu_b", "content": "9C"},
        ],
    }
    assert len(body["messages"]) == 3


def test_refusal_stop_reason_is_surfaced() -> None:
    p = provider(lambda _: httpx2.Response(200, json=message([], stop="refusal")))
    resp = p.complete(ChatRequest.from_prompt(MODEL, "x"))
    assert (resp.finish_reason, resp.content) == ("refusal", "")


def error(status: int, kind: str, headers: dict[str, str] | None = None) -> httpx2.Response:
    return httpx2.Response(
        status,
        headers=headers,
        json={"type": "error", "error": {"type": kind, "message": "SECRET-PROMPT echo"}},
    )


@pytest.mark.parametrize(
    ("status", "kind", "expected", "retryable"),
    [
        (400, "invalid_request_error", InvalidRequestError, False),
        (401, "authentication_error", AuthenticationError, False),
        (403, "permission_error", AuthenticationError, False),
        (404, "not_found_error", InvalidRequestError, False),
        (413, "request_too_large", InvalidRequestError, False),
        (429, "rate_limit_error", RateLimitError, True),
        (500, "api_error", ProviderUnavailableError, True),
        (503, "api_error", ProviderUnavailableError, True),
        (504, "api_error", ProviderTimeoutError, True),
        (
            529,
            "overloaded_error",
            ProviderUnavailableError,
            True,
        ),  # OverloadedError is NOT an InternalServerError subclass
        (409, "conflict_error", ProviderUnavailableError, True),
        (422, "invalid_request_error", InvalidRequestError, False),
    ],
)
def test_status_codes_map_to_taxonomy(
    status: int, kind: str, expected: type[ProviderError], retryable: bool
) -> None:
    p = provider(lambda _: error(status, kind, {"retry-after": "4"}))
    with pytest.raises(expected) as info:
        p.complete(ChatRequest.from_prompt(MODEL, "x"))
    assert info.value.retryable is retryable
    assert "SECRET-PROMPT" not in str(info.value)
    if status in (429, 529):
        assert info.value.retry_after_s == 4.0


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (httpx2.ReadTimeout("slow"), ProviderTimeoutError),
        (httpx2.ConnectError("refused"), ProviderUnavailableError),
    ],
)
def test_transport_failures(exc: Exception, expected: type[ProviderError]) -> None:
    def handler(_: httpx2.Request) -> httpx2.Response:
        raise exc

    with pytest.raises(expected):
        provider(handler).complete(ChatRequest.from_prompt(MODEL, "x"))


def test_unparseable_retry_after_and_repr() -> None:
    p = provider(lambda _: error(429, "rate_limit_error", {"retry-after": "soon"}))
    with pytest.raises(RateLimitError) as info:
        p.complete(ChatRequest.from_prompt(MODEL, "x"))
    assert info.value.retry_after_s is None
    assert repr(p) == "AnthropicProvider(name='claude')"
    assert p.name == "claude"


def test_unknown_exceptions_propagate_unchanged() -> None:
    # The SDK wraps transport exceptions as APIConnectionError, so raise above the transport.
    class Broken:
        class messages:  # noqa: N801 - mimics client.messages
            @staticmethod
            def create(**_: Any) -> None:
                raise RuntimeError("bug in caller")

    p = AnthropicProvider("claude", client=Broken(), refusal_fallbacks=None)  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="bug in caller"):
        p.complete(ChatRequest.from_prompt(MODEL, "x"))


def test_malformed_tool_input_is_a_format_error() -> None:
    p = provider(
        lambda _: httpx2.Response(
            200,
            json=message(
                [{"type": "tool_use", "id": "t", "name": "x", "input": "not-an-object"}],
                stop="tool_use",
            ),
        )
    )
    with pytest.raises((ResponseFormatError, ValueError)):
        p.complete(ChatRequest.from_prompt(MODEL, "x"))


def test_refusal_fallbacks_on_by_default_and_served_model_reported() -> None:
    seen: list[httpx2.Request] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen.append(req)
        body = message(
            [
                {"type": "fallback", "from": {"model": MODEL}, "to": {"model": "claude-opus-4-8"}},
                {"type": "text", "text": "answered by the fallback"},
            ]
        )
        body["model"] = "claude-opus-4-8"
        return httpx2.Response(200, json=body)

    resp = provider(handler).complete(ChatRequest.from_prompt(MODEL, "x"))
    assert seen[0].headers["anthropic-beta"] == "server-side-fallback-2026-07-01"
    assert json.loads(seen[0].content)["fallbacks"] == "default"
    assert (resp.content, resp.model) == ("answered by the fallback", "claude-opus-4-8")


def test_refusal_fallbacks_can_be_disabled() -> None:
    seen: list[httpx2.Request] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen.append(req)
        return httpx2.Response(200, json=message([{"type": "text", "text": "ok"}]))

    provider(handler, fallbacks=False).complete(ChatRequest.from_prompt(MODEL, "x"))
    assert "anthropic-beta" not in seen[0].headers
    assert "fallbacks" not in json.loads(seen[0].content)
