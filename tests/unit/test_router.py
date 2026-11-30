from __future__ import annotations

import random
from collections.abc import Callable

import pytest

from tests.conftest import FakeClock, SleepRecorder
from unified_ai import (
    AllProvidersFailedError,
    AuthenticationError,
    BreakerPolicy,
    ChatModel,
    ChatRequest,
    CircuitState,
    ConfigurationError,
    EchoProvider,
    InvalidRequestError,
    ProviderError,
    ProviderUnavailableError,
    RateLimitError,
    ResponseFormatError,
    RetryPolicy,
    Router,
    ScriptedFailureProvider,
    Target,
    UnknownRouteError,
)


def flaky(name: str, *errors: Callable[[str], ProviderError]) -> ScriptedFailureProvider:
    return ScriptedFailureProvider(EchoProvider(name), list(errors))


def unavailable(p: str) -> ProviderError:
    return ProviderUnavailableError("down", provider=p)


def make_router(
    providers: dict[str, ChatModel],
    order: list[str],
    *,
    clock: FakeClock,
    sleeper: SleepRecorder,
    rng: random.Random,
    retry: RetryPolicy | None = None,
    breaker: BreakerPolicy | None = None,
) -> Router:
    return Router(
        providers,
        {"default": [Target(provider=p, model=f"{p}-model") for p in order]},
        retry or RetryPolicy(max_attempts=3, base_delay_s=1.0, max_delay_s=8.0),
        breaker or BreakerPolicy(failure_threshold=100, reset_timeout_s=60),
        clock=clock,
        sleep=sleeper,
        rng=rng,
    )


def test_first_target_success_uses_concrete_model(
    clock: FakeClock, sleeper: SleepRecorder, rng: random.Random, request_: ChatRequest
) -> None:
    r = make_router({"a": EchoProvider("a")}, ["a"], clock=clock, sleeper=sleeper, rng=rng)
    routed = r.complete(request_)
    assert routed.response.content == "hello world"
    assert routed.response.model == "a-model"
    assert [(x.provider, x.ok) for x in routed.attempts] == [("a", True)]
    assert sleeper.calls == []


def test_retryable_errors_are_retried_with_bounded_backoff(
    clock: FakeClock, sleeper: SleepRecorder, rng: random.Random, request_: ChatRequest
) -> None:
    a = flaky("a", unavailable, unavailable)
    r = make_router({"a": a}, ["a"], clock=clock, sleeper=sleeper, rng=rng)
    routed = r.complete(request_)
    assert routed.response.provider == "a"
    assert a.calls == 3
    assert len(sleeper.calls) == 2
    assert 0 <= sleeper.calls[0] <= 1.0
    assert 0 <= sleeper.calls[1] <= 2.0


def test_exhausted_retries_fall_back_to_next_target(
    clock: FakeClock, sleeper: SleepRecorder, rng: random.Random, request_: ChatRequest
) -> None:
    a = flaky("a", unavailable, unavailable, unavailable)
    r = make_router(
        {"a": a, "b": EchoProvider("b")}, ["a", "b"], clock=clock, sleeper=sleeper, rng=rng
    )
    routed = r.complete(request_)
    assert routed.response.provider == "b"
    assert [(x.provider, x.error) for x in routed.attempts] == [
        ("a", "ProviderUnavailableError"),
        ("a", "ProviderUnavailableError"),
        ("a", "ProviderUnavailableError"),
        ("b", None),
    ]


@pytest.mark.parametrize(
    "error",
    [
        lambda p: AuthenticationError("401", provider=p),
        lambda p: ResponseFormatError("bad json", provider=p),
    ],
)
def test_non_retryable_provider_errors_fall_back_without_retry(
    clock: FakeClock,
    sleeper: SleepRecorder,
    rng: random.Random,
    request_: ChatRequest,
    error: Callable[[str], ProviderError],
) -> None:
    a = flaky("a", error)
    r = make_router(
        {"a": a, "b": EchoProvider("b")}, ["a", "b"], clock=clock, sleeper=sleeper, rng=rng
    )
    assert r.complete(request_).response.provider == "b"
    assert a.calls == 1
    assert sleeper.calls == []


