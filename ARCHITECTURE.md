# Architecture — Unified AI Platform

> Describes the implementation at **v0.3.0**. Sections marked *Planned* are not implemented.

## 1. Purpose and scope

A library (plus CLI) that gives applications a single, provider-neutral way to call chat models
and moves reliability policy (retry, fallback, circuit breaking) out of application code. It does
not yet run as a network service.

## 2. Components

| Module | Responsibility |
|---|---|
| `types.py` | `Message`, `ChatRequest`, `ChatResponse`, `Usage`, `Attempt` — the shared contract (leaf module) |
| `errors.py` | Error taxonomy with a `retryable` flag; `AllProvidersFailedError` carries attempt history |
| `providers/base.py` | `ChatModel` protocol |
| `providers/openai_compatible.py` | HTTP client for `/v1/chat/completions`; status/transport → error mapping; response schema validation |
| `providers/anthropic_provider.py` | Claude via the official SDK (optional extra): message/tool mapping, status-code error classification, refusal fallbacks |
| `providers/echo.py` | Deterministic offline provider; fault-injection wrapper |
| `circuit.py` | Thread-safe circuit breaker |
| `router.py` | Route resolution, retry/backoff, fallback, breaker integration, attempt recording |
| `config.py` | TOML → validated `PlatformConfig` → providers + router |
| `keys.py` | API-key hashing and constant-time matching (no optional dependencies) |
| `ratelimit.py` | Thread-safe per-key token bucket |
| `gateway.py` | FastAPI app: OpenAI wire-format translation, auth dependency, error mapping, access log |
| `logging_config.py` | JSON log formatter used by `serve` |
| `cli.py` | `unified-ai chat | routes | serve | hash-key` |

Dependency direction: `cli → {gateway → {keys, ratelimit}} → config → router → {circuit, providers} → errors → types`. Only `gateway` imports FastAPI; the core library works without the extra. `types` imports nothing from the package; there are no import cycles, including type-only ones.

## 3. Request flow

```mermaid
sequenceDiagram
    participant A as Application
    participant R as Router
    participant B as Breaker(provider)
    participant P as Provider
    A->>R: complete(ChatRequest(model="default"))
    R->>R: resolve route → [target1, target2]
    loop each target
        R->>B: allow()?
        alt open
            R->>R: record circuit_open, next target
        else closed / half-open trial
            loop attempt ≤ max_attempts
                R->>P: complete(request with target.model)
                alt success
                    R->>B: record_success()
                    R-->>A: RoutedResponse(response, attempts)
                else ProviderError
                    R->>B: record_failure()
                    alt InvalidRequestError
                        R-->>A: raise (no fallback)
                    else non-retryable, last attempt, or breaker now open
                        R->>R: next target
                    else retryable
                        R->>R: sleep(max(jitter, Retry-After) capped)
                    end
                end
            end
        end
    end
    R-->>A: AllProvidersFailedError(attempts)
```

## 4. Circuit breaker

```mermaid
stateDiagram-v2
    [*] --> closed
    closed --> open: failure_threshold consecutive failures
    open --> half_open: reset_timeout_s elapsed
    half_open --> closed: trial succeeds
    half_open --> open: trial fails (timer restarts)
```

Only one trial call is admitted in half-open, so a recovering backend isn't flooded.
The breaker is also checked *between retries*, so retries stop as soon as it opens.

## 5. Interfaces

```python
class ChatModel(Protocol):
    @property
    def name(self) -> str: ...
    def complete(self, request: ChatRequest) -> ChatResponse: ...  # raises ProviderError subclasses
```

Configuration (`examples/platform.toml`): `[providers.<name>]` (`type = "echo" | "openai_compatible"`),
`[[routes.<name>]]` (ordered `provider` + `model`), `[retry]`, `[breaker]`.

## 6. Security boundaries

