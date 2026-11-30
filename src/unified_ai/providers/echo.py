"""Deterministic in-process providers for tests, demos and offline development."""

from __future__ import annotations

from collections.abc import Callable

from unified_ai.errors import ProviderError
from unified_ai.types import ChatRequest, ChatResponse, Usage


class EchoProvider:
    """Replies with the last user message. Token counts are whitespace word counts."""

    def __init__(self, name: str = "echo", prefix: str = "") -> None:
        self._name = name
        self._prefix = prefix

    @property
    def name(self) -> str:
        return self._name

    def complete(self, request: ChatRequest) -> ChatResponse:
        last_user = next((m.content for m in reversed(request.messages) if m.role == "user"), "")
        content = self._prefix + last_user
        prompt_words = sum(len(m.content.split()) for m in request.messages)
        return ChatResponse(
            provider=self._name,
            model=request.model,
            content=content,
            finish_reason="stop",
            usage=Usage(prompt_tokens=prompt_words, completion_tokens=len(content.split())),
        )


class ScriptedFailureProvider:
    """Raises the given errors in order, then delegates. Used to exercise reliability paths."""

    def __init__(self, inner: EchoProvider, failures: list[Callable[[str], ProviderError]]) -> None:
        self._inner = inner
        self._failures = list(failures)
        self.calls = 0

    @property
    def name(self) -> str:
        return self._inner.name

    def complete(self, request: ChatRequest) -> ChatResponse:
        self.calls += 1
        if self._failures:
            raise self._failures.pop(0)(self.name)
        return self._inner.complete(request)
