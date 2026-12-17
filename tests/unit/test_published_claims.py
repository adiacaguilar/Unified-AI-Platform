"""The README's headline numbers must match the committed benchmark results and package version."""

from __future__ import annotations

import json
import pathlib
import tomllib

import unified_ai

ROOT = pathlib.Path(__file__).resolve().parents[2]
RESULTS = ROOT / "benchmarks" / "results"
README = (ROOT / "README.md").read_text(encoding="utf-8")


def _load(name: str) -> dict[str, object]:
    data: dict[str, object] = json.loads((RESULTS / f"{name}.json").read_text(encoding="utf-8"))
    return data


def _pct(x: float) -> str:
    return f"{100 * x:.2f}%"


def test_version_is_consistent() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = pyproject["project"]["version"]
    assert unified_ai.__version__ == version
    assert f"(v{version})" in README


def test_b1_headline_numbers_match_results() -> None:
    cells = _load("b1_transient_faults")["cells"]
    assert isinstance(cells, dict)
    assert _pct(cells["0.20/direct"]["success_rate"]) in README
    assert _pct(cells["0.20/retry+fallback"]["success_rate"]) in README
    assert _pct(cells["0.20/retry+fallback"]["success_ci95"][0]) in README
    assert f"{cells['0.20/retry+fallback']['provider_calls_per_request']:.2f}" in README
    assert _pct(cells["0.50/retry"]["success_rate"]) in README
    assert f"{cells['0.50/retry+fallback']['provider_calls_per_request']:.2f}" in README
    assert f"{cells['0.50/full']['provider_calls_per_request']:.2f}" in README


def test_b2_headline_numbers_match_results() -> None:
    cells = _load("b2_outage")["cells"]
    assert isinstance(cells, dict)
    no_breaker, breaker = cells["timeout/no breaker"], cells["timeout/breaker"]
    assert f"{no_breaker['during_outage']['latency_p95_s']:.1f} s" in README
    assert f"{breaker['during_outage']['latency_p95_s']:.2f} s" in README
    assert f"{no_breaker['primary_calls_during_outage']:,}" in README
    assert f"to {breaker['primary_calls_during_outage']}." in README
    assert f"{breaker['recovery_s_mean']} s later on average" in README
    assert f"(max {breaker['recovery_s_max']:.0f} s)" in README
