from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter

from reliability_lab.cache import ResponseCache, SharedRedisCache
from reliability_lab.circuit_breaker import CircuitBreaker, CircuitOpenError
from reliability_lab.providers import FakeLLMProvider, ProviderError, ProviderResponse


@dataclass(slots=True)
class GatewayResponse:
    text: str
    route: str
    provider: str | None
    cache_hit: bool
    latency_ms: float
    estimated_cost: float
    error: str | None = None


class ReliabilityGateway:
    """Routes requests through cache, circuit breakers, and fallback providers."""

    def __init__(
        self,
        providers: list[FakeLLMProvider],
        breakers: dict[str, CircuitBreaker],
        cache: ResponseCache | SharedRedisCache | None = None,
    ):
        self.providers = providers
        self.breakers = breakers
        self.cache = cache

    def complete(self, prompt: str) -> GatewayResponse:
        """Return a reliable response or a static fallback.

        TODO(student): Improve route reasons, cache safety checks, and error handling.
        TODO(student): Add cost budget check — if cumulative cost exceeds a threshold,
        skip expensive providers and route to cache or cheaper fallback.
        """
        started_at = perf_counter()

        def total_latency_ms() -> float:
            return (perf_counter() - started_at) * 1000

        if self.cache is not None:
            try:
                cached, score = self.cache.get(prompt)
            except Exception:
                cached, score = None, 0.0
            if cached is not None:
                return GatewayResponse(
                    text=cached,
                    route=f"cache_hit:{score:.2f}",
                    provider=None,
                    cache_hit=True,
                    latency_ms=total_latency_ms(),
                    estimated_cost=0.0,
                )

        last_error: str | None = None
        previous_failure_reason: str | None = None
        for index, provider in enumerate(self.providers):
            breaker = self.breakers[provider.name]
            try:
                response: ProviderResponse = breaker.call(provider.complete, prompt)
                if self.cache is not None:
                    try:
                        self.cache.set(prompt, response.text, {"provider": provider.name})
                    except Exception:
                        pass
                if index == 0:
                    route = f"primary:{provider.name}"
                else:
                    fallback_reason = previous_failure_reason or "upstream_unavailable"
                    route = f"fallback:{provider.name}:after_{fallback_reason}"
                return GatewayResponse(
                    text=response.text,
                    route=route,
                    provider=provider.name,
                    cache_hit=False,
                    latency_ms=total_latency_ms(),
                    estimated_cost=response.estimated_cost,
                )
            except CircuitOpenError:
                last_error = f"{provider.name}:circuit_open"
                previous_failure_reason = f"{provider.name}_circuit_open"
                continue
            except ProviderError as exc:
                last_error = str(exc)
                previous_failure_reason = f"{provider.name}_provider_error"
                continue
            except Exception as exc:
                last_error = str(exc)
                previous_failure_reason = f"{provider.name}_unexpected_error"
                continue

        return GatewayResponse(
            text="The service is temporarily degraded. Please try again soon.",
            route="static_fallback:all_providers_failed",
            provider=None,
            cache_hit=False,
            latency_ms=total_latency_ms(),
            estimated_cost=0.0,
            error=last_error,
        )
