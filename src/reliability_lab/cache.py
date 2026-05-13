from __future__ import annotations

import hashlib
import math
import re
import time
from collections import Counter
from dataclasses import dataclass
from typing import Any

# ---------------------------------------------------------------------------
# Shared utilities — use these in both ResponseCache and SharedRedisCache
# ---------------------------------------------------------------------------

PRIVACY_PATTERNS = re.compile(
    r"\b(balance|password|credit.card|ssn|social.security|user.\d+|account.\d+)\b",
    re.IGNORECASE,
)


def _is_uncacheable(query: str) -> bool:
    """Return True if query contains privacy-sensitive keywords."""
    return bool(PRIVACY_PATTERNS.search(query))


def _is_high_risk_metadata(metadata: dict[str, str] | None) -> bool:
    if not metadata:
        return False
    risk = metadata.get("expected_risk", "").strip().lower()
    return risk in {"privacy", "high", "high_risk", "high-risk", "regulated"}


def _looks_like_false_hit(query: str, cached_key: str) -> bool:
    """Return True if query and cached key contain different 4-digit numbers (years, IDs)."""
    nums_q = set(re.findall(r"\b\d{4}\b", query))
    nums_c = set(re.findall(r"\b\d{4}\b", cached_key))
    return bool(nums_q and nums_c and nums_q != nums_c)


# ---------------------------------------------------------------------------
# In-memory cache (existing)
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class CacheEntry:
    key: str
    value: str
    created_at: float
    metadata: dict[str, str]


class ResponseCache:
    """Simple in-memory cache skeleton.

    TODO(student): Add a better semantic similarity function and false-hit guardrails.
    Use the module-level _is_uncacheable() and _looks_like_false_hit() helpers in your
    get() and set() methods.  For production, replace with SharedRedisCache.
    """

    def __init__(self, ttl_seconds: int, similarity_threshold: float):
        self.ttl_seconds = ttl_seconds
        self.similarity_threshold = similarity_threshold
        self._entries: list[CacheEntry] = []
        self.false_hit_log: list[dict[str, object]] = []

    def get(self, query: str) -> tuple[str | None, float]:
        if _is_uncacheable(query):
            return None, 0.0

        best_value: str | None = None
        best_score = 0.0
        false_hit_score = 0.0
        now = time.time()
        self._entries = [e for e in self._entries if now - e.created_at <= self.ttl_seconds]
        for entry in self._entries:
            if self._normalized_text(query) == self._normalized_text(entry.key):
                return entry.value, 1.0

            score = self.similarity(query, entry.key)
            if score < best_score:
                continue

            if _looks_like_false_hit(query, entry.key):
                false_hit_score = max(false_hit_score, score)
                self.false_hit_log.append({"query": query, "cached_key": entry.key, "score": score})
                continue

            best_score = score
            best_value = entry.value
        if best_score >= self.similarity_threshold:
            return best_value, best_score
        return None, max(best_score, false_hit_score)

    def set(self, query: str, value: str, metadata: dict[str, str] | None = None) -> None:
        if _is_uncacheable(query) or _is_high_risk_metadata(metadata):
            return
        self._entries.append(CacheEntry(query, value, time.time(), metadata or {}))

    @staticmethod
    def similarity(a: str, b: str) -> float:
        """TF-IDF cosine similarity with an exact-match fast path.

        The IDF weights are built deterministically from the two compared texts,
        which is enough to reward rarer terms without requiring a global corpus.
        """
        normalized_a = ResponseCache._normalized_text(a)
        normalized_b = ResponseCache._normalized_text(b)
        if not normalized_a or not normalized_b:
            return 0.0
        if normalized_a == normalized_b:
            return 1.0

        left_tokens = ResponseCache._tokenize(normalized_a)
        right_tokens = ResponseCache._tokenize(normalized_b)
        if not left_tokens or not right_tokens:
            return 0.0

        left_weights = ResponseCache._tfidf_weights(left_tokens, right_tokens)
        right_weights = ResponseCache._tfidf_weights(right_tokens, left_tokens)
        return ResponseCache._cosine_similarity(left_weights, right_weights)

    @staticmethod
    def _normalized_text(text: str) -> str:
        return " ".join(ResponseCache._tokenize(text))

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        return re.findall(r"\b[a-z0-9]+\b", text.lower())

    @staticmethod
    def _tfidf_weights(tokens: list[str], other_tokens: list[str]) -> dict[str, float]:
        counts = Counter(tokens)
        total = sum(counts.values())
        if total == 0:
            return {}

        other_vocabulary = set(other_tokens)
        weights: dict[str, float] = {}
        for term, count in counts.items():
            tf = count / total
            doc_freq = 1 + int(term in other_vocabulary)
            idf = math.log((1 + 2) / (1 + doc_freq)) + 1.0
            weights[term] = tf * idf
        return weights

    @staticmethod
    def _cosine_similarity(left: dict[str, float], right: dict[str, float]) -> float:
        shared_terms = set(left) & set(right)
        dot_product = sum(left[term] * right[term] for term in shared_terms)
        left_norm = math.sqrt(sum(value * value for value in left.values()))
        right_norm = math.sqrt(sum(value * value for value in right.values()))
        if left_norm == 0.0 or right_norm == 0.0:
            return 0.0
        return dot_product / (left_norm * right_norm)


