"""Route a request across an ordered list of provider targets.

Per target: up to ``retry.max_attempts`` tries while errors are retryable, with exponential
backoff and full jitter (honouring ``Retry-After`` up to ``max_delay_s``). Then fall back to
the next target. Decision table:

=========================  =========  ===================
Error                      Retry?     Fall back?
=========================  =========  ===================
RateLimit/Timeout/5xx/IO   yes        yes, when exhausted
AuthenticationError        no         yes
ResponseFormatError        no         yes
InvalidRequestError        no         **no** — re-raised
circuit open               —          yes (target skipped)
=========================  =========  ===================
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field

from unified_ai.circuit import CircuitBreaker
from unified_ai.errors import (
    AllProvidersFailedError,
    ConfigurationError,
    InvalidRequestError,
    ProviderError,
    UnknownRouteError,
)
from unified_ai.providers.base import ChatModel
from unified_ai.types import ChatRequest, ChatResponse

logger = logging.getLogger(__name__)


class RetryPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_attempts: int = Field(default=3, ge=1, le=10)
    base_delay_s: float = Field(default=0.5, ge=0, le=60)
    max_delay_s: float = Field(default=8.0, ge=0, le=300)

    def backoff(self, attempt: int, rng: random.Random) -> float:
        """Full-jitter exponential backoff for the given 1-based attempt number."""
        ceiling = min(self.max_delay_s, self.base_delay_s * (2 ** (attempt - 1)))
        return rng.uniform(0, ceiling)


class BreakerPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    failure_threshold: int = Field(default=5, ge=1)
    reset_timeout_s: float = Field(default=30.0, gt=0)


class Target(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: str
    model: str


@dataclass(frozen=True, slots=True)
class Attempt:
    provider: str
    model: str
    ok: bool
    error: str | None = None
    latency_s: float = 0.0


@dataclass(frozen=True, slots=True)
class RoutedResponse:
    response: ChatResponse
    attempts: tuple[Attempt, ...] = field(default=())


class Router:
    def __init__(
        self,
        providers: Mapping[str, ChatModel],
        routes: Mapping[str, Sequence[Target]],
        retry: RetryPolicy | None = None,
        breaker: BreakerPolicy | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        for route, targets in routes.items():
            if not targets:
                raise ConfigurationError(f"route {route!r} has no targets")
            for t in targets:
                if t.provider not in providers:
                    raise ConfigurationError(
                        f"route {route!r} references unknown provider {t.provider!r}"
                    )
        self._providers = dict(providers)
        self._routes = {k: tuple(v) for k, v in routes.items()}
        self._retry = retry or RetryPolicy()
        bp = breaker or BreakerPolicy()
        self._breakers = {
            name: CircuitBreaker(bp.failure_threshold, bp.reset_timeout_s, clock)
            for name in providers
        }
        self._clock = clock
        self._sleep = sleep
        self._rng = rng or random.Random()  # noqa: S311 - jitter, not cryptography

    @property
    def routes(self) -> dict[str, tuple[Target, ...]]:
        return dict(self._routes)

    def breaker(self, provider: str) -> CircuitBreaker:
        return self._breakers[provider]

    def complete(self, request: ChatRequest) -> RoutedResponse:
        try:
            targets = self._routes[request.model]
        except KeyError:
            raise UnknownRouteError(f"no route named {request.model!r}") from None

        attempts: list[Attempt] = []
        for target in targets:
            breaker = self._breakers[target.provider]
            if not breaker.allow():
                attempts.append(Attempt(target.provider, target.model, False, "circuit_open"))
                continue
            response = self._try_target(target, request, breaker, attempts)
            if response is not None:
                return RoutedResponse(response, tuple(attempts))
        raise AllProvidersFailedError(request.model, attempts)

    def _try_target(
        self,
        target: Target,
        request: ChatRequest,
        breaker: CircuitBreaker,
        attempts: list[Attempt],
    ) -> ChatResponse | None:
        provider = self._providers[target.provider]
        concrete = request.model_copy(update={"model": target.model})
        for n in range(1, self._retry.max_attempts + 1):
            started = self._clock()
            try:
                response = provider.complete(concrete)
            except ProviderError as exc:
                latency = self._clock() - started
                attempts.append(
                    Attempt(target.provider, target.model, False, type(exc).__name__, latency)
                )
                breaker.record_failure()
                logger.warning(
                    "provider attempt failed",
                    extra={"provider": target.provider, "attempt": n, "error": type(exc).__name__},
                )
                if isinstance(exc, InvalidRequestError):
                    raise
                if not exc.retryable or n == self._retry.max_attempts or not breaker.allow():
                    return None
                delay = self._retry.backoff(n, self._rng)
                if exc.retry_after_s is not None:
                    delay = min(max(delay, exc.retry_after_s), self._retry.max_delay_s)
                self._sleep(delay)
                continue
            breaker.record_success()
            attempts.append(
                Attempt(target.provider, target.model, True, None, self._clock() - started)
            )
            return response
        return None  # pragma: no cover - loop always returns
