"""Native Claude provider built on the official ``anthropic`` SDK (``anthropic`` extra).

Mapping onto the provider-neutral contract:

* ``system`` messages are joined into the top-level ``system`` parameter;
* assistant ``tool_calls`` become ``tool_use`` content blocks, and consecutive ``tool``
  messages become ``tool_result`` blocks in a **single** user message (splitting parallel
  tool results across messages degrades the model's parallel tool use);
* only ``text`` blocks form ``content``; ``thinking`` blocks are skipped;
* ``temperature`` is **not sent**: current Claude models reject sampling parameters with a
  400, so it is ignored rather than turned into a guaranteed failure;
* the SDK's own retries are disabled (``max_retries=0``): the router owns retry, backoff,
  fallback and circuit breaking, and nested retries would multiply attempts;
* **server-side refusal fallbacks are on by default** (``refusal_fallbacks="default"``): if a
  current Claude model declines a request, the API re-runs it on a fallback model chosen by
  refusal category within the same call. ``fallback`` content blocks are skipped and
  ``ChatResponse.model`` reports the model that actually served the answer. Pass
  ``refusal_fallbacks=None`` to opt out (e.g. for models or platforms without the feature).

Credentials resolve the SDK's usual way (``ANTHROPIC_API_KEY``, ``ANTHROPIC_AUTH_TOKEN``,
an ``ant auth login`` profile) unless an explicit key is passed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import SecretStr

from unified_ai.errors import (
    AuthenticationError,
    InvalidRequestError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
    ResponseFormatError,
)
from unified_ai.types import ChatRequest, ChatResponse, Message, ToolCall, Usage

if TYPE_CHECKING:
    import anthropic

DEFAULT_MAX_TOKENS = 16_000
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def _retry_after(exc: Any) -> float | None:
    value = getattr(getattr(exc, "response", None), "headers", {}).get("retry-after")
    try:
        return max(0.0, float(value)) if value is not None else None
    except (TypeError, ValueError):
        return None


def _to_anthropic_messages(messages: tuple[Message, ...]) -> tuple[str, list[dict[str, Any]]]:
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    out: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "system":
            continue
        if m.role == "tool":
            block = {"type": "tool_result", "tool_use_id": m.tool_call_id, "content": m.content}
            prev = out[-1] if out else None
            if (
                prev
                and prev["role"] == "user"
                and isinstance(prev["content"], list)
                and all(b.get("type") == "tool_result" for b in prev["content"])
            ):
                prev["content"].append(block)  # keep parallel results in one user turn
            else:
                out.append({"role": "user", "content": [block]})
        elif m.role == "assistant" and m.tool_calls:
            blocks: list[dict[str, Any]] = (
                [{"type": "text", "text": m.content}] if m.content else []
            )
            blocks += [
                {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
                for c in m.tool_calls
            ]
            out.append({"role": "assistant", "content": blocks})
        else:
            out.append({"role": m.role, "content": m.content})
    return system, out


class AnthropicProvider:
    def __init__(
        self,
        name: str = "anthropic",
        api_key: SecretStr | None = None,
        *,
        timeout_s: float = 600.0,
        default_max_tokens: int = DEFAULT_MAX_TOKENS,
        refusal_fallbacks: Literal["default"] | None = "default",
        client: anthropic.Anthropic | None = None,
    ) -> None:
        self._fallbacks = refusal_fallbacks
        try:
            import anthropic  # noqa: PLC0415 - optional extra
        except ImportError as exc:  # pragma: no cover - exercised only without the extra
            raise ImportError("AnthropicProvider needs the 'anthropic' extra") from exc
        self._sdk = anthropic
        self._name = name
        self._max_tokens = default_max_tokens
        self._client = client or anthropic.Anthropic(
            api_key=api_key.get_secret_value() if api_key else None,
            max_retries=0,
            timeout=timeout_s,
        )

    @property
    def name(self) -> str:
        return self._name

    def __repr__(self) -> str:
        return f"AnthropicProvider(name={self._name!r})"

    def complete(self, request: ChatRequest) -> ChatResponse:
        system, messages = _to_anthropic_messages(request.messages)
        params: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens or self._max_tokens,
            "messages": messages,
        }
        if system:
            params["system"] = system
        if request.stop:
            params["stop_sequences"] = list(request.stop)
        if request.tools:
            params["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.parameters}
                for t in request.tools
            ]
        try:
            if self._fallbacks is not None:
                msg = self._client.beta.messages.create(
                    **params, betas=[FALLBACK_BETA], fallbacks=self._fallbacks
                )
            else:
                msg = self._client.messages.create(**params)
        except Exception as exc:
            raise self._classify(exc) from exc
        text, calls = [], []
        try:
            for block in msg.content:
                if block.type == "text":
                    text.append(block.text)
                elif block.type == "tool_use":
                    calls.append(
                        ToolCall(id=block.id, name=block.name, arguments=dict(block.input))
                    )
        except (TypeError, ValueError) as exc:
            raise ResponseFormatError("unexpected content block", provider=self._name) from exc
        return ChatResponse(
            provider=self._name,
            model=msg.model,
            content="".join(text),
            finish_reason=msg.stop_reason,
            tool_calls=tuple(calls),
            usage=Usage(
                prompt_tokens=msg.usage.input_tokens, completion_tokens=msg.usage.output_tokens
            ),
        )

    def _classify(self, exc: Exception) -> Exception:  # noqa: PLR0911 - one branch per class
        """Map SDK exceptions onto the taxonomy.

        Status errors are classified by **status code**, not SDK subclass: in anthropic 1.x
        ``OverloadedError`` (529), ``ServiceUnavailableError`` and ``DeadlineExceededError`` are
        siblings of ``InternalServerError``, so class-based checks silently misfile them.
        """
        sdk, name = self._sdk, self._name
        # APITimeoutError subclasses APIConnectionError in Python: check it first.
        if isinstance(exc, sdk.APITimeoutError):
            return ProviderTimeoutError("timeout", provider=name)
        if isinstance(exc, sdk.APIConnectionError):
            return ProviderUnavailableError("connection error", provider=name)
        if not isinstance(exc, sdk.APIStatusError):
            return exc  # unknown exception types are bugs: propagate unchanged
        status, msg = exc.status_code, f"HTTP {exc.status_code}"
        if status == 429:  # noqa: PLR2004
            return RateLimitError(msg, provider=name, retry_after_s=_retry_after(exc))
        if status in (401, 403):
            return AuthenticationError(msg, provider=name)
        if status in (408, 504):
            return ProviderTimeoutError(msg, provider=name)
        if status == 409 or status >= 500:  # noqa: PLR2004 - incl. 529 overloaded
            return ProviderUnavailableError(msg, provider=name, retry_after_s=_retry_after(exc))
        return InvalidRequestError(msg, provider=name)  # 400/404/413/422 and other 4xx
