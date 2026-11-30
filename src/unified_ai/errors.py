"""Error taxonomy. ``retryable`` drives the router's retry/fallback decisions."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from unified_ai.router import Attempt


class UnifiedAIError(Exception):
    """Base class for all errors raised by this package."""


class ProviderError(UnifiedAIError):
    """A provider call failed. Subclasses classify the failure."""

    retryable: bool = False

    def __init__(self, message: str, *, provider: str = "", retry_after_s: float | None = None):
        super().__init__(message)
        self.provider = provider
        self.retry_after_s = retry_after_s


class RateLimitError(ProviderError):
    retryable = True


class ProviderTimeoutError(ProviderError):
    retryable = True


class ProviderUnavailableError(ProviderError):
    """Connection failure or 5xx."""

    retryable = True


class AuthenticationError(ProviderError):
    """Credentials rejected. Not retryable, but another provider may still succeed."""


class InvalidRequestError(ProviderError):
    """The request itself is invalid; retrying or falling back will not help."""


class ResponseFormatError(ProviderError):
    """The provider returned a response that does not match the expected schema."""


class ConfigurationError(UnifiedAIError):
    """Platform configuration is invalid or references something undefined."""


class UnknownRouteError(UnifiedAIError):
    pass


class AllProvidersFailedError(UnifiedAIError):
    def __init__(self, route: str, attempts: Sequence[Attempt]):
        summary = ", ".join(f"{a.provider}:{a.error}" for a in attempts)
        super().__init__(f"all targets for route {route!r} failed ({summary})")
        self.route = route
        self.attempts = tuple(attempts)
