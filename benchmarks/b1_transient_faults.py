"""B1. What does each reliability layer buy under independent transient failures?

The primary provider fails a fraction of calls with a fast 503; the backup fails 2%. Four
router configurations serve the same 10,000-request arrival stream (1 request/s, virtual time):

- direct:          primary only, 1 attempt (what an app without a router does)
- retry:           primary only, up to 3 attempts with full-jitter backoff
- retry+fallback:  primary then backup, 3 attempts each, breaker disabled
- full:            retry + fallback + circuit breaker (defaults: 5 failures, 30 s reset)

uv run python benchmarks/b1_transient_faults.py
"""

from __future__ import annotations

from typing import Any

from _sim import (
    NO_BREAKER,
    FaultyProvider,
    VirtualClock,
    make_router,
    pct,
    run_open_loop,
    summarise,
    transient,
    write_result,
)
from unified_ai import BreakerPolicy, RetryPolicy

N = 10_000
SEED = 20261217
PRIMARY_RATES = (0.01, 0.05, 0.20, 0.50)
BACKUP_RATE = 0.02

ONE = RetryPolicy(max_attempts=1)
THREE = RetryPolicy(max_attempts=3, base_delay_s=0.5, max_delay_s=8.0)
CONFIGS: dict[str, tuple[list[str], RetryPolicy, BreakerPolicy]] = {
    "direct": (["primary"], ONE, NO_BREAKER),
    "retry": (["primary"], THREE, NO_BREAKER),
    "retry+fallback": (["primary", "backup"], THREE, NO_BREAKER),
    "full": (["primary", "backup"], THREE, BreakerPolicy()),
}


def run_cell(rate: float, config: str) -> dict[str, Any]:
    targets, retry, breaker = CONFIGS[config]
    clock = VirtualClock()
    providers = {
        "primary": FaultyProvider("primary", clock, transient(rate), seed=SEED),
        "backup": FaultyProvider("backup", clock, transient(BACKUP_RATE), seed=SEED + 1),
    }
    router = make_router(clock, providers, targets, retry=retry, breaker=breaker, seed=SEED + 2)
    outcomes = run_open_loop(router, clock, N)
    summary = summarise(outcomes)
    summary["served_by_backup"] = sum(o.provider == "backup" for o in outcomes)
    return summary


def main() -> None:
    cells: dict[str, dict[str, Any]] = {}
    print("| primary failure rate | config | success (95% CI) | calls/request | p50 | p95 | p99 |")
    print("|---|---|---|---|---|---|---|")
    for rate in PRIMARY_RATES:
        for config in CONFIGS:
            s = run_cell(rate, config)
            cells[f"{rate:.2f}/{config}"] = s
            lo, hi = s["success_ci95"]
            print(
                f"| {rate:.0%} | {config} | {pct(s['success_rate'])} ({pct(lo)} to {pct(hi)}) "
                f"| {s['provider_calls_per_request']:.3f} | {s['latency_p50_s']:.2f} s "
                f"| {s['latency_p95_s']:.2f} s | {s['latency_p99_s']:.2f} s |"
            )
    write_result(
        "b1_transient_faults",
        {
            "requests_per_cell": N,
            "seed": SEED,
            "backup_failure_rate": BACKUP_RATE,
            "cells": cells,
        },
    )


if __name__ == "__main__":
    main()
