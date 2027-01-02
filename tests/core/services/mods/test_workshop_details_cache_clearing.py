"""Unit tests for WorkshopDetailsCache clearing and validation flows."""

import time
from typing import Any

import pytest

from tests.core.services.mods.workshop_details_cache_fakes import (
    APP_ID,
    FakeDomainCache,
    FakeModsCache,
    make_details_cache,
    valid_details,
    valid_result,
)

# clear_cache*


def test_clear_cache_deletes_details_and_validation_entries() -> None:
    mods_cache = FakeModsCache()
    mods_cache.set_mod_data("12345678", {"result": 1})
    mods_cache.set_mod_data("mod_validation_12345678", valid_result())
    details_cache = make_details_cache(mods_cache=mods_cache)

    details_cache.clear_cache(["12345678"])

    assert sorted(mods_cache.deleted) == [
        "12345678",
        "mod_validation_12345678",
    ]
    assert mods_cache.get_mod_data("12345678") is None


def test_clear_cache_batch_handles_multiple_ids() -> None:
    mods_cache = FakeModsCache()
    details_cache = make_details_cache(mods_cache=mods_cache)

    details_cache.clear_cache_batch(["11111111", "22222222"])

    assert set(mods_cache.deleted) == {
        "11111111",
        "mod_validation_11111111",
        "22222222",
        "mod_validation_22222222",
    }


def test_clear_cache_batch_empty_is_noop() -> None:
    mods_cache = FakeModsCache()
    details_cache = make_details_cache(mods_cache=mods_cache)

    details_cache.clear_cache_batch([])

    assert mods_cache.deleted == []


def test_clear_cache_batch_without_mods_cache_does_not_fail() -> None:
    details_cache = make_details_cache()
    details_cache.clear_cache_batch(["12345678"])


def test_clear_cache_batch_retries_failed_purge() -> None:
    mods_cache = FakeModsCache()
    mods_cache.set_mod_data("12345678", {"result": 1})
    mods_cache.fail_delete_once.add("12345678")
    details_cache = make_details_cache(mods_cache=mods_cache)

    details_cache.clear_cache_batch(["12345678"])

    assert mods_cache.get_mod_data("12345678") is None
    assert mods_cache.deleted.count("12345678") == 1
    assert "mod_validation_12345678" in mods_cache.deleted


@pytest.mark.asyncio
async def test_clear_cache_async_deletes_entries() -> None:
    mods_cache = FakeModsCache()
    mods_cache.set_mod_data("12345678", {"result": 1})
    details_cache = make_details_cache(mods_cache=mods_cache)

    await details_cache.clear_cache_async(["12345678"])

    assert sorted(mods_cache.deleted) == [
        "12345678",
        "mod_validation_12345678",
    ]


@pytest.mark.asyncio
async def test_clear_cache_batch_async_empty_is_noop() -> None:
    mods_cache = FakeModsCache()
    details_cache = make_details_cache(mods_cache=mods_cache)

    await details_cache.clear_cache_batch_async([])

    assert mods_cache.deleted == []


@pytest.mark.asyncio
async def test_clear_cache_batch_async_handles_multiple_ids() -> None:
    mods_cache = FakeModsCache()
    details_cache = make_details_cache(mods_cache=mods_cache)

    await details_cache.clear_cache_batch_async(["11111111", "22222222"])

    assert "11111111" in mods_cache.deleted
    assert "mod_validation_22222222" in mods_cache.deleted


# validate_mods / validate_mods_async


def test_validate_mods_empty_returns_empty() -> None:
    details_cache = make_details_cache()
    assert (
        details_cache.validate_mods(
            mod_ids=[],
            app_id=APP_ID,
            fetch_details=lambda ids, failed: {},
        )
        == {}
    )


