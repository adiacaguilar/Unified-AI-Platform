import pytest

from tests.conftest import FakeClock
from unified_ai.keys import hash_key, match_key
from unified_ai.ratelimit import TokenBucketLimiter


def test_burst_then_refill(clock: FakeClock) -> None:
    rl = TokenBucketLimiter(capacity=2, refill_per_s=1.0, clock=clock)
    assert rl.acquire("k") == 0.0
    assert rl.acquire("k") == 0.0
    assert rl.acquire("k") == pytest.approx(1.0)
    clock.advance(0.5)
    assert rl.acquire("k") == pytest.approx(0.5)
    clock.advance(0.5)
    assert rl.acquire("k") == 0.0


def test_keys_are_isolated_and_capacity_caps_refill(clock: FakeClock) -> None:
    rl = TokenBucketLimiter(capacity=1, refill_per_s=10.0, clock=clock)
    assert rl.acquire("a") == 0.0
    assert rl.acquire("b") == 0.0
    clock.advance(100)
    assert rl.acquire("a") == 0.0
    assert rl.acquire("a") > 0  # refill never exceeds capacity


@pytest.mark.parametrize(("cap", "rate"), [(0, 1.0), (1, 0.0)])
def test_invalid_limiter_parameters(cap: int, rate: float) -> None:
    with pytest.raises(ValueError, match="capacity"):
        TokenBucketLimiter(cap, rate)


def test_key_hashing_and_matching() -> None:
    stored = {"alice": hash_key("sk-alice"), "bob": hash_key("sk-bob")}
    assert stored["alice"].startswith("sha256:")
    assert len(stored["alice"]) == 7 + 64
    assert match_key("sk-bob", stored) == "bob"
    assert match_key("sk-eve", stored) is None
    assert match_key("", stored) is None
