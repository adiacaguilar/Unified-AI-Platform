"""Declarative platform configuration (TOML).

Secrets are never stored in the file: providers name an environment variable
(``api_key_env``) that is resolved at build time.
"""

from __future__ import annotations

import os
import pathlib
import tomllib
from collections.abc import Mapping
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from unified_ai.errors import ConfigurationError
from unified_ai.providers.base import ChatModel
from unified_ai.providers.echo import EchoProvider
from unified_ai.providers.openai_compatible import OpenAICompatibleProvider
from unified_ai.router import BreakerPolicy, RetryPolicy, Router, Target

NAME = r"^[a-z][a-z0-9_-]{0,63}$"


class EchoProviderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["echo"]
    prefix: str = ""


class OpenAICompatibleConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["openai_compatible"]
    base_url: str = Field(pattern=r"^https?://")
    api_key_env: str | None = Field(default=None, pattern=r"^[A-Z_][A-Z0-9_]*$")
    timeout_s: float = Field(default=60.0, gt=0, le=600)


class AnthropicConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["anthropic"]
    api_key_env: str | None = Field(default=None, pattern=r"^[A-Z_][A-Z0-9_]*$")
    """Optional; without it the SDK resolves credentials itself (env vars or `ant` profile)."""
    timeout_s: float = Field(default=600.0, gt=0, le=3600)


ProviderConfig = Annotated[
    EchoProviderConfig | OpenAICompatibleConfig | AnthropicConfig, Field(discriminator="type")
]


class GatewayConfig(BaseModel):
    """HTTP gateway settings. API keys are stored only as ``sha256:<hex>`` hashes."""

    model_config = ConfigDict(extra="forbid")

    keys: dict[
        Annotated[str, Field(pattern=NAME)], Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    ] = Field(default_factory=dict)
    allow_unauthenticated: bool = False
    requests_per_minute: int = Field(default=60, ge=1, le=100_000)
    burst: int = Field(default=10, ge=1, le=10_000)
    max_body_bytes: int = Field(default=1_000_000, ge=1_024, le=50_000_000)


class GatewayConfig(BaseModel):
    """HTTP gateway settings. API keys are stored only as ``sha256:<hex>`` hashes."""

    model_config = ConfigDict(extra="forbid")

    keys: dict[
        Annotated[str, Field(pattern=NAME)], Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    ] = Field(default_factory=dict)
    allow_unauthenticated: bool = False
    requests_per_minute: int = Field(default=60, ge=1, le=100_000)
    burst: int = Field(default=10, ge=1, le=10_000)
    max_body_bytes: int = Field(default=1_000_000, ge=1_024, le=50_000_000)


class PlatformConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    providers: dict[Annotated[str, Field(pattern=NAME)], ProviderConfig] = Field(min_length=1)
    routes: dict[Annotated[str, Field(pattern=NAME)], list[Target]] = Field(min_length=1)
    retry: RetryPolicy = Field(default_factory=RetryPolicy)
    breaker: BreakerPolicy = Field(default_factory=BreakerPolicy)
    gateway: GatewayConfig = Field(default_factory=GatewayConfig)

    @classmethod
    def load(cls, path: pathlib.Path) -> PlatformConfig:
        try:
            return cls.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
        except tomllib.TOMLDecodeError as exc:
            raise ConfigurationError(f"{path}: invalid TOML: {exc}") from exc
        except ValidationError as exc:
            raise ConfigurationError(f"{path}: {exc}") from exc

    def build_providers(self, environ: Mapping[str, str] | None = None) -> dict[str, ChatModel]:
        env = os.environ if environ is None else environ
        built: dict[str, ChatModel] = {}
        for name, cfg in self.providers.items():
            if isinstance(cfg, EchoProviderConfig):
                built[name] = EchoProvider(name=name, prefix=cfg.prefix)
                continue
            key: SecretStr | None = None
            if cfg.api_key_env is not None:
                if cfg.api_key_env not in env:
                    raise ConfigurationError(
                        f"provider {name!r}: environment variable {cfg.api_key_env} is not set"
                    )
                key = SecretStr(env[cfg.api_key_env])
            if isinstance(cfg, AnthropicConfig):
                from unified_ai.providers.anthropic_provider import (  # noqa: PLC0415 - optional extra
                    AnthropicProvider,
                )

                built[name] = AnthropicProvider(name, key, timeout_s=cfg.timeout_s)
            else:
                built[name] = OpenAICompatibleProvider(name, cfg.base_url, key, cfg.timeout_s)
        return built

    def build_router(self, environ: Mapping[str, str] | None = None) -> Router:
        return Router(self.build_providers(environ), self.routes, self.retry, self.breaker)
