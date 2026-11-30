# Unified AI Platform

[![CI](https://github.com/adiacaguilar/Unified-AI-Platform/actions/workflows/ci.yml/badge.svg)](https://github.com/adiacaguilar/Unified-AI-Platform/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

**One model interface, many providers, reliable routing.** Applications call a named *route*;
the platform resolves it to an ordered list of provider/model targets and handles retries,
backoff, `Retry-After`, fallback and circuit breaking, recording every attempt it made.

> **Status: pre-alpha (v0.1.0).** The provider contract, an OpenAI-compatible HTTP provider, the
> reliability router and TOML configuration are implemented and tested. Streaming, tool calling,
> async and an HTTP gateway are not. See [Implementation status](#implementation-status).

## The engineering problem

Model backends fail in many different ways: rate limits, timeouts, 5xx errors, bad credentials,
malformed responses, or a local server that simply isn't running. Each one calls for a different
response:

| Failure | Right response |
|---|---|
| 429 / timeout / 5xx / connection refused | Retry with jittered exponential backoff, honour `Retry-After`, then fall back |
| 401 / 403 | Don't retry this provider; another provider may still work |
| 400 / 404 / 422 | Stop. The request is wrong and every provider will reject it |
| A provider keeps failing | Stop sending traffic (open circuit) and probe it later |

Hard-coding this in every application leads to duplicated, inconsistent and untested logic. This
project puts it in one tested place, behind a provider-neutral contract.

## Core capabilities

- **`ChatModel` protocol** — the single interface every backend implements.
- **`OpenAICompatibleProvider`** — OpenAI, LM Studio, vLLM, llama.cpp server, Ollama (OpenAI API).
- **Error taxonomy** — every HTTP status / transport failure classified as retryable or not.
- **Router** — ordered fallback, bounded full-jitter backoff, `Retry-After` (capped), per-provider circuit breakers, full attempt trail.
- **TOML config** — providers, routes, retry and breaker policy; secrets only by env-var reference.
- **Offline providers** — `EchoProvider` and `ScriptedFailureProvider` for deterministic tests and demos.

## Implementation status

| Component | Status |
|---|---|
| Request/response contract, error taxonomy | ✅ Implemented, tested |
| OpenAI-compatible HTTP provider | ✅ Implemented, tested (mock transport + real local HTTP server) |
| Router: retry, backoff, Retry-After, fallback | ✅ Implemented, tested |
| Circuit breaker (closed/open/half-open) | ✅ Implemented, tested |
| TOML configuration + CLI | ✅ Implemented, e2e-tested |
| Streaming responses, tool/function calling | ⏳ Planned |
| Async API, HTTP gateway (FastAPI), auth, rate limiting | ⏳ Planned |
| Native Anthropic / Gemini providers | ⏳ Planned |

## Architecture

```mermaid
flowchart LR
    App -->|ChatRequest model=route| R[Router]
    R -->|route lookup| T[Targets: provider + model, ordered]
    R --> CB{Circuit breaker<br/>per provider}
    CB -->|closed / half-open| P1[Provider A]
    CB -->|open: skip| P2[Provider B]
    P1 -->|ChatResponse or ProviderError| R
    R -->|RoutedResponse + attempts| App
```

Details: **[ARCHITECTURE.md](ARCHITECTURE.md)**.

## Technology stack

Python 3.12+ · Pydantic v2 · httpx · stdlib `tomllib` · uv · Ruff · mypy (strict) · pytest · GitHub Actions · CodeQL

## Installation

```bash
git clone https://github.com/adiacaguilar/Unified-AI-Platform.git
cd Unified-AI-Platform
uv sync
```

## Quick start

Fully offline. The primary target points at a closed port, so you can watch it retry and then fall back:

```bash
uv run unified-ai --config examples/offline.toml chat "hello there"
```

Against a local model server (e.g. LM Studio on `127.0.0.1:1234`), edit the model id in
`examples/platform.toml` and run:

```bash
uv run unified-ai --config examples/platform.toml chat "Explain circuit breakers in one sentence."
```

## Runnable example

```python
from unified_ai import (
    ChatRequest,
    EchoProvider,
    ProviderUnavailableError,
    RetryPolicy,
    Router,
    ScriptedFailureProvider,
    Target,
)

flaky = ScriptedFailureProvider(
    EchoProvider("primary"), [lambda p: ProviderUnavailableError("down", provider=p)]
)
router = Router(
    providers={"primary": flaky, "backup": EchoProvider("backup")},
    routes={
        "chat": [Target(provider="primary", model="big"), Target(provider="backup", model="small")]
    },
    retry=RetryPolicy(max_attempts=2, base_delay_s=0.0, max_delay_s=0.0),
)

routed = router.complete(ChatRequest.from_prompt("chat", "ping"))
assert routed.response.provider == "primary"  # succeeded on the retry
assert [a.ok for a in routed.attempts] == [False, True]
```

`uv run python examples/fallback_demo.py` shows retry → fallback → open circuit across three requests.

## Testing

```bash
uv run pytest --cov
```

Includes status-code → error mapping for 9 codes, a check that response bodies (which may echo
prompts) never appear in error messages or that API keys appear in `repr`, circuit-breaker state
transitions, `Retry-After` capping, and a real-socket integration test against a local stub server.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md). CI: format, lint, strict typing, tests (3.12/3.13), wheel
smoke test, pip-audit, dependency review, CodeQL.

## Roadmap

See [ROADMAP.md](ROADMAP.md).

## Known limitations

- Synchronous only; no streaming.
- Circuit breaker state is per-process (not shared across replicas).
- `Retry-After` in HTTP-date form is ignored (computed backoff is used instead).
- Retries on timeouts can duplicate work at the provider (and cost, for paid APIs).

## Part of a portfolio

One of five independently usable projects (see the [profile README](https://github.com/adiacaguilar)).
The `ChatModel` contract defined here is what **Autonomous-Agent-Runtime** policies and
**AI-Safety-Reliability-Framework** evaluation targets are planned to consume.

## Contributing & license

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Apache License 2.0.
