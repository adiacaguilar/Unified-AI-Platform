# Roadmap

Items move to ✅ only when implemented and tested.

## Phase 1 — Engineering foundation ✅
- ✅ `ChatModel` contract, error taxonomy, OpenAI-compatible provider
- ✅ Router with retry/backoff/Retry-After/fallback and circuit breakers
- ✅ TOML configuration and CLI
- ✅ CI (lint, strict types, tests on 3.12/3.13, build smoke, pip-audit, dependency review, CodeQL)

## Phase 2 — Gateway ✅ (v0.2.0)
- ✅ Tool/function calling in the contract and the OpenAI-compatible provider
- ✅ FastAPI gateway with OpenAI-compatible endpoints, hashed API keys, per-key rate limits, size limits, JSON access log
- ✅ Container image with CI smoke test and vulnerability scan

## Phase 3 — Production readiness ✅ (v0.3.0)
- ✅ Native Claude provider on the official SDK, with server-side refusal fallbacks on by default
- ✅ Cost-aware routing (per-target prices, cost per attempt/request, cheapest-first ordering)

## Phase 4 — Measured ✅ (v0.4.0)
- ✅ Reliability benchmarks (fault injection in virtual time) with results checked in CI

## Future (unscheduled)
- Benchmarks against live providers; gateway throughput
- Streaming and an async router
- OpenTelemetry traces and metrics per attempt
- Shared (multi-replica) rate-limit and breaker state
- Gemini provider
