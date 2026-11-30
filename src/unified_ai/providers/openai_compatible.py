"""Client for any server exposing the OpenAI ``/v1/chat/completions`` API.

Works with OpenAI, LM Studio, vLLM, llama.cpp server, Ollama's OpenAI endpoint and others.
HTTP status codes and transport failures are mapped onto the package error taxonomy so the
router can decide whether to retry, fall back or stop.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
from pydantic import BaseModel, SecretStr, ValidationError

from unified_ai.errors import (
    AuthenticationError,
    InvalidRequestError,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
    ResponseFormatError,
)
from unified_ai.types import ChatRequest, ChatResponse, Message, ToolCall, Usage

logger = logging.getLogger(__name__)


class _WireFunction(BaseModel):
    name: str
    arguments: str = "{}"


class _WireToolCall(BaseModel):
    id: str
    function: _WireFunction


class _WireMessage(BaseModel):
    content: str | None = None
    tool_calls: list[_WireToolCall] | None = None


class _WireChoice(BaseModel):
    message: _WireMessage
    finish_reason: str | None = None


class _WireUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0


class _WireResponse(BaseModel):
    model: str | None = None
    choices: list[_WireChoice]
    usage: _WireUsage | None = None


def _message_to_wire(m: Message) -> dict[str, Any]:
    wire: dict[str, Any] = {"role": m.role, "content": m.content}
    if m.tool_calls:
        wire["content"] = m.content or None
        wire["tool_calls"] = [
            {
                "id": c.id,
                "type": "function",
                "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
            }
            for c in m.tool_calls
        ]
    if m.tool_call_id is not None:
        wire["tool_call_id"] = m.tool_call_id
    return wire


def _decode_tool_calls(calls: list[_WireToolCall] | None) -> tuple[ToolCall, ...]:
    decoded = []
    for c in calls or []:
        args = json.loads(c.function.arguments or "{}")
        if not isinstance(args, dict):
            raise TypeError("tool arguments must be a JSON object")
        decoded.append(ToolCall(id=c.id, name=c.function.name, arguments=args))
    return tuple(decoded)


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after")
    try:
        return max(0.0, float(value)) if value is not None else None
    except ValueError:
        return None  # HTTP-date form is not supported; fall back to computed backoff


class OpenAICompatibleProvider:
    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: SecretStr | None = None,
        timeout_s: float = 60.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._name = name
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._client = client or httpx.Client(timeout=timeout_s)

    @property
    def name(self) -> str:
        return self._name

    def __repr__(self) -> str:  # never include the key
        return f"OpenAICompatibleProvider(name={self._name!r}, base_url={self._base_url!r})"

    def complete(self, request: ChatRequest) -> ChatResponse:
        body: dict[str, Any] = {
            "model": request.model,
            "messages": [_message_to_wire(m) for m in request.messages],
        }
        if request.tools:
            body["tools"] = [
                {"type": "function", "function": t.model_dump()} for t in request.tools
            ]
        if request.max_tokens is not None:
            body["max_tokens"] = request.max_tokens
        if request.temperature is not None:
            body["temperature"] = request.temperature
        if request.stop:
            body["stop"] = list(request.stop)
        headers = {"content-type": "application/json"}
        if self._api_key is not None:
            headers["authorization"] = f"Bearer {self._api_key.get_secret_value()}"

        try:
            response = self._client.post(
                f"{self._base_url}/chat/completions", json=body, headers=headers
            )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(f"timeout: {exc}", provider=self._name) from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError(f"transport: {exc}", provider=self._name) from exc

        if response.status_code >= 400:  # noqa: PLR2004
            raise self._classify(response)
        try:
            wire = _WireResponse.model_validate_json(response.content)
            choice = wire.choices[0]
            tool_calls = _decode_tool_calls(choice.message.tool_calls)
        except (ValidationError, IndexError, ValueError, TypeError) as exc:
            raise ResponseFormatError("unexpected response schema", provider=self._name) from exc
        usage = wire.usage or _WireUsage()
        return ChatResponse(
            provider=self._name,
            model=wire.model or request.model,
            content=choice.message.content or "",
            finish_reason=choice.finish_reason,
            tool_calls=tool_calls,
            usage=Usage(
                prompt_tokens=usage.prompt_tokens, completion_tokens=usage.completion_tokens
            ),
        )

    def _classify(self, response: httpx.Response) -> ProviderError:
        status = response.status_code
        # Response bodies can echo prompt content; only the status is put in the message.
        msg = f"HTTP {status}"
        if status in (401, 403):
            return AuthenticationError(msg, provider=self._name)
        if status == 429:  # noqa: PLR2004
            return RateLimitError(msg, provider=self._name, retry_after_s=_retry_after(response))
        if status in (408, 504):
            return ProviderTimeoutError(msg, provider=self._name)
        if status >= 500:  # noqa: PLR2004
            return ProviderUnavailableError(
                msg, provider=self._name, retry_after_s=_retry_after(response)
            )
        return InvalidRequestError(msg, provider=self._name)
