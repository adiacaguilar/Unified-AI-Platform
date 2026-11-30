import pytest

from unified_ai import (
    ChatRequest,
    EchoProvider,
    PlatformConfig,
    ProviderUnavailableError,
    RetryPolicy,
    Router,
    ScriptedFailureProvider,
    Target,
)
from unified_ai.providers.anthropic_provider import AnthropicProvider

OPUS = Target(
    provider="a", model="claude-opus-5-5", input_usd_per_mtok=4.0, output_usd_per_mtok=20.0
)
HAIKU = Target(
    provider="b", model="claude-haiku-5-5", input_usd_per_mtok=0.10, output_usd_per_mtok=0.50
)
LOCAL = Target(provider="c", model="local")


def test_target_cost() -> None:
    assert OPUS.cost(1_000_000, 0) == pytest.approx(4.0)
    assert OPUS.cost(2_000, 500) == pytest.approx((2_000 * 4 + 500 * 20) / 1e6)
    assert LOCAL.cost(10, 10) is None


def test_successful_attempt_is_priced_and_failures_are_not() -> None:
    flaky = ScriptedFailureProvider(
        EchoProvider("a"), [lambda p: ProviderUnavailableError("x", provider=p)]
    )
    router = Router(
        {"a": flaky}, {"r": [OPUS]}, RetryPolicy(max_attempts=2, base_delay_s=0, max_delay_s=0)
    )
    routed = router.complete(ChatRequest.from_prompt("r", "one two three"))
    assert routed.attempts[0].cost_usd is None
    # echo usage: 3 prompt words, 3 completion words
    assert routed.cost_usd == pytest.approx((3 * 4 + 3 * 20) / 1e6)


def test_cost_is_none_when_unpriced() -> None:
    router = Router({"c": EchoProvider("c")}, {"r": [LOCAL]})
    assert router.complete(ChatRequest.from_prompt("r", "x")).cost_usd is None


def test_cheapest_first_reorders_and_keeps_unpriced_last() -> None:
    providers = {n: EchoProvider(n) for n in "abc"}
    router = Router(providers, {"r": [LOCAL, OPUS, HAIKU]})
    router.cheapest_first("r", prompt_tokens=2_000, completion_tokens=500)
    assert [t.model for t in router.routes["r"]] == ["claude-haiku-5-5", "claude-opus-5-5", "local"]


def test_config_builds_anthropic_provider() -> None:
    cfg = PlatformConfig.model_validate(
        {
            "providers": {"claude": {"type": "anthropic", "api_key_env": "MY_KEY"}},
            "routes": {
                "r": [
                    {
                        "provider": "claude",
                        "model": "claude-opus-5-5",
                        "input_usd_per_mtok": 4,
                        "output_usd_per_mtok": 20,
                    }
                ]
            },
        }
    )
    built = cfg.build_providers({"MY_KEY": "sk-ant-test"})
    assert isinstance(built["claude"], AnthropicProvider)
    assert built["claude"]._fallbacks == "default"
    off = PlatformConfig.model_validate(
        {
            "providers": {
                "claude": {"type": "anthropic", "refusal_fallbacks": False, "api_key_env": "K"}
            },
            "routes": {"r": [{"provider": "claude", "model": "m"}]},
        }
    )
    built_off = off.build_providers({"K": "sk-ant-test"})["claude"]
    assert built_off._fallbacks is None  # type: ignore[attr-defined]
