"""B2. What does the circuit breaker buy during a hard outage, and what does it cost after?

One hour of traffic at 1 request/s (virtual time). The primary has a 1% background failure rate
and is hard down for 15 minutes (t = 600 s to 1,500 s). The backup fails 2% of calls. Two outage
shapes: every call times out after 10 s (a hung backend), or is refused in 50 ms (process down).

Compared: retry+fallback with the breaker disabled, and the same with the default breaker
(5 consecutive failures opens it, 30 s until a half-open trial).

uv run python benchmarks/b2_outage.py
"""

from __future__ import annotations

from typing import Any

from _sim import (
    NO_BREAKER,
    FaultyProvider,
    RequestOutcome,
    VirtualClock,
    make_router,
    outage,
    pct,
    run_open_loop,
    summarise,
    transient,
    write_result,
)
from unified_ai import BreakerPolicy, RetryPolicy

SEED = 20261217
DURATION_S = 3_600
OUTAGE = (600.0, 1_500.0)
RETRY = RetryPolicy(max_attempts=3, base_delay_s=0.5, max_delay_s=8.0)
RECOVERY_PHASES = 30
BREAKERS = {"no breaker": NO_BREAKER, "breaker": BreakerPolicy()}


def simulate(
    kind: str, breaker_name: str, window: tuple[float, float]
) -> tuple[list[RequestOutcome], FaultyProvider]:
    clock = VirtualClock()
    primary = FaultyProvider(
        "primary", clock, outage(*window, kind=kind, background=transient(0.01)), seed=SEED
    )
    backup = FaultyProvider("backup", clock, transient(0.02), seed=SEED + 1)
    router = make_router(
        clock,
        {"primary": primary, "backup": backup},
        ["primary", "backup"],
        retry=RETRY,
        breaker=BREAKERS[breaker_name],
        seed=SEED + 2,
    )
    return run_open_loop(router, clock, DURATION_S), primary


def recovery_s(outcomes: list[RequestOutcome], end: float) -> float | None:
    """Seconds from the end of the outage until the primary serves a request again."""
    first = next(
        (o.arrival for o in outcomes if o.arrival >= end and o.provider == "primary"), None
    )
    return None if first is None else round(first - end, 1)


def run_cell(kind: str, breaker_name: str) -> dict[str, Any]:
    outcomes, primary = simulate(kind, breaker_name, OUTAGE)
    during = [o for o in outcomes if OUTAGE[0] <= o.arrival < OUTAGE[1]]
    # Recovery lag depends on where the outage ends relative to the breaker's half-open timer,
    # so it is measured over 30 outage end times one second apart.
    lags = [
        recovery_s(simulate(kind, breaker_name, (OUTAGE[0], OUTAGE[1] + k))[0], OUTAGE[1] + k)
        for k in range(RECOVERY_PHASES)
    ]
    known = [x for x in lags if x is not None]
    return {
        "whole_hour": summarise(outcomes),
        "during_outage": summarise(during),
        "primary_calls_total": primary.calls,
        "primary_calls_during_outage": sum(o.calls_by_provider.get("primary", 0) for o in during),
        "primary_wait_s_total": round(primary.busy_s, 1),
        "recovery_s_mean": round(sum(known) / len(known), 1) if known else None,
        "recovery_s_max": max(known) if known else None,
        "recovery_unrecovered_runs": len(lags) - len(known),
    }


def main() -> None:
    cells: dict[str, dict[str, Any]] = {}
    print(
        "| outage | config | success during outage | p95 during | p99 during "
        "| calls to dead primary | recovery lag mean / max |"
    )
    print("|---|---|---|---|---|---|---|")
    for kind in ("timeout", "refused"):
        for name in BREAKERS:
            r = run_cell(kind, name)
            cells[f"{kind}/{name}"] = r
            d = r["during_outage"]
            print(
                f"| {kind} | {name} | {pct(d['success_rate'])} | {d['latency_p95_s']:.2f} s "
                f"| {d['latency_p99_s']:.2f} s | {r['primary_calls_during_outage']:,} "
                f"| {r['recovery_s_mean']} s / {r['recovery_s_max']} s |"
            )
    write_result(
        "b2_outage",
        {
            "seed": SEED,
            "duration_s": DURATION_S,
            "outage_window_s": list(OUTAGE),
            "cells": cells,
        },
    )


if __name__ == "__main__":
    main()
