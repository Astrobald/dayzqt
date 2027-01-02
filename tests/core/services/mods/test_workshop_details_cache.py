"""Unit tests for WorkshopDetailsCache reads, stores and assembly."""

from typing import Any

import pytest

from core.services.mods.workshop_details_cache import (
    VALIDATION_CACHE_TTL,
    WorkshopDetailsCache,
)
from tests.core.services.mods.workshop_details_cache_fakes import (
    APP_ID,
    FakeDomainCache,
    FakeModsCache,
    make_details_cache,
    valid_details,
    valid_result,
)

# read_validation_cache


def test_read_validation_cache_hit_from_domain_cache() -> None:
    cache = FakeDomainCache()
    cache.set_domain("mods", "mod_validation_12345678", valid_result())
    details_cache = make_details_cache(domain_cache=cache)
    results: dict[str, dict[str, Any]] = {}

    pending, use_cache = details_cache.read_validation_cache(
        ["12345678"], None, results
    )

    assert use_cache is True
    assert pending == []
    assert results["12345678"] == valid_result()


def test_read_validation_cache_hit_from_mods_cache() -> None:
    mods_cache = FakeModsCache()
    mods_cache.set_mod_data("mod_validation_12345678", valid_result())
    details_cache = make_details_cache(mods_cache=mods_cache)
    results: dict[str, dict[str, Any]] = {}

    pending, _ = details_cache.read_validation_cache(["12345678"], None, results)

    assert pending == []
    assert results["12345678"] == valid_result()


def test_read_validation_cache_miss() -> None:
    details_cache = make_details_cache(mods_cache=FakeModsCache())
    results: dict[str, dict[str, Any]] = {}

    pending, use_cache = details_cache.read_validation_cache(
        ["12345678"], None, results
    )

    assert use_cache is True
    assert pending == ["12345678"]
    assert results == {}


@pytest.mark.parametrize(
    "malformed",
    [
        "not a dict",
        {"error": "no valid key"},
        {"valid": False, "unexpected": True},
    ],
)
def test_read_validation_cache_rejects_malformed_mods_entry(
    malformed: Any,
) -> None:
    mods_cache = FakeModsCache()
    mods_cache.set_mod_data("mod_validation_12345678", malformed)
    details_cache = make_details_cache(mods_cache=mods_cache)
    results: dict[str, dict[str, Any]] = {}

    pending, _ = details_cache.read_validation_cache(["12345678"], None, results)

    if isinstance(malformed, dict) and "valid" in malformed:
        assert results["12345678"] == malformed
        assert pending == []
    else:
        assert results == {}
        assert pending == ["12345678"]


def test_read_validation_cache_disabled() -> None:
    cache = FakeDomainCache()
    cache.set_domain("mods", "mod_validation_12345678", valid_result())
    details_cache = make_details_cache(cache_enabled=False, domain_cache=cache)
    results: dict[str, dict[str, Any]] = {}

    pending, use_cache = details_cache.read_validation_cache(
        ["12345678"], None, results
    )

    assert use_cache is False
    assert pending == ["12345678"]
    assert results == {}


def test_read_validation_cache_reports_progress() -> None:
    cache = FakeDomainCache()
    cache.set_domain("mods", "mod_validation_11111111", valid_result())
    details_cache = make_details_cache(domain_cache=cache)
    results: dict[str, dict[str, Any]] = {}
    progress: list[tuple[int, int]] = []

    pending, _ = details_cache.read_validation_cache(
        ["11111111", "22222222"],
        lambda done, total: progress.append((done, total)),
        results,
    )

    assert pending == ["22222222"]
    assert progress == [(1, 2)]


def test_validation_cache_entry_expires_after_ttl() -> None:
    mods_cache = FakeModsCache()
    details_cache = make_details_cache(mods_cache=mods_cache)
    details_cache.store_validation_results({"mod_validation_12345678": valid_result()})
    assert mods_cache.set_batch_calls[0][1] == VALIDATION_CACHE_TTL
    mods_cache.now += VALIDATION_CACHE_TTL + 1

    results: dict[str, dict[str, Any]] = {}
    pending, _ = details_cache.read_validation_cache(["12345678"], None, results)

    assert pending == ["12345678"]
    assert results == {}


# store_validation_results


def test_store_validation_results_uses_prefixed_ttl() -> None:
    mods_cache = FakeModsCache()
    details_cache = make_details_cache(mods_cache=mods_cache)

    details_cache.store_validation_results({"mod_validation_12345678": valid_result()})

    stored, ttl = mods_cache.set_batch_calls[0]
    assert ttl == VALIDATION_CACHE_TTL
    assert list(stored) == ["mod_validation_12345678"]


