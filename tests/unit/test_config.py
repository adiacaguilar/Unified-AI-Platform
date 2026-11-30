import pathlib

import pytest

from unified_ai import ConfigurationError, EchoProvider, OpenAICompatibleProvider, PlatformConfig

EXAMPLES = pathlib.Path(__file__).resolve().parents[2] / "examples"


def write(tmp_path: pathlib.Path, text: str) -> pathlib.Path:
    path = tmp_path / "platform.toml"
    path.write_text(text)
    return path


def test_example_configs_are_valid() -> None:
    for name in ("platform.toml", "offline.toml", "gateway.toml"):
        cfg = PlatformConfig.load(EXAMPLES / name)
        assert "default" in cfg.routes


def test_api_key_resolved_from_environment_only() -> None:
    cfg = PlatformConfig.load(EXAMPLES / "platform.toml")
    providers = cfg.build_providers({"OPENAI_API_KEY": "sk-123"})
    assert isinstance(providers["openai"], OpenAICompatibleProvider)
    assert isinstance(providers["offline"], EchoProvider)
    with pytest.raises(ConfigurationError, match="OPENAI_API_KEY is not set"):
        cfg.build_providers({})


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("not = [valid", "invalid TOML"),
        ('[providers.a]\ntype = "magic"\n[[routes.r]]\nprovider="a"\nmodel="m"', "magic"),
        ('[providers.a]\ntype = "echo"\napi_key = "sk-inline"\n', "api_key"),
        (
            '[providers.a]\ntype = "openai_compatible"\nbase_url = "file:///etc/passwd"\n'
            '[[routes.r]]\nprovider="a"\nmodel="m"',
            "base_url",
        ),
    ],
)
def test_invalid_configs_are_rejected(tmp_path: pathlib.Path, text: str, match: str) -> None:
    with pytest.raises(ConfigurationError, match=match):
        PlatformConfig.load(write(tmp_path, text))


def test_route_to_undefined_provider_fails_at_build(tmp_path: pathlib.Path) -> None:
    cfg = PlatformConfig.load(
        write(tmp_path, '[providers.a]\ntype = "echo"\n[[routes.r]]\nprovider="b"\nmodel="m"')
    )
    with pytest.raises(ConfigurationError, match="unknown provider 'b'"):
        cfg.build_router()
