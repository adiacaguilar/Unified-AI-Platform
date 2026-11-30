# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow SemVer (pre-1.0: minor
versions may break APIs).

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
