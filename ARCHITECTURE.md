# Architecture — Unified AI Platform

> Describes the implementation at **v0.1.0**. Sections marked *Planned* are not implemented.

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
| `providers/echo.py` | Deterministic offline provider; fault-injection wrapper |
| `circuit.py` | Thread-safe circuit breaker |
| `router.py` | Route resolution, retry/backoff, fallback, breaker integration, attempt recording |
| `config.py` | TOML → validated `PlatformConfig` → providers + router |
| `cli.py` | `unified-ai chat | routes` |

Dependency direction: `cli → config → router → {circuit, providers} → errors → types`. `types` imports nothing from the package; there are no import cycles, including type-only ones.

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
| Transport | — | TLS verification is httpx's default (on). Plain `http://` is permitted for localhost model servers; the operator is responsible for not using it across networks |

## 7. Operational considerations

- Backoff uses full jitter (AWS architecture-blog pattern) to avoid synchronized retry storms.
- Retrying timeouts may duplicate provider-side work and cost; set `max_attempts = 1` for expensive, non-idempotent use.
- `Attempt` records (provider, model, error class, latency) are returned to the caller for metrics/tracing.

## 8. Planned architecture

```mermaid
flowchart LR
    C[Clients] --> GW[HTTP gateway<br/><i>planned</i>]
    GW --> AUTH[Auth + per-tenant rate limits<br/><i>planned</i>]
    AUTH --> R[Router]
    R --> P[(Providers)]
    R --> OBS[OpenTelemetry<br/><i>planned</i>]
```

Decisions: [`docs/design-decisions/`](docs/design-decisions/).
