# Day 10 Reliability Final Report

## 1. Architecture summary

The system uses a reliability gateway in front of two fake LLM providers. Each request first checks cache, then routes through a circuit breaker protected primary provider, falls back to the backup provider when needed, and returns a static fallback only if every provider path fails. Metrics are collected at the gateway level so latency includes cache lookup, circuit checks, routing, and provider execution.

```text
User Request
    |
    v
[Gateway]
    |
    v
[Cache: Redis or in-memory] -- HIT --> return cached response
    |
   MISS
    v
[Circuit Breaker: primary] -- CLOSED --> Provider primary
    |                            |
    | OPEN / provider error      | success
    v                            v
[Circuit Breaker: backup] --> Provider backup
    |                            |
    | OPEN / provider error      | success
    v                            v
            [Static fallback message]
```

## 2. Configuration

| Setting | Value | Reason |
|---|---:|---|
| failure_threshold | 3 | Opens quickly after repeated failures, but avoids tripping on a single transient error. |
| reset_timeout_seconds | 2 | Short enough to re-probe provider recovery quickly in this lab, without immediate retry storms. |
| success_threshold | 1 | A single successful HALF_OPEN probe is enough to close the circuit for the fake provider model used here. |
| cache TTL | 300 | Five minutes is a reasonable freshness window for FAQ and policy style prompts while still giving reuse. |
| similarity_threshold | 0.92 | High enough to block date-sensitive false hits in normal runs; lower values are used only in chaos scenarios to stress the guardrails. |
| load_test requests | 100 | Large enough to expose latency distribution and cache reuse without making the local run slow. |

## 3. SLO definitions

The table below uses the current aggregate values from [metrics.json](/d:/source-code/VinAI/phase2-track3-day10-reliability-agent/reports/metrics.json).

| SLI | SLO target | Actual value | Met? |
|---|---|---:|---|
| Availability | >= 99% | 100.00% | Yes |
| Latency P95 | < 2500 ms | 527.00 ms | Yes |
| Fallback success rate | >= 95% | 100.00% | Yes |
| Cache hit rate | >= 10% | 13.85% | Yes |
| Recovery time | < 5000 ms | 2265.73 ms | Yes |

## 4. Metrics

Overall run summary from [metrics.json](/d:/source-code/VinAI/phase2-track3-day10-reliability-agent/reports/metrics.json):

| Metric | Value |
|---|---:|
| availability | 1.0 |
| error_rate | 0.0 |
| latency_p50_ms | 251.79 |
| latency_p95_ms | 527.0 |
| latency_p99_ms | 551.43 |
| fallback_success_rate | 1.0 |
| cache_hit_rate | 0.1385 |
| estimated_cost_saved | 0.018 |
| circuit_open_count | 8 |
| recovery_time_ms | 2265.7326459884644 |

Additional evidence:

- `total_requests = 130`, `successful_requests = 130`, `failed_requests = 0`
- `suspicious_cache_hits = 10`
- `route_counts = {"fallback:backup:after_primary_provider_error": 21, "fallback:backup:after_primary_circuit_open": 44, "primary:primary": 47, "cache_hit:1.00": 18}`
- `provider_counts = {"backup": 65, "primary": 47}`

## 5. Cache comparison

This comparison was run on a healthy baseline with the same sample query set repeated 100 times to isolate cache impact. The `With cache` column uses the in-memory cache so the table measures cache behavior itself rather than Redis network overhead.

| Metric | Without cache | With cache | Delta |
|---|---:|---:|---|
| latency_p50_ms | 214.28 | 0.07 | -99.97% |
| latency_p95_ms | 239.08 | 231.41 | -3.21% |
| estimated_cost | 0.05977 | 0.01454 | -75.67% |
| cache_hit_rate | 0.00 | 0.74 | +0.74 |

Interpretation:

- Median latency dropped sharply because repeated prompts were served directly from cache.
- P95 improved only slightly because cold misses still pay full provider latency.
- Estimated cost fell by about 76% because 74% of requests were served from cache.

