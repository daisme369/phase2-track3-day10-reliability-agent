from reliability_lab.chaos import run_simulation
from reliability_lab.config import LabConfig


def test_run_simulation_emits_scenario_details_and_cache_stale_evidence() -> None:
    config = LabConfig.model_validate(
        {
            "providers": [
                {"name": "primary", "fail_rate": 0.0, "base_latency_ms": 1, "cost_per_1k_tokens": 0.01},
                {"name": "backup", "fail_rate": 0.0, "base_latency_ms": 1, "cost_per_1k_tokens": 0.006},
            ],
            "circuit_breaker": {
                "failure_threshold": 2,
                "reset_timeout_seconds": 0.01,
                "success_threshold": 1,
            },
            "cache": {
                "enabled": True,
                "backend": "memory",
                "ttl_seconds": 300,
                "similarity_threshold": 0.92,
                "redis_url": "redis://localhost:6379/0",
            },
            "load_test": {"requests": 4},
            "scenarios": [
                {
                    "name": "cache_stale_candidate",
                    "description": "low threshold should create suspicious cache hits",
                    "provider_overrides": {"primary": 0.0, "backup": 0.0},
                    "request_count": 4,
                    "cache_enabled": True,
                    "cache_similarity_threshold": 0.5,
                    "queries": [
                        "Summarize the refund policy for 2024.",
                        "Summarize the refund policy for 2026.",
                    ],
                }
            ],
        }
    )

    metrics = run_simulation(config, ["ignored default query"])

    assert metrics.scenarios["cache_stale_candidate"] == "pass"
    assert metrics.suspicious_cache_hits > 0
    assert "cache_stale_candidate" in metrics.scenario_details
    scenario_detail = metrics.scenario_details["cache_stale_candidate"]
    assert scenario_detail["pass"] is True
    assert scenario_detail["metrics"]["cache_hit_rate"] > 0
