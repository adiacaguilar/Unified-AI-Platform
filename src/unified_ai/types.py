"""Provider-neutral request/response contract shared by every provider and the router."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["system", "user", "assistant"]


class Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Role
    content: str = Field(max_length=1_000_000)


class ChatRequest(BaseModel):
    """A chat completion request addressed to a *route* (or, for direct calls, a model)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    model: str = Field(min_length=1, max_length=200)
    messages: tuple[Message, ...] = Field(min_length=1, max_length=1_000)
    max_tokens: int | None = Field(default=None, ge=1, le=1_000_000)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    stop: tuple[str, ...] = Field(default=(), max_length=8)

    @classmethod
    def from_prompt(cls, model: str, prompt: str, system: str | None = None) -> ChatRequest:
        msgs = [Message(role="system", content=system)] if system else []
        msgs.append(Message(role="user", content=prompt))
        return cls(model=model, messages=tuple(msgs))


class Usage(BaseModel):
    model_config = ConfigDict(frozen=True)

    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class ChatResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    provider: str
    model: str
    content: str
    finish_reason: str | None = None
    usage: Usage = Field(default_factory=Usage)


@dataclass(frozen=True, slots=True)
class Attempt:
    """One provider call made while serving a routed request."""

    provider: str
    model: str
    ok: bool
    error: str | None = None
    latency_s: float = 0.0
