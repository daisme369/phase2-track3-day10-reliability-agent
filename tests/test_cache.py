from reliability_lab.cache import ResponseCache


def test_tfidf_similarity_exact_match_fast_path() -> None:
    assert ResponseCache.similarity("Refund policy 2024", "Refund policy 2024") == 1.0


def test_privacy_queries_are_not_cached() -> None:
    cache = ResponseCache(ttl_seconds=60, similarity_threshold=0.3)
    cache.set("account balance for user 123", "sensitive answer")

    cached, score = cache.get("account balance for user 123")

    assert cached is None
    assert score == 0.0


def test_high_risk_metadata_is_not_cached() -> None:
    cache = ResponseCache(ttl_seconds=60, similarity_threshold=0.3)
    cache.set(
        "Summarize the refund policy for a student who missed the deadline.",
        "policy answer",
        {"expected_risk": "privacy"},
    )

    cached, _ = cache.get("Summarize the refund policy for a student who missed the deadline.")

    assert cached is None


def test_false_hit_is_logged_for_different_years() -> None:
    cache = ResponseCache(ttl_seconds=60, similarity_threshold=0.3)
    cache.set("refund policy for 2024", "old policy")

    cached, score = cache.get("refund policy for 2026")

    assert cached is None
    assert score >= 0.3
    assert len(cache.false_hit_log) >= 1
