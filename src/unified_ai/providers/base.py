"""The single interface every model backend implements."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from unified_ai.types import ChatRequest, ChatResponse


@runtime_checkable
class ChatModel(Protocol):
    """A synchronous chat-completion backend.

    Implementations must raise a :class:`~unified_ai.errors.ProviderError` subclass for every
    failure so the router can classify it; any other exception is treated as a bug.
    """

    @property
    def name(self) -> str:
        """Stable identifier used in configuration, logs and attempt records."""

    def complete(self, request: ChatRequest) -> ChatResponse:
        """Return a completion for ``request``. ``request.model`` is the provider's model id."""
