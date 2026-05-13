from __future__ import annotations

from typing import Any

from reliability_lab.cache import SharedRedisCache


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, dict[str, str]] = {}
        self.expiry: dict[str, int] = {}

    def ping(self) -> bool:
        return True

    def hget(self, key: str, field: str) -> str | None:
        return self.store.get(key, {}).get(field)

    def hset(self, key: str, mapping: dict[str, str]) -> None:
        self.store[key] = dict(mapping)

    def expire(self, key: str, ttl_seconds: int) -> None:
        self.expiry[key] = ttl_seconds

    def scan_iter(self, pattern: str) -> list[str]:
        prefix = pattern[:-1] if pattern.endswith("*") else pattern
        return [key for key in self.store if key.startswith(prefix)]

    def delete(self, key: str) -> None:
        self.store.pop(key, None)
        self.expiry.pop(key, None)

    def close(self) -> None:
        return None


class FailingRedis(FakeRedis):
    def hget(self, key: str, field: str) -> str | None:
        raise RuntimeError("redis unavailable")

    def hset(self, key: str, mapping: dict[str, str]) -> None:
        raise RuntimeError("redis unavailable")


def build_cache(fake_redis: Any, similarity_threshold: float = 0.5) -> SharedRedisCache:
    cache = SharedRedisCache.__new__(SharedRedisCache)
    cache.ttl_seconds = 60
    cache.similarity_threshold = similarity_threshold
    cache.prefix = "rl:test:"
    cache.false_hit_log = []
    cache._redis = fake_redis
    return cache


def test_shared_redis_cache_set_and_exact_get_without_docker() -> None:
    fake_redis = FakeRedis()
    cache = build_cache(fake_redis)

    cache.set("hello world", "response text")
    cached, score = cache.get("hello world")

    assert cached == "response text"
    assert score == 1.0
    assert len(fake_redis.store) == 1


def test_shared_redis_cache_skips_privacy_queries_without_docker() -> None:
    fake_redis = FakeRedis()
    cache = build_cache(fake_redis)

    cache.set("account balance for user 123", "secret")
    cached, score = cache.get("account balance for user 123")

    assert cached is None
    assert score == 0.0
    assert fake_redis.store == {}


def test_shared_redis_cache_logs_false_hit_for_different_years_without_docker() -> None:
    fake_redis = FakeRedis()
    cache = build_cache(fake_redis, similarity_threshold=0.3)

    cache.set("refund policy for 2024", "old policy")
    cached, score = cache.get("refund policy for 2026")

    assert cached is None
    assert score >= 0.3
    assert len(cache.false_hit_log) >= 1


def test_shared_redis_cache_handles_redis_errors_gracefully_without_docker() -> None:
    cache = build_cache(FailingRedis())

    cache.set("hello world", "response text")
    cached, score = cache.get("hello world")

    assert cached is None
    assert score == 0.0
