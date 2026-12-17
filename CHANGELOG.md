# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow SemVer (pre-1.0: minor
versions may break APIs).

## [0.4.0] - 2026-12-17
### Added
- `benchmarks/`: reliability benchmarks that drive the real `Router` with seeded fault injection in virtual time. B1 (transient failures, 4 router configurations × 4 failure rates), B2 (15-minute hard outage, with and without circuit breaker, including recovery lag), B3 (router overhead, wall clock). Results committed in `benchmarks/results/`; "Measured results" section in the README.
- CI job that re-runs B1 and B2 and fails if the committed results change.
- Release workflow: on a `v*` tag, checks the tag matches the package version, tests, builds, smoke-tests the wheel and attaches it to a GitHub release.
- Terminal demo (`demo/demo.sh`, `demo/demo.cast`).
- Test that the README's headline numbers match the committed benchmark results.

## [0.3.0] - 2026-11-30
### Added
- `AnthropicProvider` (`anthropic` extra) and `type = "anthropic"` config, with server-side refusal fallbacks on by default (`refusal_fallbacks`).
- `Target.input_usd_per_mtok` / `output_usd_per_mtok`, `Attempt.cost_usd`, `RoutedResponse.cost_usd`, `Router.cheapest_first`.
### Changed
- `unified-ai routes` omits unset target fields.

## [0.2.0] - 2026-11-30
### Added
- Tool calling: `ToolSpec`, `ToolCall`, `tool` role, `ChatRequest.tools`, `ChatResponse.tool_calls`; OpenAI wire mapping in both directions.
- OpenAI-compatible HTTP gateway (`[gateway]` extra, `unified-ai serve`): hashed API keys, constant-time matching, per-key token-bucket rate limits, body-size limit, error mapping, request ids, JSON access log.
- `unified-ai hash-key`; `[gateway]` config section.
- Dockerfile (non-root) and a container workflow (build, hardened run, smoke test, Trivy scan).
- `examples/tool_calling_live.py`, `examples/gateway.toml`.
### Changed
- Test runs treat warnings as errors.
### Security
- Malformed tool-call arguments from providers are rejected as `ResponseFormatError`.

## [0.1.0] - 2026-11-30
### Added
- `ChatModel` contract, error taxonomy, OpenAI-compatible provider, router with retries/backoff/fallback/circuit breakers, TOML config, CLI.
