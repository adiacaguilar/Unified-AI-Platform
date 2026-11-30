# Roadmap

Items move to ✅ only when implemented and tested.

## Phase 1 — Engineering foundation ✅
- ✅ `ChatModel` contract, error taxonomy, OpenAI-compatible provider
- ✅ Router with retry/backoff/Retry-After/fallback and circuit breakers
- ✅ TOML configuration and CLI
- ✅ CI (lint, strict types, tests on 3.12/3.13, build smoke, pip-audit, dependency review, CodeQL)

## Phase 2 — Gateway 🔜
- Streaming and tool/function calling in the contract
- Async router
- FastAPI gateway exposing an OpenAI-compatible endpoint, with API-key auth and per-tenant rate limits

## Phase 3 — Production readiness ⏳
- Native Anthropic and Gemini providers
- OpenTelemetry traces and metrics per attempt
- Cost-aware and latency-aware routing policies
