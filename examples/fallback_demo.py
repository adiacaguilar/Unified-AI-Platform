"""Show retry, fallback and circuit-breaking with in-process fault injection (no network).

uv run python examples/fallback_demo.py
"""

from unified_ai import (
    BreakerPolicy,
    ChatRequest,
    EchoProvider,
    ProviderError,
    ProviderUnavailableError,
    RetryPolicy,
    Router,
    ScriptedFailureProvider,
    Target,
)


def outage(provider: str) -> ProviderError:
    return ProviderUnavailableError("simulated outage", provider=provider)


primary = ScriptedFailureProvider(EchoProvider("primary"), [outage] * 6)
router = Router(
    {"primary": primary, "backup": EchoProvider("backup", prefix="[backup] ")},
    {"chat": [Target(provider="primary", model="big"), Target(provider="backup", model="small")]},
    RetryPolicy(max_attempts=2, base_delay_s=0.05, max_delay_s=0.1),
    BreakerPolicy(failure_threshold=3, reset_timeout_s=60),
)

for i in range(3):
    routed = router.complete(ChatRequest.from_prompt("chat", f"request {i}"))
    trail = " -> ".join(f"{a.provider}:{'ok' if a.ok else a.error}" for a in routed.attempts)
    print(f"{routed.response.content:<22} via {trail}")

print(f"primary breaker: {router.breaker('primary').state}, primary calls: {primary.calls}")
