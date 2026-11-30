# ADR 0001 — A retryable/non-retryable error taxonomy drives routing

- Status: Accepted
- Date: 2026-11-30

## Context
Retry and fallback decisions must depend on *why* a call failed. Retrying a 400 wastes money and
latency; not retrying a 503 throws away availability.

## Decision
Providers must raise a `ProviderError` subclass. Each class declares `retryable`.
`InvalidRequestError` is special: it stops routing entirely, because the request is the problem.
`AuthenticationError` and `ResponseFormatError` are provider-specific: no retry, but fall back.

## Consequences
- The router is provider-agnostic and fully unit-testable with fault injection.
- New providers must map their failures correctly; the OpenAI-compatible provider's mapping is pinned by a parametrized test over nine status codes.
- A provider raising an unexpected exception type is treated as a bug and propagates.
