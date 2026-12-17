# Measured results

Three benchmarks. B1 and B2 drive the **real `Router`** with seeded fault injection in virtual
time, so they need no network, no API key and no model, run in seconds, and reproduce
bit-for-bit (checked on Python 3.12 and 3.13). B3 is a wall-clock microbenchmark and depends on
the machine. Raw output is in [`results/`](results/). CI re-runs B1 and B2 on every pull request
and fails if the committed results change.

```bash
uv run python benchmarks/b1_transient_faults.py   # ~2 s
uv run python benchmarks/b2_outage.py             # ~7 s
uv run python benchmarks/b3_overhead.py           # ~2 s, machine-dependent
```

## Method

The router code under test is unchanged. Only its `clock` and `sleep` hooks point at a virtual
clock, and providers are replaced by `FaultyProvider` ([`_sim.py`](_sim.py)), which draws from a
seeded RNG whether each call fails and how long it takes:

| event | modelled latency |
|---|---|
| success | log-normal, median 0.8 s, σ = 0.3 |
| transient failure (503) | 0.2 s |
| hard outage, hung backend | 10 s client timeout |
| hard outage, process down | 50 ms connection refused |

Requests arrive open-loop at 1 per second and are served in arrival order. Retry policy in every
retrying configuration: 3 attempts, full-jitter exponential backoff (base 0.5 s, cap 8 s). Breaker,
where enabled: the library defaults (5 consecutive failures open it; half-open trial after 30 s).
Success rates carry Wilson 95% intervals; latency percentiles are nearest-rank.

## B1. What does each layer buy under transient failures?

10,000 requests per cell. The primary fails a fixed fraction of calls independently; the backup
fails 2%.

- **direct**: primary only, one attempt (an application with no router)
- **retry**: primary only, 3 attempts
- **retry+fallback**: primary then backup, 3 attempts each, breaker disabled
- **full**: retry + fallback + circuit breaker

| primary failure rate | config | success (95% CI) | calls/request | p50 | p95 | p99 |
|---|---|---|---|---|---|---|
| 1% | direct | 99.01% (98.80% to 99.19%) | 1.000 | 0.80 s | 1.31 s | 1.60 s |
| 1% | retry | 100.00% (99.96% to 100.00%) | 1.010 | 0.81 s | 1.33 s | 1.62 s |
| 1% | retry+fallback | 100.00% (99.96% to 100.00%) | 1.010 | 0.81 s | 1.33 s | 1.62 s |
| 1% | full | 100.00% (99.96% to 100.00%) | 1.010 | 0.81 s | 1.33 s | 1.62 s |
| 5% | direct | 95.05% (94.61% to 95.46%) | 1.000 | 0.79 s | 1.31 s | 1.61 s |
| 5% | retry | 99.99% (99.94% to 100.00%) | 1.053 | 0.82 s | 1.40 s | 1.73 s |
| 5% | retry+fallback | 100.00% (99.96% to 100.00%) | 1.054 | 0.82 s | 1.40 s | 1.73 s |
| 5% | full | 100.00% (99.96% to 100.00%) | 1.054 | 0.82 s | 1.40 s | 1.73 s |
| 20% | direct | 80.27% (79.48% to 81.04%) | 1.000 | 0.73 s | 1.29 s | 1.59 s |
| 20% | retry | 99.18% (98.98% to 99.34%) | 1.236 | 0.87 s | 1.65 s | 2.27 s |
| 20% | retry+fallback | 100.00% (99.96% to 100.00%) | 1.245 | 0.87 s | 1.70 s | 2.38 s |
| 20% | full | 100.00% (99.96% to 100.00%) | 1.240 | 0.87 s | 1.69 s | 2.35 s |
| 50% | direct | 50.66% (49.68% to 51.64%) | 1.000 | 0.41 s | 1.20 s | 1.49 s |
| 50% | retry | 88.05% (87.40% to 88.67%) | 1.740 | 1.07 s | 2.09 s | 2.58 s |
| 50% | retry+fallback | 100.00% (99.96% to 100.00%) | 1.861 | 1.11 s | 2.43 s | 2.86 s |
| 50% | full | 100.00% (99.96% to 100.00%) | 1.333 | 0.87 s | 1.96 s | 2.55 s |

