# ADR 0002 — Gateway authentication with hashed static API keys

- Status: Accepted
- Date: 2026-11-30

## Context
The gateway exposes paid or scarce model capacity over HTTP. It needs caller identity for access
control and per-caller rate limits, without introducing an identity provider at this stage.

## Decision
- Static bearer API keys, stored in configuration only as `sha256:<hex>`; `unified-ai hash-key` produces the hash.
- Verification hashes the presented key and compares it with **every** stored hash using `hmac.compare_digest`, so timing does not reveal which key, or how much of it, matched.
- Rate limiting is keyed by the matched key id, never by anything the client asserts in the body.
- The gateway refuses to start with no keys unless `allow_unauthenticated = true` is set explicitly.

## Alternatives considered
- **Plain-text keys in config**: a leaked config file would leak credentials. Rejected.
- **bcrypt/argon2 hashing**: unnecessary for high-entropy random keys (brute force is infeasible), and it adds per-request CPU cost. SHA-256 is appropriate for random API keys, though not for passwords.
- **OAuth2/OIDC**: the right long-term answer for multi-tenant use; out of scope until there are real tenants.

## Consequences
Key rotation means editing config and restarting. Keys have no scopes or expiry yet.