| Boundary | Trust | Control |
|---|---|---|
| Config file | Operator | Strict schema (unknown keys rejected); `base_url` must be http(s); **API keys cannot be placed in the file**, only an env-var name |
| API keys in memory | Secret | Held as `SecretStr`; excluded from `repr`; sent only in the `Authorization` header |
| Provider responses | Untrusted | Parsed against a Pydantic schema; malformed → `ResponseFormatError` |
| Error messages / logs | May reach operators | Contain HTTP status and error class only, never response bodies (which can echo prompts); a test enforces this |
| Prompts | User data | Not logged by the library |
| Gateway clients | Untrusted | Bearer key required on `/v1/*`; stored as SHA-256 only; constant-time comparison over all keys; per-key rate limit; 1 MB default body limit; strict request validation; startup refused without keys unless `allow_unauthenticated = true` |
| Gateway logs | Operator | IDs, status and latency only; tests and the live run confirm prompts and keys are absent |
| Container | — | Non-root UID, read-only root FS in CI, all capabilities dropped, Trivy scan |
| Transport | — | TLS verification is httpx's default (on). Plain `http://` is permitted for localhost model servers; the operator is responsible for not using it across networks |

## 7. Operational considerations

- Backoff uses full jitter (AWS architecture-blog pattern) to avoid synchronized retry storms.
- Retrying timeouts may duplicate provider-side work and cost; set `max_attempts = 1` for expensive, non-idempotent use.
- `Attempt` records (provider, model, error class, latency) are returned to the caller for metrics/tracing.

## 7b. Claude provider and cost (v0.3.0)

- **Mapping:** `system` messages → top-level `system`; assistant tool calls → `tool_use` blocks; consecutive `tool` messages → one user turn of `tool_result` blocks; only `text` blocks become content (`thinking` and `fallback` blocks are skipped).
- **Errors are classified by HTTP status, not by SDK class.** In anthropic 1.x, `OverloadedError` (529) is a sibling of `InternalServerError`, and a class-based mapping filed overloads as non-retryable. See ADR 0003. 429 → rate limited (with `retry-after`); 401/403 → auth; 408/504 → timeout; 409 and ≥500 → unavailable; other 4xx → invalid request.
- **Refusal fallbacks** use the beta `server-side-fallback-2026-07-01` with `fallbacks: "default"` (on by default; opt out in config).
- **Cost:** `Target` can carry USD-per-million-token prices; each successful attempt records `cost_usd`, `RoutedResponse.cost_usd` sums them, and `Router.cheapest_first(route, …)` orders priced targets by estimated cost (unpriced last, ties keep configured order).

## 8. HTTP gateway (implemented in v0.2.0)

```mermaid
sequenceDiagram
    participant C as Client (any OpenAI SDK)
    participant M as Middleware
    participant A as Authenticator
    participant G as /v1/chat/completions
    participant R as Router
    C->>M: POST + Bearer key
    M->>M: content-length > max_body_bytes? → 413
    M->>A: dependency
    A->>A: sha256(key) vs every stored hash (constant time) → 401
    A->>A: token bucket for key_id → 429 + Retry-After
    A->>G: key_id
    G->>G: OpenAI body → ChatRequest (stream/n>1 → 400)
    G->>R: complete()
    R-->>G: RoutedResponse | UnknownRoute→404 | InvalidRequest→400 | AllFailed→502
    G-->>C: OpenAI chat.completion + x_unified_ai.attempts
    M->>M: access log: request_id, key_id, path, status, latency (no content)
```

Container: multi-stage build with uv, runtime as UID 10001, no shell for the user, CI runs it with
`--read-only --cap-drop ALL --security-opt no-new-privileges` and scans it with Trivy (HIGH/CRITICAL, fixed vulns fail the build).

## 9. Planned architecture

```mermaid
flowchart LR
    C[Clients] --> GW[Gateway]
    GW --> R[Router]
    R --> P[(Providers)]
    R --> OBS[OpenTelemetry<br/><i>planned</i>]
    GW --> SH[(Shared rate-limit / breaker state<br/><i>planned</i>)]
    R --> ST[Streaming + async<br/><i>planned</i>]
```

Decisions: [`docs/design-decisions/`](docs/design-decisions/).
