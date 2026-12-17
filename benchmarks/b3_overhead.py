"""B3. How much latency does the router itself add? (wall clock, machine-dependent)

Times ``EchoProvider.complete`` called directly against the same call made through
``Router.complete`` (route lookup, breaker check, request copy, attempt record). Reported as the
median of 7 repeats of 20,000 calls each. Unlike B1 and B2 this depends on the machine, so CI
does not compare it with the committed result.

uv run python benchmarks/b3_overhead.py
"""

from __future__ import annotations

import platform
import statistics
import sys
import time
from collections.abc import Callable

from _sim import write_result
from unified_ai import ChatRequest, EchoProvider, Router, Target

CALLS = 20_000
REPEATS = 7


def per_call_us(call: Callable[[ChatRequest], object], request: ChatRequest) -> float:
    runs = []
    for _ in range(REPEATS):
        start = time.perf_counter()
        for _ in range(CALLS):
            call(request)
        runs.append((time.perf_counter() - start) / CALLS * 1e6)
    return statistics.median(runs)


def main() -> None:
    echo = EchoProvider("echo")
    router = Router({"echo": echo}, {"chat": [Target(provider="echo", model="m")]})
    request = ChatRequest.from_prompt("chat", "ping")
    direct = per_call_us(echo.complete, request)
    routed = per_call_us(router.complete, request)
    print(f"direct provider call: {direct:.1f} µs")
    print(f"through the router:   {routed:.1f} µs")
    print(f"router overhead:      {routed - direct:.1f} µs per request")
    write_result(
        "b3_overhead_local",
        {
            "direct_us": round(direct, 1),
            "routed_us": round(routed, 1),
            "overhead_us": round(routed - direct, 1),
            "python": sys.version.split()[0],
            "machine": f"{platform.system()} {platform.machine()}",
            "calls_per_repeat": CALLS,
            "repeats": REPEATS,
        },
    )


if __name__ == "__main__":
    main()
