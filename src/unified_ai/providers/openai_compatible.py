"""Client for any server exposing the OpenAI ``/v1/chat/completions`` API.

Works with OpenAI, LM Studio, vLLM, llama.cpp server, Ollama's OpenAI endpoint and others.
HTTP status codes and transport failures are mapped onto the package error taxonomy so the
router can decide whether to retry, fall back or stop.
"""

from __future__ import annotations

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
from unified_ai.types import ChatRequest, ChatResponse, Usage

logger = logging.getLogger(__name__)


class _WireMessage(BaseModel):
    content: str | None = None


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
            "messages": [m.model_dump() for m in request.messages],
        }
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
        except (ValidationError, IndexError) as exc:
            raise ResponseFormatError("unexpected response schema", provider=self._name) from exc
        usage = wire.usage or _WireUsage()
        return ChatResponse(
            provider=self._name,
            model=wire.model or request.model,
            content=choice.message.content or "",
            finish_reason=choice.finish_reason,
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
