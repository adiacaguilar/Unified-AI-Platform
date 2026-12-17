# Unified AI Platform

[![CI](https://github.com/adiacaguilar/Unified-AI-Platform/actions/workflows/ci.yml/badge.svg)](https://github.com/adiacaguilar/Unified-AI-Platform/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

**One model interface, many providers, reliable routing.** Applications call a named *route*;
the platform resolves it to an ordered list of provider/model targets and handles retries,
backoff, `Retry-After`, fallback and circuit breaking, recording every attempt it made.

> **Status: pre-alpha (v0.4.0).** The provider contract (including tool calling), an OpenAI-compatible
> HTTP provider, a native Claude provider, cost-aware routing, the reliability router, TOML configuration and an authenticated, rate-limited
> OpenAI-compatible HTTP gateway with a container image are implemented and tested. Streaming and
> async are not. See [Implementation status](#implementation-status).

## Measured results

Full method, tables and limitations: **[benchmarks/README.md](benchmarks/README.md)**. The real
router is driven with seeded fault injection in virtual time, so every number reproduces
bit-for-bit with no network or API key. CI re-runs B1 and B2 and fails if they drift.

- **Under 20% transient failures on the primary**, an app calling it directly succeeds 80.27% of
  the time; retry + fallback brings that to 100.00% (95% CI lower bound 99.96%) over 10,000
  requests, at a cost of 1.24 provider calls per request and p99 1.59 s → 2.38 s.
- **Retry alone is not enough when a provider is badly degraded**: at 50% failures it still loses
  12% of requests (88.05%). Fallback recovers them; the breaker then cuts calls per request from
  1.86 to 1.33 by steering traffic to the backup.
- **During a 15-minute outage where the primary hangs**, the circuit breaker cuts p95 latency from
  32.3 s to 1.47 s and calls to the dead provider from 2,690 to 27.
- **The breaker's cost, measured too**: after the outage ends, traffic returns to the primary
  17.5 s later on average (max 32 s). Without a breaker, recovery is immediate.
- Router overhead: about 3 µs per request in-process (machine-dependent, not CI-checked).

[![asciicast](https://img.shields.io/badge/demo-terminal%20recording-0b3d91)](demo/demo.cast)
Terminal demo: [`demo/demo.cast`](demo/demo.cast), 30 s, recorded from
[`demo/demo.sh`](demo/demo.sh) (real commands, real output). Play it with
`asciinema play demo/demo.cast`.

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
- **`AnthropicProvider`** (`anthropic` extra) — Claude via the official SDK, with server-side refusal fallbacks on by default.
- **Cost-aware routing** — per-target token prices, cost per attempt and per request, `cheapest_first()`.
- **Error taxonomy** — every HTTP status / transport failure classified as retryable or not.
- **Router** — ordered fallback, bounded full-jitter backoff, `Retry-After` (capped), per-provider circuit breakers, full attempt trail.
- **Tool calling** — `ToolSpec` / `ToolCall` / `tool` messages in the contract, mapped to and from the OpenAI wire format.
- **HTTP gateway** (`[gateway]` extra) — OpenAI-compatible `/v1/chat/completions` and `/v1/models`; SHA-256-hashed API keys checked in constant time; per-key token-bucket rate limits; body-size limit; JSON access log without prompt content; non-root container image.
- **TOML config** — providers, routes, retry and breaker policy, gateway keys; secrets only by env-var reference or hash.
- **Offline providers** — `EchoProvider` and `ScriptedFailureProvider` for deterministic tests and demos.

## Implementation status

| Component | Status |
|---|---|
| Request/response contract, error taxonomy | ✅ Implemented, tested |
| OpenAI-compatible HTTP provider | ✅ Implemented, tested (mock transport + real local HTTP server) |
| Router: retry, backoff, Retry-After, fallback | ✅ Implemented, tested |
| Circuit breaker (closed/open/half-open) | ✅ Implemented, tested |
| TOML configuration + CLI | ✅ Implemented, e2e-tested |
| Tool / function calling in the contract | ✅ Implemented, tested (+ verified live against LM Studio) |
| HTTP gateway: auth, rate limiting, size limits, access log | ✅ Implemented, tested (ASGI test client + live run) |
| Container image (non-root, read-only FS, Trivy scan in CI) | ✅ Implemented, CI-built and smoke-tested |
| Streaming responses, async router | ⏳ Planned |
| Native Claude provider (official SDK) with refusal fallbacks | ✅ Implemented, tested against the SDK over a mock transport |
| Cost-aware routing | ✅ Implemented, tested |
| Reliability benchmarks (fault injection, virtual time) | ✅ Implemented, CI re-runs and checks for drift |
| Benchmarks against live providers, gateway throughput | ⏳ Not measured |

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

Python 3.12+ · Pydantic v2 · httpx · anthropic SDK (optional) · FastAPI + uvicorn (optional `gateway` extra) · Docker · stdlib `tomllib` · uv · Ruff · mypy (strict) · pytest · GitHub Actions · CodeQL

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

### Claude (native provider)

```bash
uv sync --extra anthropic   # credentials: ANTHROPIC_API_KEY or an `ant auth login` profile
```

```toml
[providers.claude]
type = "anthropic"            # refusal_fallbacks = true by default

[[routes.default]]
provider = "claude"
model = "claude-opus-5-5"
input_usd_per_mtok = 4.0
output_usd_per_mtok = 20.0
```

- **Refusal fallbacks are on by default.** If a current Claude model declines a request, the API re-runs it on a fallback model chosen by refusal category, inside the same call (beta `server-side-fallback-2026-07-01`, `fallbacks: "default"`). `ChatResponse.model` reports which model actually answered. Set `refusal_fallbacks = false` to opt out.
- `temperature` is not sent, because current Claude models reject sampling parameters.
- The SDK's own retries are disabled, so the router's retry, fallback and circuit-breaker policy is the only one in effect.
- Every test runs the real SDK over a mock transport. No live Claude call has been made by this project's tests (that would need an API key and costs money).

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

### HTTP gateway

```bash
uv sync --extra gateway
echo "my-secret-key" | uv run unified-ai hash-key          # → sha256:… ; put it under [gateway.keys]
uv run unified-ai --config examples/gateway.toml serve      # binds 127.0.0.1:8080 by default
curl -s localhost:8080/v1/chat/completions -H "Authorization: Bearer my-secret-key" \
  -H 'content-type: application/json' \
  -d '{"model":"default","messages":[{"role":"user","content":"hi"}]}'
```

Any OpenAI SDK can point its `base_url` at the gateway. Container: `docker build -t unified-ai .` then
mount your config at `/config/platform.toml`.

Verified on 2026-11-30 against a local LM Studio (`qwen3.6-35b-a3b-mlx`): a full tool-calling round
trip (`examples/tool_calling_live.py`), and gateway requests with 401 for missing keys and JSON access
logs that contain no prompt text. Reasoning models spend part of `max_tokens` on hidden reasoning, so
give them a generous budget.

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

- Synchronous only; no streaming (`stream=true` is rejected with 400).
- Gateway rate limits and breaker state are per process, not shared across replicas.
- Model `reasoning_content` is not surfaced in responses.
- `Retry-After` in HTTP-date form is ignored (computed backoff is used instead).
- Retries on timeouts can duplicate work at the provider (and cost, for paid APIs).
- The published reliability numbers come from a simulation with a stated failure and latency
  model, not from load tests against real providers. See the
  [benchmark limitations](benchmarks/README.md#limitations).
- The native Claude provider has not been exercised against the live API by this project's tests
  (only the real SDK over a mock transport).

## Part of a portfolio

One of five independently usable projects (see the [profile README](https://github.com/adiacaguilar)).
The `ChatModel` contract defined here is what **Autonomous-Agent-Runtime** policies and
**AI-Safety-Reliability-Framework** evaluation targets are planned to consume.

## Contributing & license

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Apache License 2.0.
