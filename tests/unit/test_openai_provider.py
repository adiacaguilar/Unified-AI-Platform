from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest
from pydantic import SecretStr

from unified_ai import (
    AuthenticationError,
    ChatRequest,
    InvalidRequestError,
    OpenAICompatibleProvider,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
    ResponseFormatError,
)

OK_BODY = {
    "model": "served-model",
    "choices": [{"message": {"role": "assistant", "content": "hi!"}, "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 5, "completion_tokens": 2},
}


def provider(
    handler: Callable[[httpx.Request], httpx.Response], key: str | None = None
) -> OpenAICompatibleProvider:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenAICompatibleProvider(
        "p", "http://llm.test/v1/", SecretStr(key) if key else None, client=client
    )


def test_request_mapping_and_response_parsing() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json=OK_BODY)

    req = ChatRequest(
        model="m",
        messages=ChatRequest.from_prompt("m", "hello", system="s").messages,
        max_tokens=10,
        temperature=0.2,
        stop=("END",),
    )
    resp = provider(handler, key="sk-test").complete(req)

    assert (resp.content, resp.model, resp.finish_reason) == ("hi!", "served-model", "stop")
    assert resp.usage.total_tokens == 7
    sent = seen[0]
    assert str(sent.url) == "http://llm.test/v1/chat/completions"
    assert sent.headers["authorization"] == "Bearer sk-test"
    body = json.loads(sent.content)
    assert body == {
        "model": "m",
        "messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "hello"}],
        "max_tokens": 10,
        "temperature": 0.2,
        "stop": ["END"],
    }


def test_no_authorization_header_without_key_and_optional_fields_omitted() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"choices": [{"message": {"content": None}}]})

    resp = provider(handler).complete(ChatRequest.from_prompt("m", "x"))
    assert "authorization" not in seen[0].headers
    assert set(json.loads(seen[0].content)) == {"model", "messages"}
    assert (resp.content, resp.model, resp.usage.total_tokens) == ("", "m", 0)


@pytest.mark.parametrize(
    ("status", "error", "retryable"),
    [
        (400, InvalidRequestError, False),
        (401, AuthenticationError, False),
        (403, AuthenticationError, False),
        (404, InvalidRequestError, False),
        (408, ProviderTimeoutError, True),
        (429, RateLimitError, True),
        (500, ProviderUnavailableError, True),
        (503, ProviderUnavailableError, True),
        (504, ProviderTimeoutError, True),
    ],
)
def test_status_codes_map_to_error_taxonomy(
    status: int, error: type[ProviderError], retryable: bool
) -> None:
    p = provider(lambda _: httpx.Response(status, text="prompt echo: SECRET-PROMPT"))
    with pytest.raises(error) as info:
        p.complete(ChatRequest.from_prompt("m", "x"))
    assert info.value.retryable is retryable
    assert info.value.provider == "p"
    assert "SECRET-PROMPT" not in str(info.value)  # bodies are never surfaced


@pytest.mark.parametrize(("header", "expected"), [("2.5", 2.5), ("-1", 0.0), ("soon", None)])
def test_retry_after_parsing(header: str, expected: float | None) -> None:
    p = provider(lambda _: httpx.Response(429, headers={"retry-after": header}))
    with pytest.raises(RateLimitError) as info:
        p.complete(ChatRequest.from_prompt("m", "x"))
    assert info.value.retry_after_s == expected


@pytest.mark.parametrize(
    ("exc", "error"),
    [
        (httpx.ReadTimeout("slow"), ProviderTimeoutError),
        (httpx.ConnectError("refused"), ProviderUnavailableError),
    ],
)
def test_transport_failures(exc: Exception, error: type[ProviderError]) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise exc

    with pytest.raises(error):
        provider(handler).complete(ChatRequest.from_prompt("m", "x"))


@pytest.mark.parametrize("body", [b"not json", b'{"choices": []}', b'{"choices": [{}]}'])
def test_malformed_responses(body: bytes) -> None:
    p = provider(lambda _: httpx.Response(200, content=body))
    with pytest.raises(ResponseFormatError):
        p.complete(ChatRequest.from_prompt("m", "x"))


def test_repr_never_contains_api_key() -> None:
    p = provider(lambda _: httpx.Response(200), key="sk-very-secret")
    assert "sk-very-secret" not in repr(p)
    assert p.name == "p"
