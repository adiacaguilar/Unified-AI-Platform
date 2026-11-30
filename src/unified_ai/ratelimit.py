"""Thread-safe token-bucket rate limiter keyed by caller identity."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(slots=True)
class _Bucket:
    tokens: float
    updated: float


class TokenBucketLimiter:
    """``capacity`` tokens per key, refilled continuously at ``refill_per_s``.

    ``acquire`` returns 0.0 when a request may proceed, otherwise the number of seconds until
    one token will be available (suitable for a ``Retry-After`` header).
    """

    def __init__(
        self, capacity: int, refill_per_s: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        if capacity < 1 or refill_per_s <= 0:
            raise ValueError("capacity must be >= 1 and refill_per_s > 0")
        self._capacity = float(capacity)
        self._rate = refill_per_s
        self._clock = clock
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    def acquire(self, key: str) -> float:
        now = self._clock()
        with self._lock:
            b = self._buckets.get(key)
            if b is None:
                b = self._buckets[key] = _Bucket(self._capacity, now)
            b.tokens = min(self._capacity, b.tokens + (now - b.updated) * self._rate)
            b.updated = now
            if b.tokens >= 1.0:
                b.tokens -= 1.0
                return 0.0
            return (1.0 - b.tokens) / self._rate
