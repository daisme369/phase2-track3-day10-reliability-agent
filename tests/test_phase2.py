import time

from reliability_lab.circuit_breaker import CircuitBreaker, CircuitState
from reliability_lab.gateway import ReliabilityGateway
from reliability_lab.providers import FakeLLMProvider


def test_circuit_breaker_transitions_from_open_to_half_open_to_closed() -> None:
    breaker = CircuitBreaker("primary", failure_threshold=2, reset_timeout_seconds=0.01, success_threshold=1)

    breaker.record_failure()
    assert breaker.state == CircuitState.CLOSED

    breaker.record_failure()
    assert breaker.state == CircuitState.OPEN
    assert breaker.allow_request() is False

    time.sleep(0.02)
    assert breaker.allow_request() is True
    assert breaker.state == CircuitState.HALF_OPEN

    breaker.record_success()
    assert breaker.state == CircuitState.CLOSED
    assert breaker.failure_count == 0


def test_circuit_breaker_reopens_immediately_when_half_open_probe_fails() -> None:
    breaker = CircuitBreaker("primary", failure_threshold=1, reset_timeout_seconds=0.01, success_threshold=1)

    breaker.record_failure()
    assert breaker.state == CircuitState.OPEN

    time.sleep(0.02)
    assert breaker.allow_request() is True
    assert breaker.state == CircuitState.HALF_OPEN

    breaker.record_failure()
    assert breaker.state == CircuitState.OPEN
    assert breaker.transition_log[-1]["reason"] == "probe_failed"


def test_gateway_uses_fallback_route_reason_when_primary_fails() -> None:
    primary = FakeLLMProvider("primary", fail_rate=1.0, base_latency_ms=1, cost_per_1k_tokens=0.001)
    backup = FakeLLMProvider("backup", fail_rate=0.0, base_latency_ms=1, cost_per_1k_tokens=0.001)
    gateway = ReliabilityGateway(
        [primary, backup],
        {
            "primary": CircuitBreaker("primary", failure_threshold=1, reset_timeout_seconds=1),
            "backup": CircuitBreaker("backup", failure_threshold=1, reset_timeout_seconds=1),
        },
    )

    result = gateway.complete("hello world")

    assert result.provider == "backup"
    assert result.route.startswith("fallback:backup:")
    assert result.latency_ms > 0
    assert "provider_error" in result.route


def test_open_circuit_fails_fast_and_gateway_returns_static_fallback() -> None:
    primary = FakeLLMProvider("primary", fail_rate=0.0, base_latency_ms=1, cost_per_1k_tokens=0.001)
    breaker = CircuitBreaker("primary", failure_threshold=1, reset_timeout_seconds=60)
    breaker.record_failure()

    gateway = ReliabilityGateway([primary], {"primary": breaker})
    result = gateway.complete("hello world")

    assert result.route == "static_fallback:all_providers_failed"
    assert result.error == "primary:circuit_open"
    assert result.latency_ms >= 0
