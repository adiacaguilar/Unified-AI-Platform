import pytest

from tests.conftest import FakeClock
from unified_ai import CircuitBreaker, CircuitState


def test_opens_after_threshold_and_half_opens_after_timeout(clock: FakeClock) -> None:
    cb = CircuitBreaker(failure_threshold=2, reset_timeout_s=10, clock=clock)
    cb.record_failure()
    states = [cb.state]
    cb.record_failure()
    states.append(cb.state)
    assert states == [CircuitState.CLOSED, CircuitState.OPEN]
    assert not cb.allow()
    clock.advance(10)
    assert cb.state is CircuitState.HALF_OPEN


def test_half_open_admits_exactly_one_trial(clock: FakeClock) -> None:
    cb = CircuitBreaker(1, 5, clock)
    cb.record_failure()
    clock.advance(5)
    assert cb.allow()
    assert not cb.allow()  # second concurrent caller is refused


def test_successful_trial_closes(clock: FakeClock) -> None:
    cb = CircuitBreaker(1, 5, clock)
    cb.record_failure()
    clock.advance(5)
    assert cb.allow()
    cb.record_success()
    assert cb.state is CircuitState.CLOSED
    assert cb.allow()


def test_failed_trial_reopens_for_full_timeout(clock: FakeClock) -> None:
    cb = CircuitBreaker(1, 5, clock)
    cb.record_failure()
    clock.advance(5)
    assert cb.allow()
    cb.record_failure()
    assert cb.state is CircuitState.OPEN
    clock.advance(4.9)
    assert not cb.allow()
    clock.advance(0.1)
    assert cb.allow()


def test_success_resets_failure_count(clock: FakeClock) -> None:
    cb = CircuitBreaker(2, 5, clock)
    cb.record_failure()
    cb.record_success()
    cb.record_failure()
    assert cb.state is CircuitState.CLOSED


@pytest.mark.parametrize(("threshold", "timeout"), [(0, 1.0), (1, 0.0)])
def test_rejects_invalid_parameters(threshold: int, timeout: float) -> None:
    with pytest.raises(ValueError, match="failure_threshold"):
        CircuitBreaker(threshold, timeout, lambda: 0.0)
