"""Virtual-time fault-injection harness shared by the benchmark scripts.

The real ``Router`` runs unchanged. Only its ``clock`` and ``sleep`` are replaced by a virtual
clock, and providers are replaced by ``FaultyProvider``, which decides from a seeded RNG whether
each call succeeds and how long it takes. Results are therefore bit-for-bit reproducible and a
benchmark of 10,000 requests runs in about a second.
"""

from __future__ import annotations

import json
import math
import pathlib
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from unified_ai import (
    AllProvidersFailedError,
    BreakerPolicy,
    ChatRequest,
    ChatResponse,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RetryPolicy,
    Router,
    Target,
    Usage,
)

ROOT = pathlib.Path(__file__).resolve().parent
RESULTS = ROOT / "results"

# Latency model (seconds). Named so the README can quote them.
SUCCESS_MEDIAN_S = 0.8  # log-normal around this, sigma 0.3
SUCCESS_SIGMA = 0.3
FAST_FAILURE_S = 0.2  # 429 / 5xx returned quickly
TIMEOUT_S = 10.0  # client-side request timeout during a hard outage
REFUSED_S = 0.05  # connection refused (server process down)

NO_BREAKER = BreakerPolicy(failure_threshold=10**9, reset_timeout_s=1.0)


class VirtualClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


# Given the virtual time of a call, return None for success or (error factory, latency_s).
FaultModel = Callable[[float, random.Random], tuple[Callable[[str], ProviderError], float] | None]


class FaultyProvider:
    def __init__(self, name: str, clock: VirtualClock, faults: FaultModel, seed: int) -> None:
        self._name = name
        self._clock = clock
        self._faults = faults
        self._rng = random.Random(seed)
        self.calls = 0
        self.busy_s = 0.0  # virtual time callers spent waiting on this provider

    @property
    def name(self) -> str:
        return self._name

    def complete(self, request: ChatRequest) -> ChatResponse:
        self.calls += 1
        fault = self._faults(self._clock.now, self._rng)
        if fault is not None:
            make_error, latency = fault
            self._clock.now += latency
            self.busy_s += latency
            raise make_error(self._name)
        latency = self._rng.lognormvariate(math.log(SUCCESS_MEDIAN_S), SUCCESS_SIGMA)
        self._clock.now += latency
        self.busy_s += latency
        return ChatResponse(
            provider=self._name,
            model=request.model,
            content="ok",
            finish_reason="stop",
            usage=Usage(prompt_tokens=10, completion_tokens=10),
        )


def transient(rate: float) -> FaultModel:
    """Independent fast 5xx failures with probability ``rate`` per call."""

    def model(_t: float, rng: random.Random) -> tuple[Callable[[str], ProviderError], float] | None:
        if rng.random() < rate:
            return (lambda p: ProviderUnavailableError("503", provider=p)), FAST_FAILURE_S
        return None

    return model


def outage(start: float, end: float, *, kind: str, background: FaultModel) -> FaultModel:
    """Hard outage in [start, end): every call times out (``kind='timeout'``) or is refused."""

    def model(t: float, rng: random.Random) -> tuple[Callable[[str], ProviderError], float] | None:
        if start <= t < end:
            if kind == "timeout":
                return (lambda p: ProviderTimeoutError("timeout", provider=p)), TIMEOUT_S
            return (lambda p: ProviderUnavailableError("refused", provider=p)), REFUSED_S
        return background(t, rng)

    return model


@dataclass
class RequestOutcome:
    arrival: float
    ok: bool
    provider: str | None
    latency_s: float
    calls: int
    calls_by_provider: dict[str, int]


def _calls(attempts: Sequence[Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for a in attempts:
        if a.error != "circuit_open":
            counts[a.provider] = counts.get(a.provider, 0) + 1
    return counts


def run_open_loop(
    router: Router, clock: VirtualClock, n: int, interval_s: float = 1.0
) -> list[RequestOutcome]:
    """Issue ``n`` requests at fixed arrival times, one at a time, each starting on arrival.

    Requests are served in arrival order and the clock is reset to each arrival time, so a slow
    request does not delay the next one (open loop). Breaker state is updated in arrival order,
    which approximates a concurrent client.
    """
    out: list[RequestOutcome] = []
    request = ChatRequest.from_prompt("chat", "ping")
    for i in range(n):
        arrival = i * interval_s
        clock.now = arrival
        try:
            routed = router.complete(request)
            c = _calls(routed.attempts)
            out.append(
                RequestOutcome(
                    arrival, True, routed.response.provider, clock.now - arrival, sum(c.values()), c
                )
            )
        except AllProvidersFailedError as exc:
            c = _calls(exc.attempts)
            out.append(
                RequestOutcome(arrival, False, None, clock.now - arrival, sum(c.values()), c)
            )
    return out


def make_router(
    clock: VirtualClock,
    providers: dict[str, FaultyProvider],
    targets: list[str],
    *,
    retry: RetryPolicy,
    breaker: BreakerPolicy,
    seed: int,
) -> Router:
    return Router(
        providers=dict(providers),
        routes={"chat": [Target(provider=p, model="m") for p in targets]},
        retry=retry,
        breaker=breaker,
        clock=clock,
        sleep=clock.sleep,
        rng=random.Random(seed),
    )


def wilson(successes: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def percentile(values: Sequence[float], q: float) -> float:
    """Nearest-rank percentile."""
    if not values:
        return float("nan")
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]


def summarise(outcomes: Sequence[RequestOutcome]) -> dict[str, Any]:
    n = len(outcomes)
    ok = sum(o.ok for o in outcomes)
    lo, hi = wilson(ok, n)
    lat = [o.latency_s for o in outcomes]
    return {
        "requests": n,
        "succeeded": ok,
        "success_rate": round(ok / n, 6) if n else None,
        "success_ci95": [round(lo, 6), round(hi, 6)],
        "provider_calls_per_request": round(sum(o.calls for o in outcomes) / n, 4) if n else None,
        "latency_p50_s": round(percentile(lat, 50), 3),
        "latency_p95_s": round(percentile(lat, 95), 3),
        "latency_p99_s": round(percentile(lat, 99), 3),
    }


def write_result(name: str, payload: dict[str, Any]) -> pathlib.Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{name}.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def pct(x: float) -> str:
    return f"{100 * x:.2f}%"
