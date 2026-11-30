"""Unified AI Platform: one model interface, many providers, reliable routing."""

import logging

from unified_ai.circuit import CircuitBreaker, CircuitState
from unified_ai.config import PlatformConfig
from unified_ai.errors import (
    AllProvidersFailedError,
    AuthenticationError,
    ConfigurationError,
    InvalidRequestError,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
    ResponseFormatError,
    UnifiedAIError,
    UnknownRouteError,
)
from unified_ai.providers import (
    ChatModel,
    EchoProvider,
    OpenAICompatibleProvider,
    ScriptedFailureProvider,
)
from unified_ai.router import BreakerPolicy, RetryPolicy, RoutedResponse, Router, Target
from unified_ai.types import (
    Attempt,
    ChatRequest,
    ChatResponse,
    Message,
    ToolCall,
    ToolSpec,
    Usage,
)

__version__ = "0.3.0"

# Library etiquette: emit nothing unless the host application configures logging.
logging.getLogger(__name__).addHandler(logging.NullHandler())

__all__ = [
    "AllProvidersFailedError",
    "Attempt",
    "AuthenticationError",
    "BreakerPolicy",
    "ChatModel",
    "ChatRequest",
    "ChatResponse",
    "CircuitBreaker",
    "CircuitState",
    "ConfigurationError",
    "EchoProvider",
    "InvalidRequestError",
    "Message",
    "OpenAICompatibleProvider",
    "PlatformConfig",
    "ProviderError",
    "ProviderTimeoutError",
    "ProviderUnavailableError",
    "RateLimitError",
    "ResponseFormatError",
    "RetryPolicy",
    "RoutedResponse",
    "Router",
    "ScriptedFailureProvider",
    "Target",
    "ToolCall",
    "ToolSpec",
    "UnifiedAIError",
    "UnknownRouteError",
    "Usage",
    "__version__",
]
