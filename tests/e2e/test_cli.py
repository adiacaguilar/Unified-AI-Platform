import json
import os
import pathlib
import subprocess
import sys

from unified_ai import __version__

EXAMPLES = pathlib.Path(__file__).resolve().parents[2] / "examples"


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "unified_ai", *args],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=dict(os.environ),
    )


def test_version() -> None:
    assert run("--version").stdout.strip() == f"unified-ai {__version__}"


def test_chat_falls_back_when_primary_is_unreachable() -> None:
    proc = run("--config", str(EXAMPLES / "offline.toml"), "chat", "hello there")
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["content"] == "hello there"
    assert out["provider"] == "offline"
    assert [a["provider"] for a in out["attempts"]] == ["primary", "primary", "offline"]
    assert out["attempts"][0]["error"] == "ProviderUnavailableError"


def test_routes_lists_targets() -> None:
    proc = run("--config", str(EXAMPLES / "platform.toml"), "routes")
    assert json.loads(proc.stdout)["default"][0] == {"provider": "local", "model": "qwen3-8b"}


def test_errors_exit_1_with_message(tmp_path: pathlib.Path) -> None:
    missing = run("--config", str(tmp_path / "none.toml"), "routes")
    assert missing.returncode == 1
    assert "not found" in missing.stderr
    unknown = run("--config", str(EXAMPLES / "offline.toml"), "chat", "x", "--route", "nope")
    assert unknown.returncode == 1
    assert "no route named 'nope'" in unknown.stderr


def test_hash_key_reads_stdin() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "unified_ai", "hash-key"],
        input="sk-demo\n",
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env=dict(os.environ),
    )
    assert proc.returncode == 0
    assert proc.stdout.strip().startswith("sha256:")
    empty = subprocess.run(
        [sys.executable, "-m", "unified_ai", "hash-key"],
        input="\n",
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env=dict(os.environ),
    )
    assert empty.returncode == 1


def test_serve_refuses_to_start_without_keys() -> None:
    proc = run("--config", str(EXAMPLES / "offline.toml"), "serve")
    assert proc.returncode == 1
    assert "no API keys" in proc.stderr