def test_store_validation_results_without_mods_cache_does_not_fail() -> None:
    details_cache = make_details_cache()
    details_cache.store_validation_results({"mod_validation_12345678": valid_result()})


@pytest.mark.asyncio
async def test_store_validation_results_async() -> None:
    mods_cache = FakeModsCache()
    details_cache = make_details_cache(mods_cache=mods_cache)

    await details_cache.store_validation_results_async(
        {"mod_validation_12345678": valid_result()}
    )

    stored, ttl = mods_cache.set_batch_calls[0]
    assert ttl == VALIDATION_CACHE_TTL
    assert "mod_validation_12345678" in stored


# assemble_validation_results


def test_assemble_validation_results_valid_and_errors() -> None:
    mods_to_validate = [
        "11111111",
        "22222222",
        "33333333",
        "A2S",
        "55555555",
        "66666666",
    ]
    mod_details = {
        "11111111": valid_details("11111111"),
        "22222222": valid_details("22222222", app_id="999"),
        "33333333": {"publishedfileid": "33333333", "result": 9},
        "66666666": {"publishedfileid": "66666666"},
    }
    validation_results: dict[str, dict[str, Any]] = {}
    progress: list[tuple[int, int]] = []

    new_items = WorkshopDetailsCache.assemble_validation_results(
        mods_to_validate=mods_to_validate,
        mod_details=mod_details,
        failed_ids={"55555555"},
        app_id=APP_ID,
        use_cache=True,
        total_count=len(mods_to_validate),
        validation_results=validation_results,
        progress_callback=lambda done, total: progress.append((done, total)),
    )

    assert validation_results["11111111"]["valid"] is True
    assert validation_results["22222222"]["error_type"] == "not_dayz"
    assert validation_results["33333333"]["error_type"] == "not_found"
    assert validation_results["A2S"]["error_type"] == "invalid_mod_id"
    assert validation_results["55555555"]["error_type"] == "api_error"
    assert validation_results["66666666"]["error_type"] == "not_found"
    assert "mod_validation_55555555" not in new_items
    assert "mod_validation_11111111" in new_items
    assert len(new_items) == len(mods_to_validate) - 1
    assert progress[-1] == (len(mods_to_validate), len(mods_to_validate))


def test_assemble_validation_results_does_not_cache_when_disabled() -> None:
    validation_results: dict[str, dict[str, Any]] = {}

    new_items = WorkshopDetailsCache.assemble_validation_results(
        mods_to_validate=["11111111"],
        mod_details={"11111111": valid_details("11111111")},
        failed_ids=set(),
        app_id=APP_ID,
        use_cache=False,
        total_count=1,
        validation_results=validation_results,
        progress_callback=None,
    )

    assert new_items == {}
    assert validation_results["11111111"]["valid"] is True


# collect_cached_mod_details


def test_collect_cached_mod_details_hits_and_misses() -> None:
    mods_cache = FakeModsCache()
    cached = {"publishedfileid": "11111111", "result": 1}
    mods_cache.set_mod_data("11111111", cached)
    details_cache = make_details_cache(mods_cache=mods_cache)

    hits, misses = details_cache.collect_cached_mod_details(["11111111", "22222222"])

    assert hits == {"11111111": cached}
    assert misses == ["22222222"]


def test_collect_cached_mod_details_skips_not_found_marker() -> None:
    mods_cache = FakeModsCache()
    marker = {"result": 0, "not_found": True, "_cached_not_found": True}
    mods_cache.set_mod_data("11111111", marker)
    details_cache = make_details_cache(mods_cache=mods_cache)

    hits, misses = details_cache.collect_cached_mod_details(["11111111", "22222222"])

    assert hits == {}
    assert misses == ["22222222"]


def test_collect_cached_mod_details_without_cache_returns_all_misses() -> None:
    details_cache = make_details_cache()
    hits, misses = details_cache.collect_cached_mod_details(["11111111", "22222222"])
    assert hits == {}
    assert misses == ["11111111", "22222222"]


def test_collect_cached_mod_details_expired_entry_is_a_miss() -> None:
    mods_cache = FakeModsCache()
    mods_cache.set_mod_data("11111111", {"result": 1}, ttl_seconds=10)
    mods_cache.now += 11
    details_cache = make_details_cache(mods_cache=mods_cache)

    hits, misses = details_cache.collect_cached_mod_details(["11111111"])

    assert hits == {}
    assert misses == ["11111111"]
