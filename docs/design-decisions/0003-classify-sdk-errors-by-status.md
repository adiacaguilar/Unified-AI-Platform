# ADR 0003 — Classify SDK errors by HTTP status, not exception class

- Status: Accepted
- Date: 2026-11-30

## Context
The first version of `AnthropicProvider` mapped exceptions by SDK class (`InternalServerError` →
retryable). A test showed that in anthropic 1.x `OverloadedError` (529), `ServiceUnavailableError` and
`DeadlineExceededError` are **siblings** of `InternalServerError`, not subclasses. Overloads fell
through to the 4xx branch and became non-retryable `InvalidRequestError`s, which stop routing entirely:
the opposite of what an overload needs.

## Decision
Handle transport errors by class (`APITimeoutError` before its parent `APIConnectionError`). Classify
every `APIStatusError` by `status_code`: 429 → rate limit; 401/403 → auth; 408/504 → timeout;
409 and ≥500 → unavailable (retryable); other 4xx → invalid request.

## Consequences
The mapping no longer depends on an SDK's class hierarchy, which changes between releases. A
parametrized test pins 12 status codes, including 503, 504 and 529.