## 6. Redis shared cache

Why shared cache matters for production:

- In-memory cache is process-local, so one gateway instance cannot reuse entries computed by another instance.
- In a horizontally scaled deployment that means lower hit rate, duplicated provider cost, and inconsistent latency between instances.
- `SharedRedisCache` solves this by storing query/response entries in Redis with TTL so every gateway instance reads and writes the same cache namespace.

### Evidence of shared state

The Redis integration tests passed with Docker Redis running, including the explicit shared-state test:

```text
tests/test_redis_cache.py::test_redis_connection PASSED
tests/test_redis_cache.py::test_set_and_exact_get PASSED
tests/test_redis_cache.py::test_ttl_expiry PASSED
tests/test_redis_cache.py::test_shared_state_across_instances PASSED
tests/test_redis_cache.py::test_privacy_query_not_cached PASSED
tests/test_redis_cache.py::test_false_hit_different_years PASSED

6 passed in 1.65s
```

This demonstrates that one `SharedRedisCache` instance can write an entry and another instance can read it back from the same Redis backend.

### Redis CLI output

After running a Redis-backed cache simulation, Redis contained application cache entries:

```bash
$ docker compose exec redis redis-cli KEYS "rl:cache:*"
rl:cache:9e413fd814eb
rl:cache:b2a52f7dc795
rl:cache:8baa2cfa11fa
rl:cache:095946136fea

$ docker compose exec redis redis-cli HGETALL rl:cache:9e413fd814eb
provider
primary
response
[primary] reliable answer for: What should I do when API calls return 429?
query
What should I do when API calls return 429?
```

Note: if `KEYS "rl:cache:*"` returns an empty array immediately after only running `tests/test_redis_cache.py`, that is expected. Those tests use the `rl:test:*` prefix and flush their keys during setup/teardown. Application keys appear after `run-chaos` or any Redis-backed simulation that uses the default `rl:cache:*` prefix.

### In-memory vs Redis latency comparison

| Metric | In-memory cache | Redis cache | Notes |
|---|---:|---:|---|
| latency_p50_ms | 0.07 | 0.40 | Redis adds a small local network hop at the median. |
| latency_p95_ms | 231.41 | 230.55 | Tail latency is still dominated by cold misses and provider calls. |

## 7. Chaos scenarios

| Scenario | Expected behavior | Observed behavior | Pass/Fail |
|---|---|---|---|
| primary_timeout_100 | All traffic fallback to backup, circuit opens | Availability 100%, fallback success rate 100%, circuit opened 6 times, backup served 40/40 requests. | Pass |
| primary_flaky_50 | Circuit oscillates, mix of primary and fallback | Availability 100%, primary served 15 requests, backup served 25, circuit opened 2 times, average recovery time 2265.7 ms. | Pass |
| all_healthy | All requests via primary, no circuit opens | Availability 100%, primary served 30/30 requests, circuit open count 0, P95 latency 240.27 ms. | Pass |
| cache_stale_candidate | Low threshold should surface false-hit candidates without serving wrong cached answers | Cache hit rate 90%, suspicious cache hits 10, false-hit guardrails blocked 2024 vs 2026 mismatches. | Pass |

## 8. Failure analysis

One important remaining weakness is that circuit breaker state is still local to each gateway process. In a multi-instance deployment, one instance could open the primary circuit while another instance continues sending traffic to the unhealthy provider because it has its own independent counters and transition log.

Before production, I would move breaker counters and state transitions into Redis or another shared store, then add a rolling failure window and half-open concurrency control. That would make provider protection consistent across horizontally scaled gateway instances, not just cache state.

## 9. Next steps

1. Move circuit breaker state to Redis so open/half-open/closed transitions are shared across instances.
2. Add a concurrent load test path and fail CI when SLO thresholds are violated.
3. Export Prometheus-style metrics and add per-user rate limiting for stronger production controls.
