"""Extended tests for SteamUserAPIClient covering retry, error, and edge paths."""

from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from core.services.steam.steam_user_api_client import SteamUserAPIClient


def _client(preferences_controller: MagicMock) -> SteamUserAPIClient:
    return SteamUserAPIClient(preferences_controller)


def _mock_prefs(api_key: str | None = "0123456789ABCDEF0123456789ABCDEF") -> MagicMock:
    mock = MagicMock()
    mock.get.return_value = api_key
    return mock


# _validate_steam_api_key_format


class TestValidateApiKeyFormat:
    def test_empty_key(self) -> None:
        assert SteamUserAPIClient._validate_steam_api_key_format("") is False

    def test_short_key(self) -> None:
        assert SteamUserAPIClient._validate_steam_api_key_format("abc123") is False

    def test_non_hex_key(self) -> None:
        assert SteamUserAPIClient._validate_steam_api_key_format("g" * 32) is False

    def test_valid_key(self) -> None:
        assert (
            SteamUserAPIClient._validate_steam_api_key_format(
                "0123456789ABCDEF0123456789ABCDEF"
            )
            is True
        )

    def test_stripped_key(self) -> None:
        assert (
            SteamUserAPIClient._validate_steam_api_key_format(
                " 0123456789ABCDEF0123456789ABCDEF "
            )
            is True
        )


# validate_steam_api_key - error and retry paths


