"""Provider-neutral request/response contract shared by every provider and the router."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Role = Literal["system", "user", "assistant", "tool"]
TOOL_NAME = r"^[a-zA-Z0-9_-]{1,64}$"


def _empty_object_schema() -> dict[str, Any]:
    return {"type": "object", "properties": {}}


class ToolSpec(BaseModel):
    """A function the model may call. ``parameters`` is a JSON Schema object."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(pattern=TOOL_NAME)
    description: str = Field(default="", max_length=4_000)
    parameters: dict[str, Any] = Field(default_factory=_empty_object_schema)


class ToolCall(BaseModel):
    """A model's request to call a tool. ``arguments`` is already JSON-decoded."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1, max_length=200)
    name: str = Field(pattern=TOOL_NAME)
    arguments: dict[str, Any] = Field(default_factory=dict)


class Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Role
    content: str = Field(default="", max_length=1_000_000)
    tool_calls: tuple[ToolCall, ...] = Field(default=(), max_length=128)
    tool_call_id: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _role_rules(self) -> Message:
        if self.tool_calls and self.role != "assistant":
            raise ValueError("only assistant messages may carry tool_calls")
        if (self.role == "tool") != (self.tool_call_id is not None):
            raise ValueError("tool_call_id is required for, and only allowed on, role='tool'")
        return self


class ChatRequest(BaseModel):
    """A chat completion request addressed to a *route* (or, for direct calls, a model)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    model: str = Field(min_length=1, max_length=200)
    messages: tuple[Message, ...] = Field(min_length=1, max_length=1_000)
    max_tokens: int | None = Field(default=None, ge=1, le=1_000_000)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    stop: tuple[str, ...] = Field(default=(), max_length=8)
    tools: tuple[ToolSpec, ...] = Field(default=(), max_length=128)

    @model_validator(mode="after")
    def _unique_tools(self) -> ChatRequest:
        names = [t.name for t in self.tools]
        if len(names) != len(set(names)):
            raise ValueError("tool names must be unique")
        return self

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
    tool_calls: tuple[ToolCall, ...] = ()


@dataclass(frozen=True, slots=True)
class Attempt:
    """One provider call made while serving a routed request."""

    provider: str
    model: str
    ok: bool
    error: str | None = None
    latency_s: float = 0.0
    cost_usd: float | None = None