def test_invalid_request_is_raised_without_fallback(
    clock: FakeClock, sleeper: SleepRecorder, rng: random.Random, request_: ChatRequest
) -> None:
    a = flaky("a", lambda p: InvalidRequestError("400", provider=p))
    b = flaky("b")
    r = make_router({"a": a, "b": b}, ["a", "b"], clock=clock, sleeper=sleeper, rng=rng)
    with pytest.raises(InvalidRequestError):
        r.complete(request_)
    assert b.calls == 0


def test_retry_after_is_honoured_but_capped(
    clock: FakeClock, sleeper: SleepRecorder, rng: random.Random, request_: ChatRequest
) -> None:
    a = flaky(
        "a",
        lambda p: RateLimitError("429", provider=p, retry_after_s=3.0),
        lambda p: RateLimitError("429", provider=p, retry_after_s=999.0),
    )
    r = make_router({"a": a}, ["a"], clock=clock, sleeper=sleeper, rng=rng)
    r.complete(request_)
    assert sleeper.calls[0] >= 3.0
    assert sleeper.calls[1] == 8.0


def test_all_targets_failing_raises_with_full_attempt_history(
    clock: FakeClock, sleeper: SleepRecorder, rng: random.Random, request_: ChatRequest
) -> None:
    a = flaky("a", *[unavailable] * 3)
    b = flaky("b", lambda p: AuthenticationError("403", provider=p))
    r = make_router({"a": a, "b": b}, ["a", "b"], clock=clock, sleeper=sleeper, rng=rng)
    with pytest.raises(AllProvidersFailedError) as info:
        r.complete(request_)
    assert len(info.value.attempts) == 4
    assert "b:AuthenticationError" in str(info.value)


def test_open_circuit_skips_provider_until_reset(
    clock: FakeClock, sleeper: SleepRecorder, rng: random.Random, request_: ChatRequest
) -> None:
    a = flaky("a", *[unavailable] * 10)
    r = make_router(
        {"a": a, "b": EchoProvider("b")},
        ["a", "b"],
        clock=clock,
        sleeper=sleeper,
        rng=rng,
        retry=RetryPolicy(max_attempts=5, base_delay_s=0.0, max_delay_s=0.0),
        breaker=BreakerPolicy(failure_threshold=2, reset_timeout_s=30),
    )
    first = r.complete(request_)
    assert a.calls == 2  # breaker opened mid-retry, so retries stopped early
    assert r.breaker("a").state is CircuitState.OPEN
    second = r.complete(request_)
    assert a.calls == 2  # skipped entirely
    assert second.attempts[0].error == "circuit_open"
    assert first.response.provider == second.response.provider == "b"
    clock.advance(30)
    r.complete(request_)
    assert a.calls == 3  # half-open trial


def test_unknown_route(clock: FakeClock, sleeper: SleepRecorder, rng: random.Random) -> None:
    r = make_router({"a": EchoProvider("a")}, ["a"], clock=clock, sleeper=sleeper, rng=rng)
    with pytest.raises(UnknownRouteError):
        r.complete(ChatRequest.from_prompt("nope", "x"))
    assert set(r.routes) == {"default"}


def test_router_validates_route_configuration() -> None:
    with pytest.raises(ConfigurationError, match="unknown provider"):
        Router({}, {"r": [Target(provider="ghost", model="m")]})
    with pytest.raises(ConfigurationError, match="no targets"):
        Router({}, {"r": []})


def test_backoff_is_full_jitter_and_capped() -> None:
    policy = RetryPolicy(base_delay_s=1.0, max_delay_s=4.0)
    rng = random.Random(0)
    samples = [policy.backoff(n, rng) for n in range(1, 8) for _ in range(50)]
    assert all(0.0 <= s <= 4.0 for s in samples)
    assert max(samples) > 3.0  # the cap is actually reached in practice