class TestValidateSteamApiKey:
    @pytest.mark.asyncio
    async def test_no_api_key_configured(self) -> None:
        prefs = _mock_prefs(None)
        client = _client(prefs)
        assert await client.validate_steam_api_key() is False

    @pytest.mark.asyncio
    async def test_invalid_format_key(self) -> None:
        prefs = _mock_prefs("bad")
        client = _client(prefs)
        assert await client.validate_steam_api_key() is False

    @pytest.mark.asyncio
    async def test_rate_limited_then_success(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        bad_response = AsyncMock()
        bad_response.status = 429
        bad_response.text = AsyncMock(return_value="rate limited")
        good_response = AsyncMock()
        good_response.status = 200
        good_response.json = AsyncMock(
            return_value={"response": {"players": [{"steamid": "76561197960287930"}]}}
        )
        with patch("aiohttp.ClientSession.get") as mock_get:
            mock_get.return_value.__aenter__.return_value = bad_response
            mock_get.return_value.__aenter__.return_value = good_response
            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch(
                    "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                    new_callable=AsyncMock,
                ),
            ):
                result = await client.validate_steam_api_key()
        assert result is True

    @pytest.mark.asyncio
    async def test_retryable_http_error_exhausted(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        response = AsyncMock()
        response.status = 500
        response.text = AsyncMock(return_value="server error")
        with patch("aiohttp.ClientSession.get") as mock_get:
            mock_get.return_value.__aenter__.return_value = response
            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch(
                    "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                    new_callable=AsyncMock,
                ),
            ):
                result = await client.validate_steam_api_key()
        assert result is False

    @pytest.mark.asyncio
    async def test_non_retryable_http_error(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        response = AsyncMock()
        response.status = 401
        with patch("aiohttp.ClientSession.get") as mock_get:
            mock_get.return_value.__aenter__.return_value = response
            with patch(
                "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                new_callable=AsyncMock,
            ):
                result = await client.validate_steam_api_key()
        assert result is False

    @pytest.mark.asyncio
    async def test_transient_error_then_success(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        good_response = AsyncMock()
        good_response.status = 200
        good_response.json = AsyncMock(
            return_value={"response": {"players": [{"steamid": "76561197960287930"}]}}
        )
        call_count = [0]

        def side_effect(*args: object, **kwargs: object) -> AsyncMock:
            call_count[0] += 1
            if call_count[0] == 1:
                raise aiohttp.ClientError("connection reset")
            cm = AsyncMock()
            cm.__aenter__.return_value = good_response
            return cm

        with patch("aiohttp.ClientSession.get") as mock_get:
            mock_get.side_effect = side_effect
            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch(
                    "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                    new_callable=AsyncMock,
                ),
            ):
                result = await client.validate_steam_api_key()
        assert result is True

    @pytest.mark.asyncio
    async def test_transient_error_exhausted(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        with patch("aiohttp.ClientSession.get") as mock_get:
            mock_get.side_effect = aiohttp.ClientError("network error")
            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch(
                    "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                    new_callable=AsyncMock,
                ),
            ):
                result = await client.validate_steam_api_key()
        assert result is False

    @pytest.mark.asyncio
    async def test_non_retryable_exception(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        with patch("aiohttp.ClientSession.get") as mock_get:
            mock_get.side_effect = ValueError("unexpected")
            with patch(
                "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                new_callable=AsyncMock,
            ):
                result = await client.validate_steam_api_key()
        assert result is False

    @pytest.mark.asyncio
    async def test_loop_falls_through_returns_false(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        response = AsyncMock()
        response.status = 200
        response.json = AsyncMock(return_value={})
        with patch("aiohttp.ClientSession.get") as mock_get:
            mock_get.return_value.__aenter__.return_value = response
            with patch(
                "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                new_callable=AsyncMock,
            ):
                result = await client.validate_steam_api_key()
        assert result is False


# _make_api_request - error and retry paths


class TestMakeApiRequest:
    @pytest.mark.asyncio
    async def test_no_api_key_sets_empty_key(self) -> None:
        prefs = _mock_prefs(None)
        client = _client(prefs)
        with (
            patch(
                "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                new_callable=AsyncMock,
            ),
            patch("aiohttp.ClientSession.get") as mock_get,
        ):
            mock_response = AsyncMock()
            mock_response.status = 200
            mock_response.json = AsyncMock(return_value={"ok": True})
            mock_get.return_value.__aenter__.return_value = mock_response
            params = {"steamid": "123"}
            result = await client._make_api_request(
                "IPlayerService", "GetOwnedGames", "v0001", params
            )
            assert result == {"ok": True}
            assert params["key"] == ""

    @pytest.mark.asyncio
    async def test_get_retryable_error_then_success(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        bad_response = AsyncMock()
        bad_response.status = 429
        bad_response.text = AsyncMock(return_value="rate limited")
        good_response = AsyncMock()
        good_response.status = 200
        good_response.json = AsyncMock(return_value={"data": "ok"})
        responses = [bad_response, good_response]
        with patch("aiohttp.ClientSession.get") as mock_get:

            def side_effect(*args: object, **kwargs: object) -> AsyncMock:
                resp = responses.pop(0) if responses else good_response
                cm = AsyncMock()
                cm.__aenter__.return_value = resp
                return cm

            mock_get.side_effect = side_effect
            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch(
                    "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                    new_callable=AsyncMock,
                ),
            ):
                result = await client._make_api_request(
                    "IPlayerService",
                    "GetOwnedGames",
                    "v0001",
                    {"steamid": "123"},
                    "GET",
                )
            assert result == {"data": "ok"}

    @pytest.mark.asyncio
    async def test_get_retryable_error_exhausted(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        response = AsyncMock()
        response.status = 500
        response.text = AsyncMock(return_value="error")
        with patch("aiohttp.ClientSession.get") as mock_get:
            mock_get.return_value.__aenter__.return_value = response
            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch(
                    "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                    new_callable=AsyncMock,
                ),
            ):
                result = await client._make_api_request(
                    "IPlayerService",
                    "GetOwnedGames",
                    "v0001",
                    {"steamid": "123"},
                    "GET",
                )
            assert result == {}

    @pytest.mark.asyncio
    async def test_post_success(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        mock_response = AsyncMock()
        mock_response.status = 200
        mock_response.json = AsyncMock(return_value={"post_ok": True})
        with patch("aiohttp.ClientSession.post") as mock_post:
            mock_post.return_value.__aenter__.return_value = mock_response
            with patch(
                "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                new_callable=AsyncMock,
            ):
                result = await client._make_api_request(
                    "IPlayerService",
                    "GetOwnedGames",
                    "v0001",
                    {"steamid": "123"},
                    "POST",
                )
            assert result == {"post_ok": True}

    @pytest.mark.asyncio
    async def test_post_retryable_error_then_success(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        bad_response = AsyncMock()
        bad_response.status = 503
        bad_response.text = AsyncMock(return_value="unavailable")
        good_response = AsyncMock()
        good_response.status = 200
        good_response.json = AsyncMock(return_value={"post_ok": True})
        responses = [bad_response, good_response]
        with patch("aiohttp.ClientSession.post") as mock_post:

            def side_effect(*args: object, **kwargs: object) -> AsyncMock:
                resp = responses.pop(0) if responses else good_response
                cm = AsyncMock()
                cm.__aenter__.return_value = resp
                return cm

            mock_post.side_effect = side_effect
            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch(
                    "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                    new_callable=AsyncMock,
                ),
            ):
                result = await client._make_api_request(
                    "IPlayerService",
                    "GetOwnedGames",
                    "v0001",
                    {"steamid": "123"},
                    "POST",
                )
            assert result == {"post_ok": True}

    @pytest.mark.asyncio
    async def test_post_retryable_error_exhausted(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        response = AsyncMock()
        response.status = 502
        response.text = AsyncMock(return_value="bad gateway")
        with patch("aiohttp.ClientSession.post") as mock_post:
            mock_post.return_value.__aenter__.return_value = response
            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch(
                    "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                    new_callable=AsyncMock,
                ),
            ):
                result = await client._make_api_request(
                    "IPlayerService",
                    "GetOwnedGames",
                    "v0001",
                    {"steamid": "123"},
                    "POST",
                )
            assert result == {}

    @pytest.mark.asyncio
    async def test_post_non_retryable_http_error(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        response = AsyncMock()
        response.status = 403
        with patch("aiohttp.ClientSession.post") as mock_post:
            mock_post.return_value.__aenter__.return_value = response
            with patch(
                "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                new_callable=AsyncMock,
            ):
                result = await client._make_api_request(
                    "IPlayerService",
                    "GetOwnedGames",
                    "v0001",
                    {"steamid": "123"},
                    "POST",
                )
            assert result == {}

    @pytest.mark.asyncio
    async def test_non_retryable_exception(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        with patch("aiohttp.ClientSession.get") as mock_get:
            mock_get.side_effect = ValueError("unexpected json")
            with patch(
                "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                new_callable=AsyncMock,
            ):
                result = await client._make_api_request(
                    "IPlayerService",
                    "GetOwnedGames",
                    "v0001",
                    {"steamid": "123"},
                    "GET",
                )
            assert result == {}

    @pytest.mark.asyncio
    async def test_transient_error_then_success(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        good_response = AsyncMock()
        good_response.status = 200
        good_response.json = AsyncMock(return_value={"data": "ok"})
        call_count = [0]

        def side_effect(*args: object, **kwargs: object) -> AsyncMock:
            call_count[0] += 1
            if call_count[0] == 1:
                raise aiohttp.ClientError("connection reset")
            cm = AsyncMock()
            cm.__aenter__.return_value = good_response
            return cm

        with patch("aiohttp.ClientSession.get") as mock_get:
            mock_get.side_effect = side_effect
            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch(
                    "core.services.steam.steam_rate_limit_service.SteamRateLimitService.acquire",
                    new_callable=AsyncMock,
                ),
            ):
                result = await client._make_api_request(
                    "IPlayerService",
                    "GetOwnedGames",
                    "v0001",
                    {"steamid": "123"},
                    "GET",
                )
            assert result == {"data": "ok"}


# get_owned_games - no games case


class TestGetOwnedGames:
    @pytest.mark.asyncio
    async def test_no_games_in_response(self) -> None:
        prefs = _mock_prefs()
        client = _client(prefs)
        with patch.object(
            client, "_make_api_request", new_callable=AsyncMock
        ) as mock_req:
            mock_req.return_value = {"response": {}}
            result = await client.get_owned_games("76561198000000000")
        assert result == []
