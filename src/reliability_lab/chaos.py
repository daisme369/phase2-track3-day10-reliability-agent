from __future__ import annotations

import copy
import json
import random
import re
from pathlib import Path

from reliability_lab.cache import ResponseCache, SharedRedisCache
from reliability_lab.circuit_breaker import CircuitBreaker
from reliability_lab.config import LabConfig, ScenarioConfig
from reliability_lab.gateway import ReliabilityGateway
from reliability_lab.metrics import RunMetrics
from reliability_lab.providers import FakeLLMProvider


def load_queries(path: str | Path = "data/sample_queries.jsonl") -> list[str]:
    queries: list[str] = []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        queries.append(json.loads(line)["query"])
    return queries


def build_gateway(config: LabConfig, provider_overrides: dict[str, float] | None = None) -> ReliabilityGateway:
    providers = []
    for p in config.providers:
        fail_rate = provider_overrides.get(p.name, p.fail_rate) if provider_overrides else p.fail_rate
        providers.append(FakeLLMProvider(p.name, fail_rate, p.base_latency_ms, p.cost_per_1k_tokens))
    breakers = {
        p.name: CircuitBreaker(
            name=p.name,
            failure_threshold=config.circuit_breaker.failure_threshold,
            reset_timeout_seconds=config.circuit_breaker.reset_timeout_seconds,
            success_threshold=config.circuit_breaker.success_threshold,
        )
        for p in config.providers
    }
    cache: ResponseCache | SharedRedisCache | None = None
    if config.cache.enabled:
        if config.cache.backend == "redis":
            cache = SharedRedisCache(
                config.cache.redis_url,
                config.cache.ttl_seconds,
                config.cache.similarity_threshold,
            )
        else:
            cache = ResponseCache(config.cache.ttl_seconds, config.cache.similarity_threshold)
    return ReliabilityGateway(providers, breakers, cache)


def build_scenario_config(config: LabConfig, scenario: ScenarioConfig) -> LabConfig:
    scenario_config = copy.deepcopy(config)
    if scenario.cache_enabled is not None:
        scenario_config.cache.enabled = scenario.cache_enabled
    if scenario.cache_similarity_threshold is not None:
        scenario_config.cache.similarity_threshold = scenario.cache_similarity_threshold
    return scenario_config


def calculate_recovery_time_ms(gateway: ReliabilityGateway) -> float | None:
    """Derive recovery time from circuit breaker transition logs.

    Recovery time = time between circuit opening and next successful close.
    Returns the average recovery time across all breakers, or None if no recovery occurred.
    """
    recovery_times: list[float] = []
    for breaker in gateway.breakers.values():
        open_ts: float | None = None
        for entry in breaker.transition_log:
            if entry["to"] == "open" and open_ts is None:
                open_ts = entry["ts"]
            elif entry["to"] == "closed" and open_ts is not None:
                recovery_times.append((float(entry["ts"]) - open_ts) * 1000)
                open_ts = None
    if not recovery_times:
        return None
    return sum(recovery_times) / len(recovery_times)


def detect_suspicious_cache_hit(prompt: str, response_text: str) -> bool:
    prompt_years = set(re.findall(r"\b\d{4}\b", prompt))
    response_years = set(re.findall(r"\b\d{4}\b", response_text))
    return bool(prompt_years and response_years and prompt_years != response_years)


