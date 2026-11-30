"""OpenAI-compatible HTTP gateway in front of the :class:`~unified_ai.router.Router`.

Requires the ``gateway`` extra (FastAPI). Security model:

* every ``/v1/*`` endpoint requires ``Authorization: Bearer <key>``; keys are stored only as
  SHA-256 hashes in configuration and compared in constant time;
* each key has its own token bucket (``429`` + ``Retry-After`` when exhausted);
* request bodies above ``max_body_bytes`` are rejected with ``413`` before parsing;
* prompts and completions are never logged; one access-log line per request records
  request id, key id, route, status, provider and latency.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from unified_ai.config import GatewayConfig
from unified_ai.errors import (
    AllProvidersFailedError,
    ConfigurationError,
    InvalidRequestError,
    UnknownRouteError,
)
from unified_ai.keys import match_key
from unified_ai.ratelimit import TokenBucketLimiter
from unified_ai.router import RoutedResponse, Router
from unified_ai.types import ChatRequest, Message, ToolCall, ToolSpec

logger = logging.getLogger(__name__)


# ---- OpenAI wire format (subset) ------------------------------------------------------


class _Function(BaseModel):
    name: str
    arguments: str = "{}"


class _WireToolCall(BaseModel):
    id: str
    type: Literal["function"] = "function"
    function: _Function


class _WireMessage(BaseModel):
    model_config = ConfigDict(extra="ignore")
    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = None
    tool_calls: list[_WireToolCall] | None = None
    tool_call_id: str | None = None


class _WireTool(BaseModel):
    type: Literal["function"] = "function"
    function: ToolSpec


class ChatCompletionRequest(BaseModel):
    """Accepted body. Unknown OpenAI fields are ignored; unsupported features are rejected."""

    model_config = ConfigDict(extra="ignore")

    model: str
    messages: list[_WireMessage] = Field(min_length=1)
    max_tokens: int | None = None
    temperature: float | None = None
    stop: str | list[str] | None = None
    tools: list[_WireTool] | None = None
    stream: bool = False
    n: int = 1

    def to_internal(self) -> ChatRequest:
        messages = []
        for m in self.messages:
            calls = tuple(
                ToolCall(id=c.id, name=c.function.name, arguments=json.loads(c.function.arguments))
                for c in m.tool_calls or []
            )
            messages.append(
                Message(
                    role=m.role,
                    content=m.content or "",
                    tool_calls=calls,
                    tool_call_id=m.tool_call_id,
                )
            )
        stop = (self.stop,) if isinstance(self.stop, str) else tuple(self.stop or ())
        return ChatRequest(
            model=self.model,
            messages=tuple(messages),
            max_tokens=self.max_tokens,
            temperature=self.temperature,
            stop=stop,
            tools=tuple(t.function for t in self.tools or ()),
        )


# ---- application ----------------------------------------------------------------------


def create_app(router: Router, config: GatewayConfig) -> FastAPI:
    if not config.keys and not config.allow_unauthenticated:
        raise ConfigurationError(
            "gateway has no API keys; add [gateway.keys] or set allow_unauthenticated = true"
        )
    if config.allow_unauthenticated:
        logger.warning("gateway running WITHOUT authentication")
    limiter = TokenBucketLimiter(config.burst, config.requests_per_minute / 60.0)
    app = FastAPI(title="Unified AI Gateway", docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def access_log(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = uuid.uuid4().hex
        request.state.request_id = request_id
        request.state.key_id = "-"
        started = time.perf_counter()
        declared = request.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > config.max_body_bytes:
            response: Response = JSONResponse({"error": {"message": "request too large"}}, 413)
        else:
            response = await call_next(request)
        response.headers["x-request-id"] = request_id
        logger.info(
            "request",
            extra={
                "request_id": request_id,
                "key_id": request.state.key_id,
                "path": request.url.path,
                "status": response.status_code,
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        return response

    authenticate = _Authenticator(config, limiter)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            {"error": {"message": exc.detail}}, exc.status_code, headers=exc.headers
        )

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v1/models")
    def models(_: str = Depends(authenticate)) -> dict[str, Any]:
        return {
            "object": "list",
            "data": [{"id": r, "object": "model", "owned_by": "unified-ai"} for r in router.routes],
        }

    @app.post("/v1/chat/completions")
    def chat_completions(
        body: ChatCompletionRequest, request: Request, _: str = Depends(authenticate)
    ) -> dict[str, Any]:
        if body.stream:
            raise HTTPException(400, "stream=true is not supported yet")
        if body.n != 1:
            raise HTTPException(400, "only n=1 is supported")
        try:
            routed = router.complete(body.to_internal())
        except UnknownRouteError as exc:
            raise HTTPException(404, str(exc)) from exc
        except InvalidRequestError as exc:
            raise HTTPException(400, f"upstream rejected request ({exc})") from exc
        except AllProvidersFailedError as exc:
            raise HTTPException(502, "all upstream providers failed") from exc
        except ValueError as exc:  # pydantic validation of converted request
            raise HTTPException(400, f"invalid request: {exc.__class__.__name__}") from exc
        return _openai_response(routed, body.model, request.state.request_id)

    return app


class _Authenticator:
    """FastAPI dependency: resolve the caller's key id, then apply its rate limit."""

    def __init__(self, config: GatewayConfig, limiter: TokenBucketLimiter) -> None:
        self._config = config
        self._keys = dict(config.keys)
        self._limiter = limiter

    def __call__(self, request: Request) -> str:
        key_id = self._identify(request)
        request.state.key_id = key_id
        wait = self._limiter.acquire(key_id)
        if wait > 0:
            raise HTTPException(
                429, "rate limit exceeded", headers={"Retry-After": str(max(1, round(wait)))}
            )
        return key_id

    def _identify(self, request: Request) -> str:
        if self._config.allow_unauthenticated and not self._keys:
            return "anonymous"
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        key_id = match_key(token if scheme.lower() == "bearer" else "", self._keys)
        if key_id is None:
            raise HTTPException(
                401, "invalid or missing API key", headers={"WWW-Authenticate": "Bearer"}
            )
        return key_id


def _openai_response(routed: RoutedResponse, model: str, request_id: str) -> dict[str, Any]:
    r = routed.response
    message: dict[str, Any] = {"role": "assistant", "content": r.content}
    if r.tool_calls:
        message["tool_calls"] = [
            {
                "id": c.id,
                "type": "function",
                "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
            }
            for c in r.tool_calls
        ]
    return {
        "id": f"chatcmpl-{request_id}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "message": message, "finish_reason": r.finish_reason}],
        "usage": {
            "prompt_tokens": r.usage.prompt_tokens,
            "completion_tokens": r.usage.completion_tokens,
            "total_tokens": r.usage.total_tokens,
        },
        "x_unified_ai": {
            "provider": r.provider,
            "provider_model": r.model,
            "attempts": [
                {"provider": a.provider, "ok": a.ok, "error": a.error} for a in routed.attempts
            ],
        },
    }