def test_validate_mods_all_cached_skips_fetch() -> None:
    cache = FakeDomainCache()
    cache.set_domain("mods", "mod_validation_11111111", valid_result())
    details_cache = make_details_cache(domain_cache=cache)
    calls: list[list[str]] = []

    def _fetch(ids: list[str], failed: set[str]) -> dict[str, Any]:
        calls.append(ids)
        return {}

    result = details_cache.validate_mods(
        mod_ids=["11111111"],
        app_id=APP_ID,
        fetch_details=_fetch,
    )

    assert result["11111111"] == valid_result()
    assert calls == []


def test_validate_mods_fetches_and_stores_results() -> None:
    mods_cache = FakeModsCache()
    details_cache = make_details_cache(mods_cache=mods_cache)
    calls: list[list[str]] = []
    progress: list[tuple[int, int]] = []

    def _fetch(ids: list[str], failed: set[str]) -> dict[str, Any]:
        calls.append(ids)
        return {"11111111": valid_details("11111111")}

    result = details_cache.validate_mods(
        mod_ids=["11111111"],
        app_id=APP_ID,
        fetch_details=_fetch,
        progress_callback=lambda done, total: progress.append((done, total)),
    )

    assert calls == [["11111111"]]
    assert result["11111111"]["valid"] is True
    assert mods_cache.set_batch_calls
    assert progress == [(1, 1)]


@pytest.mark.asyncio
async def test_validate_mods_sync_in_running_loop_returns_cached_only() -> None:
    cache = FakeDomainCache()
    cache.set_domain("mods", "mod_validation_11111111", valid_result())
    details_cache = make_details_cache(domain_cache=cache)
    calls: list[list[str]] = []

    def _fetch(ids: list[str], failed: set[str]) -> dict[str, Any]:
        calls.append(ids)
        return {}

    result = details_cache.validate_mods(
        mod_ids=["11111111", "22222222"],
        app_id=APP_ID,
        fetch_details=_fetch,
    )

    assert result == {"11111111": valid_result()}
    assert calls == []


@pytest.mark.asyncio
async def test_validate_mods_async_fetches_and_stores_results() -> None:
    mods_cache = FakeModsCache()
    details_cache = make_details_cache(mods_cache=mods_cache)
    calls: list[list[str]] = []

    async def _fetch(ids: list[str], failed: set[str]) -> dict[str, Any]:
        calls.append(ids)
        return {"11111111": valid_details("11111111")}

    result = await details_cache.validate_mods_async(
        mod_ids=["11111111"],
        app_id=APP_ID,
        fetch_details=_fetch,
    )

    assert calls == [["11111111"]]
    assert result["11111111"]["valid"] is True
    assert mods_cache.set_batch_calls


@pytest.mark.asyncio
async def test_validate_mods_async_all_cached_skips_fetch() -> None:
    details_cache = make_details_cache(mods_cache=FakeModsCache())
    details_cache.store_validation_results({"mod_validation_11111111": valid_result()})

    async def _fetch(ids: list[str], failed: set[str]) -> dict[str, Any]:
        raise AssertionError("fetch must not be called on cache hit")

    result = await details_cache.validate_mods_async(
        mod_ids=["11111111"],
        app_id=APP_ID,
        fetch_details=_fetch,
    )

    assert result["11111111"] == valid_result()


@pytest.mark.asyncio
async def test_validate_mods_async_empty_returns_empty() -> None:
    details_cache = make_details_cache()

    async def _fetch(ids: list[str], failed: set[str]) -> dict[str, Any]:
        return {}

    assert (
        await details_cache.validate_mods_async(
            mod_ids=[],
            app_id=APP_ID,
            fetch_details=_fetch,
        )
        == {}
    )


def test_validation_store_then_read_roundtrip() -> None:
    mods_cache = FakeModsCache(clock=time.monotonic)
    details_cache = make_details_cache(mods_cache=mods_cache)

    details_cache.store_validation_results({"mod_validation_11111111": valid_result()})
    results: dict[str, dict[str, Any]] = {}
    pending, _ = details_cache.read_validation_cache(["11111111"], None, results)

    assert pending == []
    assert results["11111111"] == valid_result()