**Findings.**

- Retrying alone is enough at low failure rates (5% → 99.99%) but not when the provider is
  badly degraded: at 50% it still loses 12% of requests. Fallback closes the gap (100.00%, lower
  95% bound 99.96%).
- Reliability is paid for in latency and calls. At 20% primary failures, p99 goes from 1.59 s to
  2.38 s and each request costs 1.24 provider calls instead of 1.
- At 50% failures the breaker earns its keep even without a full outage: it opens often enough to
  steer traffic to the backup, cutting calls per request from 1.86 to 1.33 and p95 from 2.43 s to
  1.96 s at the same success rate. At 20% or less it rarely opens and changes almost nothing.

## B2. The circuit breaker during a hard outage

One hour at 1 request/s. The primary has 1% background failures and is hard down for 15 minutes
(t = 600 s to 1,500 s); the backup fails 2%. Retry + fallback, with and without the breaker.
Recovery lag is the time from the end of the outage until the primary serves traffic again,
measured over 30 outage end times one second apart, because it depends on where the outage ends
relative to the breaker's half-open timer.

| outage | config | success during outage | p95 during | p99 during | calls to dead primary | recovery lag mean / max |
|---|---|---|---|---|---|---|
| timeout | no breaker | 100.00% | 32.27 s | 32.55 s | 2,690 | 0.0 s / 0.0 s |
| timeout | breaker | 100.00% | 1.47 s | 10.85 s | 27 | 17.5 s / 32.0 s |
| refused | no breaker | 100.00% | 2.42 s | 2.70 s | 2,700 | 0.0 s / 0.0 s |
| refused | breaker | 100.00% | 1.32 s | 1.62 s | 33 | 15.5 s / 30.0 s |

**Findings.**

- **Without a breaker, a hung backend makes every request pay for it.** All requests still
  succeed through the backup, but each first waits through 3 timeouts plus backoff: p95 32.3 s.
  With the breaker, p95 is 1.47 s and the dead provider receives 27 calls instead of 2,690.
- The breaker's p99 during the outage is 10.85 s: roughly one request in 30 is the half-open
  trial that pays the full timeout. That is the price of noticing recovery automatically.
- **The cost is recovery lag.** After the backend comes back, the breaker keeps traffic on the
  backup for 17.5 s on average (max 32 s) until a trial succeeds. Without a breaker, recovery is
  immediate. If the backup is much more expensive than the primary, that lag is real money; tune
  `reset_timeout_s` accordingly.
- When the outage fails fast (connection refused), fallback alone already keeps p95 at 2.4 s; the
  breaker still cuts it to 1.32 s and removes about 99% of the calls to the dead provider.

## B3. Router overhead

Median of 7 repeats × 20,000 calls of `EchoProvider.complete`, direct versus through
`Router.complete` (route lookup, breaker check, request copy, attempt record).

| machine | direct | through the router | overhead |
|---|---|---|---|
| Linux x86_64, Intel Xeon 2.1 GHz (4 vCPU), Python 3.12.3 | 2.7 µs | 5.9 µs | 3.2 µs |

About 3 µs per request: five orders of magnitude below a model call's latency. The router is not
where your time goes.

## Limitations

- **This is a simulation, not a load test against real providers.** It validates the policy
  logic (what the router decides, and what those decisions cost) under a stated failure model.
  It does not measure network behaviour, provider-side queuing or real error mixes.
- **B1 failures are independent per call.** Real failures are often correlated (bursts, regional
  incidents). B2 covers the fully correlated extreme; reality is in between.
- **Requests are served one at a time in arrival order.** Breaker state is updated as if each
  request finished before the next arrived. A truly concurrent client would send a few more calls
  to a dead provider before the breaker opens, and could admit more than one in-flight request
  around the half-open transition.
- The latency model is an assumption, not a measurement of any provider. Change the constants in
  `_sim.py` and the absolute numbers move. No sensitivity sweep over those constants has been run
  yet.
- B3 measures a single-threaded in-process call; it says nothing about the HTTP gateway's
  throughput, which is not benchmarked yet.