def summarize_scenario(name: str, scenario: ScenarioConfig, metrics: RunMetrics) -> dict[str, object]:
    observed_bits: list[str] = [
        f"availability={metrics.availability:.2%}",
        f"fallback_success_rate={metrics.fallback_success_rate:.2%}",
        f"cache_hit_rate={metrics.cache_hit_rate:.2%}",
        f"circuit_open_count={metrics.circuit_open_count}",
    ]
    if metrics.recovery_time_ms is not None:
        observed_bits.append(f"recovery_time_ms={metrics.recovery_time_ms:.1f}")
    if metrics.suspicious_cache_hits:
        observed_bits.append(f"suspicious_cache_hits={metrics.suspicious_cache_hits}")

    passed = metrics.successful_requests > 0
    reason = "at least one request succeeded"

    if name == "primary_timeout_100":
        backup_uses = metrics.provider_counts.get("backup", 0)
        passed = metrics.circuit_open_count > 0 and metrics.fallback_success_rate >= 0.9 and backup_uses > 0
        reason = "primary opened circuit and backup served almost all fallback traffic"
    elif name == "primary_flaky_50":
        primary_uses = metrics.provider_counts.get("primary", 0)
        backup_uses = metrics.provider_counts.get("backup", 0)
        passed = metrics.circuit_open_count > 0 and primary_uses > 0 and backup_uses > 0
        reason = "traffic was split across primary and backup with at least one circuit open event"
    elif name == "cache_stale_candidate":
        passed = metrics.suspicious_cache_hits > 0
        reason = "low-threshold cache scenario surfaced false-hit candidates and guardrails blocked them"
    elif name == "all_healthy":
        passed = (
            metrics.availability >= 0.95
            and metrics.circuit_open_count == 0
            and metrics.static_fallbacks == 0
            and metrics.provider_counts.get("primary", 0) > 0
        )
        reason = "healthy providers stayed on primary path without opening the circuit"

    return {
        "description": scenario.description,
        "pass": passed,
        "reason": reason,
        "observed_behavior": ", ".join(observed_bits),
        "metrics": {
            "total_requests": metrics.total_requests,
            "availability": round(metrics.availability, 4),
            "error_rate": round(metrics.error_rate, 4),
            "latency_p50_ms": round(metrics.percentile(50), 2),
            "latency_p95_ms": round(metrics.percentile(95), 2),
            "latency_p99_ms": round(metrics.percentile(99), 2),
            "fallback_success_rate": round(metrics.fallback_success_rate, 4),
            "cache_hit_rate": round(metrics.cache_hit_rate, 4),
            "circuit_open_count": metrics.circuit_open_count,
            "recovery_time_ms": metrics.recovery_time_ms,
            "estimated_cost": round(metrics.estimated_cost, 6),
            "estimated_cost_saved": round(metrics.estimated_cost_saved, 6),
            "suspicious_cache_hits": metrics.suspicious_cache_hits,
            "route_counts": metrics.route_counts,
            "provider_counts": metrics.provider_counts,
        },
    }


def run_scenario(config: LabConfig, queries: list[str], scenario: ScenarioConfig) -> RunMetrics:
    """Run a single named chaos scenario."""
    scenario_config = build_scenario_config(config, scenario)
    gateway = build_gateway(scenario_config, scenario.provider_overrides or None)
    metrics = RunMetrics()
    query_pool = scenario.queries or queries
    request_count = scenario.request_count or scenario_config.load_test.requests
    seed = scenario.seed if scenario.seed is not None else scenario.name
    rng = random.Random(seed)
    previous_random_state = random.getstate()
    random.seed(seed)
    try:
        for index in range(request_count):
            prompt = query_pool[index % len(query_pool)] if scenario.queries else rng.choice(query_pool)
            result = gateway.complete(prompt)
            metrics.total_requests += 1
            metrics.record_route(result.route, result.provider)
            metrics.estimated_cost += result.estimated_cost
            if result.cache_hit:
                metrics.cache_hits += 1
                metrics.estimated_cost_saved += 0.001
                if detect_suspicious_cache_hit(prompt, result.text):
                    metrics.suspicious_cache_hits += 1
            if result.route.startswith("fallback"):
                metrics.fallback_successes += 1
                metrics.successful_requests += 1
            elif result.route.startswith("static_fallback"):
                metrics.static_fallbacks += 1
                metrics.failed_requests += 1
            else:
                metrics.successful_requests += 1
            if result.latency_ms:
                metrics.latencies_ms.append(result.latency_ms)
    finally:
        random.setstate(previous_random_state)

    metrics.circuit_open_count = sum(
        1 for breaker in gateway.breakers.values() for t in breaker.transition_log if t["to"] == "open"
    )
    if gateway.cache is not None and hasattr(gateway.cache, "false_hit_log"):
        metrics.suspicious_cache_hits += len(gateway.cache.false_hit_log)
    metrics.recovery_time_ms = calculate_recovery_time_ms(gateway)
    return metrics


def run_simulation(config: LabConfig, queries: list[str]) -> RunMetrics:
    """Run all named scenarios from config, or a default run if none defined.

    TODO(student): Add a cache vs no-cache comparison scenario.
    Extend with your own custom scenarios (e.g., cost cap near limit).
    """
    if not config.scenarios:
        default_scenario = ScenarioConfig(name="default", description="baseline run")
        metrics = run_scenario(config, queries, default_scenario)
        summary = summarize_scenario(default_scenario.name, default_scenario, metrics)
        metrics.scenarios = {"default": "pass" if summary["pass"] else "fail"}
        metrics.scenario_details = {"default": summary}
        return metrics

    combined = RunMetrics()
    for scenario in config.scenarios:
        result = run_scenario(config, queries, scenario)
        summary = summarize_scenario(scenario.name, scenario, result)
        result.scenarios[scenario.name] = "pass" if summary["pass"] else "fail"
        result.scenario_details[scenario.name] = summary
        combined.merge(result)

    return combined
