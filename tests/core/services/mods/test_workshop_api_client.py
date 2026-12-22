"""Unit tests for WorkshopAPIClient (pure logic, no network)."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.mods.workshop_api_client import WorkshopAPIClient
from core.services.network.async_http_client import RestClient
from core.services.steam.steam_rate_limit_service import SteamRateLimitService
from tests.core.services.mods.workshop_api_fakes import (
    FakeCache,
    FakePrefs,
    FakeResponse,
    make_workshop_client,
)

# validate_mod_id_format


def test_mod_id_empty() -> None:
    ok, msg = WorkshopAPIClient.validate_mod_id_format("")
    assert ok is False and "empty" in msg


def test_mod_id_non_numeric() -> None:
    ok, msg = WorkshopAPIClient.validate_mod_id_format("abc")
    assert ok is False and "digits" in msg


def test_mod_id_too_short() -> None:
    ok, msg = WorkshopAPIClient.validate_mod_id_format("123")
    assert ok is False and "8-12" in msg


def test_mod_id_too_long() -> None:
    ok, msg = WorkshopAPIClient.validate_mod_id_format("1234567890123")
    assert ok is False and "8-12" in msg


def test_mod_id_eight_digits_warning() -> None:
    ok, msg = WorkshopAPIClient.validate_mod_id_format("12345678")
    assert ok is True and "Warning" in msg


def test_mod_id_eleven_digits_warning() -> None:
    ok, msg = WorkshopAPIClient.validate_mod_id_format("12345678901")
    assert ok is True and "Warning" in msg


def test_mod_id_twelve_digits_warning() -> None:
    ok, msg = WorkshopAPIClient.validate_mod_id_format("123456789012")
    assert ok is True and "Warning" in msg


def test_mod_id_nine_digits_valid() -> None:
    assert WorkshopAPIClient.validate_mod_id_format("123456789") == (True, "")


def test_mod_id_ten_digits_valid() -> None:
    assert WorkshopAPIClient.validate_mod_id_format("1234567890") == (True, "")


# __init__


def test_init_no_http_client() -> None:
    client = make_workshop_client(http_client=None)
    assert client.http_client is None
    assert client.steam_api is None


def test_init_with_http_client() -> None:
    client = make_workshop_client(http_client=MagicMock())
    assert client.http_client is not None
    assert client.steam_api is not None


# validate_mods


def test_validate_mods_empty() -> None:
    assert make_workshop_client().validate_mods([]) == {}


def test_validate_mods_invalid_mod_id() -> None:
    client = make_workshop_client()
    res = client.validate_mods(["A2S"])
    assert res["A2S"]["valid"] is False
    assert res["A2S"]["error_type"] == "invalid_mod_id"


def test_validate_mods_not_found() -> None:
    client = make_workshop_client()
    res = client.validate_mods(["12345678"])
    assert res["12345678"]["valid"] is False
    assert res["12345678"]["error_type"] == "not_found"


def test_validate_mods_cache_disabled() -> None:
    client = make_workshop_client(prefs=FakePrefs({"mod_cache_enabled": False}))
    res = client.validate_mods(["12345678"])
    assert res["12345678"]["error_type"] == "not_found"


# detect_orphaned_mods


def test_detect_orphaned_empty() -> None:
    assert make_workshop_client().detect_orphaned_mods([]) == {
        "orphaned": [],
        "available": [],
        "unknown": [],
    }


def test_detect_orphaned() -> None:
    out = make_workshop_client().detect_orphaned_mods(["12345678"])
    assert out["orphaned"] == ["12345678"]
    assert out["available"] == []


# clear_cache


def test_clear_cache_batch_empty() -> None:
    cache = FakeCache()
    make_workshop_client(cache=cache).clear_cache_batch([])
    assert cache.deleted == []


def test_clear_cache_batch_deletes() -> None:
    cache = FakeCache()
    make_workshop_client(cache=cache).clear_cache_batch(["12345678"])
    assert cache.deleted == []


def test_clear_cache_delegates() -> None:
    cache = FakeCache()
    make_workshop_client(cache=cache).clear_cache(["12345678"])
    assert cache.deleted == []


# get_mod_details_async / validate_mods_async (Steam API path, HTTP mocked)


@pytest.mark.asyncio
async def test_get_mod_details_async_empty() -> None:
    assert await make_workshop_client().get_mod_details_async([]) == {}


@pytest.mark.asyncio
async def test_get_mod_details_async_from_cache() -> None:
    cached: dict[str, Any] = {
        "publishedfileid": "12345678",
        "consumer_app_id": "221100",
        "result": 1,
    }
    mods_cache = MagicMock()
    mods_cache.get_mod_data.return_value = cached
    client = make_workshop_client(mods_cache=mods_cache)
    with (
        patch.object(RestClient, "post", new_callable=AsyncMock) as post_mock,
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = await client.get_mod_details_async(["12345678"])
    assert result["12345678"] == cached
    post_mock.assert_not_called()


@pytest.mark.asyncio
async def test_get_mod_details_async_from_api() -> None:
    api_data: dict[str, Any] = {
        "response": {
            "publishedfiledetails": [
                {
                    "publishedfileid": "12345678",
                    "consumer_app_id": "221100",
                    "result": 1,
                }
            ]
        }
    }
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = await client.get_mod_details_async(["12345678"])
    assert result["12345678"]["publishedfileid"] == "12345678"


@pytest.mark.asyncio
async def test_get_mod_details_async_api_status_error() -> None:
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse({}, status_code=500),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        assert await client.get_mod_details_async(["12345678"]) == {}


@pytest.mark.asyncio
async def test_get_mod_details_async_api_empty_results() -> None:
    api_data: dict[str, Any] = {"response": {"publishedfiledetails": []}}
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        assert await client.get_mod_details_async(["12345678"]) == {}


@pytest.mark.asyncio
async def test_get_mod_details_async_api_connection_error() -> None:
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    with (
        patch.object(
            RestClient, "post", new_callable=AsyncMock, side_effect=OSError("boom")
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        assert await client.get_mod_details_async(["12345678"]) == {}


@pytest.mark.asyncio
async def test_get_mod_details_async_filters_invalid_ids() -> None:
    api_data: dict[str, Any] = {
        "response": {
            "publishedfiledetails": [
                {
                    "publishedfileid": "12345678",
                    "consumer_app_id": "221100",
                    "result": 1,
                }
            ]
        }
    }
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    progress: list[tuple[int, int]] = []

    def _cb(count: int, total: int) -> None:
        progress.append((count, total))

    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = await client.get_mod_details_async(
            ["A2S", "12345678"], progress_callback=_cb
        )
    assert "12345678" in result
    assert "A2S" not in result
    assert progress  # progress callback was invoked


@pytest.mark.asyncio
async def test_get_mod_details_async_force_refresh_clears_cache() -> None:
    cached: dict[str, Any] = {
        "publishedfileid": "12345678",
        "consumer_app_id": "221100",
        "result": 1,
    }
    mods_cache = MagicMock()
    mods_cache.get_mod_data.return_value = cached
    cache = FakeCache()
    client = make_workshop_client(cache=cache, mods_cache=mods_cache)
    with (
        patch.object(RestClient, "post", new_callable=AsyncMock) as post_mock,
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = await client.get_mod_details_async(["12345678"], force_refresh=True)
    mods_cache.delete_mod_data.assert_any_call("12345678")
    mods_cache.delete_mod_data.assert_any_call("mod_validation_12345678")
    assert result["12345678"] == cached
    post_mock.assert_not_called()


@pytest.mark.asyncio
async def test_validate_mods_async_cached() -> None:
    cached: dict[str, Any] = {
        "valid": True,
        "error_type": None,
        "error_message": None,
        "details": {},
    }
    cache = MagicMock()
    cache.get_domain.return_value = cached
    client = make_workshop_client(cache=cache, mods_cache=MagicMock())
    result = await client.validate_mods_async(["12345678"])
    assert result["12345678"] == cached


@pytest.mark.asyncio
async def test_validate_mods_async_not_found() -> None:
    api_data: dict[str, Any] = {"response": {"publishedfiledetails": []}}
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = await client.validate_mods_async(["12345678"])
    assert result["12345678"]["valid"] is False
    assert result["12345678"]["error_type"] == "not_found"


@pytest.mark.asyncio
async def test_validate_mods_async_valid_and_cached() -> None:
    api_data: dict[str, Any] = {
        "response": {
            "publishedfiledetails": [
                {
                    "publishedfileid": "12345678",
                    "consumer_app_id": "221100",
                    "result": 1,
                }
            ]
        }
    }
    cache = FakeCache()  # miss on get_domain -> fetch then cache
    mods_cache = MagicMock()
    mods_cache.get_mod_data.return_value = None  # cache miss -> go to API
    mods_cache.set_mods_batch.return_value = {
        "stored": 1,
        "updated": 0,
        "deleted": 0,
    }
    client = make_workshop_client(
        cache=cache,
        mods_cache=mods_cache,
        http_client=MagicMock(),
        prefs=FakePrefs({"mod_cache_enabled": True}),
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ) as post_mock,
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = await client.validate_mods_async(["12345678"])
    assert result["12345678"]["valid"] is True
    post_mock.assert_called_once()
    mods_cache.set_mods_batch.assert_called_once()
    assert mods_cache.set_mods_batch.call_args.kwargs["ttl_seconds"] == 3600


@pytest.mark.asyncio
async def test_validate_mods_async_not_dayz() -> None:
    api_data: dict[str, Any] = {
        "response": {
            "publishedfiledetails": [
                {"publishedfileid": "12345678", "consumer_app_id": "999", "result": 1}
            ]
        }
    }
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = await client.validate_mods_async(["12345678"])
    assert result["12345678"]["error_type"] == "not_dayz"


@pytest.mark.asyncio
async def test_validate_mods_async_caches_under_validation_prefix() -> None:
    """Validation results are stored under mod_validation_ keys, not bare IDs."""
    api_data: dict[str, Any] = {
        "response": {
            "publishedfiledetails": [
                {
                    "publishedfileid": "12345678",
                    "consumer_app_id": "221100",
                    "result": 1,
                }
            ]
        }
    }
    mods_cache = MagicMock()
    mods_cache.get_mod_data.return_value = None
    mods_cache.set_mods_batch.return_value = {"stored": 1, "updated": 0, "deleted": 0}
    client = make_workshop_client(
        cache=FakeCache(),
        mods_cache=mods_cache,
        http_client=MagicMock(),
        prefs=FakePrefs({"mod_cache_enabled": True}),
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = await client.validate_mods_async(["12345678"])
    assert result["12345678"]["valid"] is True
    stored = mods_cache.set_mods_batch.call_args[0][0]
    assert "mod_validation_12345678" in stored
    assert "12345678" not in stored


@pytest.mark.asyncio
async def test_validate_mods_async_reads_mods_cache_validation() -> None:
    """A stored validation result short-circuits the details fetch."""
    cached: dict[str, Any] = {
        "valid": True,
        "error_type": None,
        "error_message": None,
        "details": {},
    }
    mods_cache = MagicMock()

    def _get_mod_data(key: str) -> Any:
        return cached if key == "mod_validation_12345678" else None

    mods_cache.get_mod_data.side_effect = _get_mod_data
    client = make_workshop_client(cache=FakeCache(), mods_cache=mods_cache)
    with patch.object(
        client, "get_mod_details_async", new_callable=AsyncMock
    ) as details_mock:
        result = await client.validate_mods_async(["12345678"])
    assert result["12345678"] == cached
    details_mock.assert_not_called()


def test_validate_mods_caches_under_validation_prefix() -> None:
    """Sync validate_mods also stores results under mod_validation_ keys."""
    api_data: dict[str, Any] = {
        "response": {
            "publishedfiledetails": [
                {
                    "publishedfileid": "12345678",
                    "consumer_app_id": "221100",
                    "result": 1,
                }
            ]
        }
    }
    mods_cache = MagicMock()
    mods_cache.get_mod_data.return_value = None
    mods_cache.set_mods_batch.return_value = {"stored": 1, "updated": 0, "deleted": 0}
    client = make_workshop_client(
        cache=FakeCache(),
        mods_cache=mods_cache,
        http_client=MagicMock(),
        prefs=FakePrefs({"mod_cache_enabled": True}),
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = client.validate_mods(["12345678"])
    assert result["12345678"]["valid"] is True
    stored = mods_cache.set_mods_batch.call_args[0][0]
    assert "mod_validation_12345678" in stored
    assert "12345678" not in stored


# get_mod_details (sync wrapper)


def test_get_mod_details_sync_no_http_client() -> None:
    assert make_workshop_client(http_client=None).get_mod_details(["12345678"]) == {}


def test_get_mod_details_sync_runs_async() -> None:
    api_data: dict[str, Any] = {
        "response": {
            "publishedfiledetails": [
                {
                    "publishedfileid": "12345678",
                    "consumer_app_id": "221100",
                    "result": 1,
                }
            ]
        }
    }
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = client.get_mod_details(["12345678"])
    assert result["12345678"]["publishedfileid"] == "12345678"


@pytest.mark.asyncio
async def test_get_mod_details_sync_running_loop() -> None:
    client = make_workshop_client(http_client=MagicMock())
    assert client.get_mod_details(["12345678"]) == {}


# get_mod_details_async branches


@pytest.mark.asyncio
async def test_get_mod_details_async_cached_not_found_marker() -> None:
    mods_cache = MagicMock()
    mods_cache.get_mod_data.return_value = WorkshopAPIClient.NOT_FOUND_MARKER
    client = make_workshop_client(mods_cache=mods_cache)
    with (
        patch.object(RestClient, "post", new_callable=AsyncMock) as post_mock,
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = await client.get_mod_details_async(["12345678"])
    assert result == {}
    post_mock.assert_not_called()


@pytest.mark.asyncio
async def test_get_mod_details_async_uses_api_key() -> None:
    api_data: dict[str, Any] = {
        "response": {
            "publishedfiledetails": [
                {
                    "publishedfileid": "12345678",
                    "consumer_app_id": "221100",
                    "result": 1,
                }
            ]
        }
    }
    client = make_workshop_client(
        http_client=MagicMock(),
        prefs=FakePrefs({"mod_cache_enabled": False, "steam_api_key": "SECRET"}),
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ) as post_mock,
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        await client.get_mod_details_async(["12345678"])
    assert post_mock.call_args.kwargs["data"]["key"] == "SECRET"


@pytest.mark.asyncio
async def test_get_mod_details_async_steam_api_unavailable() -> None:
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    client.steam_api = None
    with patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock):
        result = await client.get_mod_details_async(["12345678"])
    assert result == {}


# validate_mods (sync) branches


def test_validate_mods_valid() -> None:
    api_data: dict[str, Any] = {
        "response": {
            "publishedfiledetails": [
                {
                    "publishedfileid": "12345678",
                    "consumer_app_id": "221100",
                    "result": 1,
                }
            ]
        }
    }
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = client.validate_mods(["12345678"])
    assert result["12345678"]["valid"] is True


def test_validate_mods_not_dayz() -> None:
    api_data: dict[str, Any] = {
        "response": {
            "publishedfiledetails": [
                {
                    "publishedfileid": "12345678",
                    "consumer_app_id": "999",
                    "result": 1,
                }
            ]
        }
    }
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = client.validate_mods(["12345678"])
    assert result["12345678"]["error_type"] == "not_dayz"


def test_validate_mods_result_not_one() -> None:
    api_data: dict[str, Any] = {
        "response": {
            "publishedfiledetails": [
                {
                    "publishedfileid": "12345678",
                    "consumer_app_id": "221100",
                    "result": 9,
                }
            ]
        }
    }
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = client.validate_mods(["12345678"])
    assert result["12345678"]["error_type"] == "not_found"


def test_validate_mods_all_cached_with_progress() -> None:
    cached: dict[str, Any] = {
        "valid": True,
        "error_type": None,
        "error_message": None,
        "details": {},
    }
    cache = FakeCache()
    cache.set_domain("mods", "mod_validation_12345678", cached)
    progress: list[tuple[int, int]] = []

    def _cb(count: int, total: int) -> None:
        progress.append((count, total))

    result = make_workshop_client(cache=cache).validate_mods(
        ["12345678"], progress_callback=_cb
    )
    assert result["12345678"] == cached
    assert progress


def test_validate_mods_caches_results_with_progress() -> None:
    api_data: dict[str, Any] = {
        "response": {
            "publishedfiledetails": [
                {
                    "publishedfileid": "12345678",
                    "consumer_app_id": "221100",
                    "result": 1,
                }
            ]
        }
    }
    mods_cache = MagicMock()
    mods_cache.get_mod_data.return_value = None
    mods_cache.set_mods_batch.return_value = {
        "stored": 1,
        "updated": 0,
        "deleted": 0,
    }
    progress: list[tuple[int, int]] = []

    def _cb(count: int, total: int) -> None:
        progress.append((count, total))

    client = make_workshop_client(
        http_client=MagicMock(),
        mods_cache=mods_cache,
        prefs=FakePrefs({"mod_cache_enabled": True}),
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = client.validate_mods(["12345678"], progress_callback=_cb)
    assert result["12345678"]["valid"] is True
    mods_cache.set_mods_batch.assert_called_once()
    assert progress


@pytest.mark.asyncio
async def test_validate_mods_async_context_early_return() -> None:
    cached: dict[str, Any] = {
        "valid": True,
        "error_type": None,
        "error_message": None,
        "details": {},
    }
    cache = MagicMock()

    def _get_domain(domain: str, key: str, **kwargs: Any) -> Any | None:
        return cached if key == "mod_validation_12345678" else None

    cache.get_domain.side_effect = _get_domain
    client = make_workshop_client(cache=cache)
    result = client.validate_mods(["12345678", "99999999"])
    assert result == {"12345678": cached}


# validate_mods_async branches


@pytest.mark.asyncio
async def test_validate_mods_async_all_cached_with_progress() -> None:
    cached: dict[str, Any] = {
        "valid": True,
        "error_type": None,
        "error_message": None,
        "details": {},
    }
    cache = MagicMock()
    cache.get_domain.return_value = cached
    progress: list[tuple[int, int]] = []

    def _cb(count: int, total: int) -> None:
        progress.append((count, total))

    result = await make_workshop_client(
        cache=cache, mods_cache=MagicMock()
    ).validate_mods_async(["12345678"], progress_callback=_cb)
    assert result["12345678"] == cached
    assert progress


@pytest.mark.asyncio
async def test_validate_mods_async_result_not_one() -> None:
    api_data: dict[str, Any] = {
        "response": {
            "publishedfiledetails": [
                {
                    "publishedfileid": "12345678",
                    "consumer_app_id": "221100",
                    "result": 9,
                }
            ]
        }
    }
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = await client.validate_mods_async(["12345678"])
    assert result["12345678"]["error_type"] == "not_found"


@pytest.mark.asyncio
async def test_validate_mods_async_progress_during_processing() -> None:
    api_data: dict[str, Any] = {
        "response": {
            "publishedfiledetails": [
                {
                    "publishedfileid": "12345678",
                    "consumer_app_id": "221100",
                    "result": 1,
                }
            ]
        }
    }
    progress: list[tuple[int, int]] = []

    def _cb(count: int, total: int) -> None:
        progress.append((count, total))

    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(api_data),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        await client.validate_mods_async(["12345678"], progress_callback=_cb)
    assert progress


# clear_cache_async / clear_cache_batch_async


@pytest.mark.asyncio
async def test_clear_cache_async_delegates() -> None:
    cache = FakeCache()
    await make_workshop_client(cache=cache).clear_cache_async(["12345678"])
    assert cache.deleted == []


@pytest.mark.asyncio
async def test_clear_cache_batch_async_empty() -> None:
    cache = FakeCache()
    await make_workshop_client(cache=cache).clear_cache_batch_async([])
    assert cache.deleted == []


@pytest.mark.asyncio
async def test_clear_cache_batch_async_deletes() -> None:
    cache = FakeCache()
    await make_workshop_client(cache=cache).clear_cache_batch_async(["12345678"])
    assert cache.deleted == []


# validate_mods_async empty guard


@pytest.mark.asyncio
async def test_validate_mods_async_empty() -> None:
    assert await make_workshop_client().validate_mods_async([]) == {}


# detect_orphaned_mods (available branch + info log)


def test_detect_orphaned_available() -> None:
    client = make_workshop_client()
    with patch.object(
        WorkshopAPIClient,
        "validate_mods",
        return_value={"12345678": {"error_type": None, "valid": True}},
    ):
        result = client.detect_orphaned_mods(["12345678"])
    assert result["available"] == ["12345678"]
    assert result["orphaned"] == []


# unsubscribe_mods


@pytest.mark.asyncio
async def test_unsubscribe_mods_success() -> None:
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"steam_api_key": "k"})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse({}),
        ) as post_mock,
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        report = await client.unsubscribe_mods(["1559212036", "1565871491"])

    assert report["unsubscribed"] == ["1559212036", "1565871491"]
    assert report["failed"] == {}
    assert report["skipped"] == []
    assert report["total"] == 2
    assert post_mock.call_count == 2
    payload = post_mock.call_args_list[0].kwargs["data"]
    assert payload["publishedfileid"] == "1559212036"
    assert payload["key"] == "k"


@pytest.mark.asyncio
async def test_unsubscribe_mods_partial_failure() -> None:
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"steam_api_key": "k"})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            side_effect=[FakeResponse({}, status_code=500), FakeResponse({})],
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        report = await client.unsubscribe_mods(["1111111111", "2222222222"])

    assert report["unsubscribed"] == ["2222222222"]
    assert "HTTP 500" in report["failed"]["1111111111"]


@pytest.mark.asyncio
async def test_unsubscribe_mods_without_api_key() -> None:
    client = make_workshop_client(http_client=MagicMock(), prefs=FakePrefs())
    report = await client.unsubscribe_mods(["1111111111", "2222222222"])
    assert report["unsubscribed"] == []
    assert report["skipped"] == ["1111111111", "2222222222"]
    assert report["failed"] == {}


@pytest.mark.asyncio
async def test_unsubscribe_mods_skips_invalid_format() -> None:
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"steam_api_key": "k"})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse({}),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        report = await client.unsubscribe_mods(["abc", "2222222222"])

    assert report["skipped"] == ["abc"]
    assert report["unsubscribed"] == ["2222222222"]


@pytest.mark.asyncio
async def test_unsubscribe_mods_http_error_recorded() -> None:
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"steam_api_key": "k"})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            side_effect=ConnectionError("network down"),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        report = await client.unsubscribe_mods(["1111111111"])

    assert report["unsubscribed"] == []
    assert "network down" in report["failed"]["1111111111"]


@pytest.mark.asyncio
async def test_unsubscribe_mods_reports_progress() -> None:
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"steam_api_key": "k"})
    )
    progress: list[tuple[int, int]] = []
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse({}),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        await client.unsubscribe_mods(
            ["1111111111", "2222222222"],
            progress_callback=lambda done, total: progress.append((done, total)),
        )

    assert progress == [(1, 2), (2, 2)]


# subscribe_mods


@pytest.mark.asyncio
async def test_subscribe_mods_success() -> None:
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"steam_api_key": "k"})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse({}),
        ) as post_mock,
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        report = await client.subscribe_mods(["1559212036", "1565871491"])

    assert report["subscribed"] == ["1559212036", "1565871491"]
    assert report["failed"] == {}
    assert report["skipped"] == []
    assert report["total"] == 2
    assert post_mock.call_count == 2
    assert "Subscribe/v1" in post_mock.call_args_list[0].args[0]
    payload = post_mock.call_args_list[0].kwargs["data"]
    assert payload["publishedfileid"] == "1559212036"
    assert payload["key"] == "k"


@pytest.mark.asyncio
async def test_subscribe_mods_without_api_key() -> None:
    client = make_workshop_client(http_client=MagicMock(), prefs=FakePrefs())
    report = await client.subscribe_mods(["1111111111", "2222222222"])
    assert report["subscribed"] == []
    assert report["skipped"] == ["1111111111", "2222222222"]
    assert report["failed"] == {}


@pytest.mark.asyncio
async def test_subscribe_mods_partial_failure() -> None:
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"steam_api_key": "k"})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            side_effect=[FakeResponse({}, status_code=500), FakeResponse({})],
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        report = await client.subscribe_mods(["1111111111", "2222222222"])

    assert report["subscribed"] == ["2222222222"]
    assert "HTTP 500" in report["failed"]["1111111111"]


# R23 — a forced refresh must also clear the mods cache service


def test_clear_cache_batch_also_clears_the_mods_cache() -> None:
    """The mod details are served by the mods cache: it must be cleared too."""
    mods_cache = MagicMock()
    # The purge is verified by re-reading the cache: simulate a successful
    # deletion.
    mods_cache.get_mod_data.return_value = None
    client = make_workshop_client(mods_cache=mods_cache)

    client.clear_cache_batch(["12345678"])

    mods_cache.delete_mod_data.assert_any_call("12345678")
    mods_cache.delete_mod_data.assert_any_call("mod_validation_12345678")
    assert mods_cache.delete_mod_data.call_count == 2


@pytest.mark.asyncio
async def test_clear_cache_batch_async_also_clears_the_mods_cache() -> None:
    """The async variant clears the mods cache as well."""
    mods_cache = MagicMock()
    mods_cache.get_mod_data.return_value = None
    client = make_workshop_client(mods_cache=mods_cache)

    await client.clear_cache_batch_async(["12345678"])

    mods_cache.delete_mod_data.assert_any_call("12345678")
    mods_cache.delete_mod_data.assert_any_call("mod_validation_12345678")
    assert mods_cache.delete_mod_data.call_count == 2