# ---------------------------------------------------------------------------
# Redis shared cache (new)
# ---------------------------------------------------------------------------


class SharedRedisCache:
    """Redis-backed shared cache for multi-instance deployments.

    TODO(student): Implement the get() and set() methods using Redis commands
    so that cache state is shared across multiple gateway instances.

    Data model (suggested):
        Key    = "{prefix}{query_hash}"   (Redis String namespace)
        Value  = Redis Hash with fields:  "query", "response"
        TTL    = Redis EXPIRE (automatic cleanup — no manual eviction)

    For similarity lookup: SCAN all keys with self.prefix, HGET each entry's
    "query" field, compute similarity locally via ResponseCache.similarity().

    Provided helpers:
        _is_uncacheable(query)          — True if privacy-sensitive
        _looks_like_false_hit(q, key)   — True if 4-digit numbers differ
        self._query_hash(query)         — deterministic short hash for Redis key
        ResponseCache.similarity(a, b)  — reuse your improved similarity function
    """

    def __init__(
        self,
        redis_url: str,
        ttl_seconds: int,
        similarity_threshold: float,
        prefix: str = "rl:cache:",
    ):
        import redis as redis_lib

        self.ttl_seconds = ttl_seconds
        self.similarity_threshold = similarity_threshold
        self.prefix = prefix
        self.false_hit_log: list[dict[str, object]] = []
        self._redis: Any = redis_lib.Redis.from_url(redis_url, decode_responses=True)

    def ping(self) -> bool:
        """Check Redis connectivity."""
        try:
            return bool(self._redis.ping())
        except Exception:
            return False

    def get(self, query: str) -> tuple[str | None, float]:
        """Look up a cached response from Redis.

        TODO(student): Implement cache lookup.  Suggested steps:
        1. Return (None, 0.0) if _is_uncacheable(query)
        2. Build exact-match key: f"{self.prefix}{self._query_hash(query)}"
        3. Try self._redis.hget(key, "response") — if found return (response, 1.0)
        4. Otherwise self._redis.scan_iter(f"{self.prefix}*") to iterate all cached keys
        5. For each key, HGET "query" field and compute
           ResponseCache.similarity(query, cached_query)
        6. Track best match that is >= self.similarity_threshold
        7. Before returning a match, check _looks_like_false_hit(); if true,
           append to self.false_hit_log and return (None, best_score)
        """
        if _is_uncacheable(query):
            return None, 0.0

        try:
            exact_key = f"{self.prefix}{self._query_hash(query)}"
            exact_response = self._redis.hget(exact_key, "response")
            if exact_response is not None:
                return exact_response, 1.0

            best_value: str | None = None
            best_score = 0.0
            false_hit_score = 0.0
            for key in self._redis.scan_iter(f"{self.prefix}*"):
                cached_query = self._redis.hget(key, "query")
                if not cached_query:
                    continue

                score = ResponseCache.similarity(query, cached_query)
                if score < best_score:
                    continue

                if _looks_like_false_hit(query, cached_query):
                    false_hit_score = max(false_hit_score, score)
                    self.false_hit_log.append({"query": query, "cached_key": cached_query, "score": score})
                    continue

                cached_response = self._redis.hget(key, "response")
                if cached_response is None:
                    continue
                best_score = score
                best_value = cached_response

            if best_score >= self.similarity_threshold:
                return best_value, best_score
            return None, max(best_score, false_hit_score)
        except Exception:
            return None, 0.0

    def set(self, query: str, value: str, metadata: dict[str, str] | None = None) -> None:
        """Store a response in Redis with TTL.

        TODO(student): Implement cache storage.  Suggested steps:
        1. Return immediately if _is_uncacheable(query)
        2. Build key: f"{self.prefix}{self._query_hash(query)}"
        3. self._redis.hset(key, mapping={"query": query, "response": value})
        4. self._redis.expire(key, self.ttl_seconds)
        """
        if _is_uncacheable(query) or _is_high_risk_metadata(metadata):
            return

        key = f"{self.prefix}{self._query_hash(query)}"
        payload = {"query": query, "response": value}
        if metadata:
            payload.update(metadata)
        try:
            self._redis.hset(key, mapping=payload)
            self._redis.expire(key, self.ttl_seconds)
        except Exception:
            return

    def flush(self) -> None:
        """Remove all entries with this cache prefix (for testing)."""
        for key in self._redis.scan_iter(f"{self.prefix}*"):
            self._redis.delete(key)

    def close(self) -> None:
        """Close Redis connection."""
        if self._redis is not None:
            self._redis.close()

    @staticmethod
    def _query_hash(query: str) -> str:
        """Deterministic short hash for a query string."""
        return hashlib.md5(query.lower().strip().encode()).hexdigest()[:12]
