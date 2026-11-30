from __future__ import annotations

import json

import httpx
import pytest
from pydantic import ValidationError

from unified_ai import (
    ChatRequest,
    Message,
    OpenAICompatibleProvider,
    ResponseFormatError,
    ToolCall,
    ToolSpec,
)

WEATHER = ToolSpec(
    name="get_weather",
    description="Current weather for a city",
    parameters={"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
)


def provider(handler: httpx.MockTransport) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        "p", "http://llm.test/v1", client=httpx.Client(transport=handler)
    )


def test_message_role_rules() -> None:
    call = ToolCall(id="c1", name="get_weather", arguments={"city": "Gothenburg"})
    Message(role="assistant", tool_calls=(call,))
    Message(role="tool", content="12C", tool_call_id="c1")
    with pytest.raises(ValidationError, match="only assistant"):
        Message(role="user", content="x", tool_calls=(call,))
    with pytest.raises(ValidationError, match="tool_call_id"):
        Message(role="tool", content="12C")
    with pytest.raises(ValidationError, match="tool_call_id"):
        Message(role="user", content="x", tool_call_id="c1")


def test_tool_names_validated_and_unique() -> None:
    with pytest.raises(ValidationError):
        ToolSpec(name="has space")
    with pytest.raises(ValidationError, match="unique"):
        ChatRequest(
            model="m", messages=(Message(role="user", content="x"),), tools=(WEATHER, WEATHER)
        )


def test_full_tool_round_trip_wire_format() -> None:
    seen: list[dict[str, object]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(json.loads(req.content))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_9",
                                    "type": "function",
                                    "function": {
                                        "name": "get_weather",
                                        "arguments": '{"city": "Oslo"}',
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ]
            },
        )

    history = (
        Message(role="user", content="Weather in Gothenburg and Oslo?"),
        Message(
            role="assistant",
            tool_calls=(
                ToolCall(id="call_1", name="get_weather", arguments={"city": "Gothenburg"}),
            ),
        ),
        Message(role="tool", content="12C, rain", tool_call_id="call_1"),
    )
    resp = provider(httpx.MockTransport(handler)).complete(
        ChatRequest(model="m", messages=history, tools=(WEATHER,))
    )

    assert resp.finish_reason == "tool_calls"
    assert resp.content == ""
    assert resp.tool_calls == (
        ToolCall(id="call_9", name="get_weather", arguments={"city": "Oslo"}),
    )
    body = seen[0]
    assert body["tools"] == [{"type": "function", "function": WEATHER.model_dump()}]
    msgs = body["messages"]
    assert isinstance(msgs, list)
    assert msgs[1] == {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "get_weather", "arguments": '{"city": "Gothenburg"}'},
            }
        ],
    }
    assert msgs[2] == {"role": "tool", "content": "12C, rain", "tool_call_id": "call_1"}


@pytest.mark.parametrize("arguments", ["{not json", "[1, 2]", '"text"'])
def test_malformed_tool_arguments_are_a_format_error(arguments: str) -> None:
    payload = {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {"id": "c", "function": {"name": "get_weather", "arguments": arguments}}
                    ]
                }
            }
        ]
    }
    p = provider(httpx.MockTransport(lambda _: httpx.Response(200, json=payload)))
    with pytest.raises(ResponseFormatError):
        p.complete(ChatRequest.from_prompt("m", "x"))
