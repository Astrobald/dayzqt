"""Tests for ModRequiredIdsService.

Covers cache hits, server iteration, parallel mod-fetch fallback chain
(ModListApiService -> server_source -> A2S), offline-server caching,
dependency resolution, and error fallback paths.
"""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.interfaces.mod_interfaces import IModMetadataProvider
from core.services.mods.cache_service import ModCacheService
from core.services.mods.required_ids_service import ModRequiredIdsService
from core.types.a2s_data_classes import DayzMod
from tests.mock_factories import make_service_mock


@pytest.fixture
def mock_mod_metadata_provider() -> MagicMock:
    provider = make_service_mock(IModMetadataProvider)
    # Empty details mean "unverifiable" (fail-open): no mod is flagged
    # unresolved unless a test configures specific details.
    provider.get_workshop_mod_details = AsyncMock(return_value={})
    return provider


@pytest.fixture
def mock_steam_integration() -> MagicMock:
    return make_service_mock()


@pytest.fixture
def mock_server_manager() -> MagicMock:
    return make_service_mock(
        get_favorite_servers=[],
        add_favorite_server=True,
        get_favorite_server_by_canonical_id=None,
    )


@pytest.fixture
def mock_preferences() -> MagicMock:
    return make_service_mock(get=True)  # cache enabled


@pytest.fixture
def mock_cache_service() -> MagicMock:
    return make_service_mock(
        ModCacheService,
        get_required_mods_cache=None,
        get_required_mods_cache_age=0.0,
        invalidate_required_mods_cache=None,
        set_required_mods_cache=None,
    )


@pytest.fixture
def mock_ctx() -> MagicMock:
    return MagicMock()


@pytest.fixture
def service(
    mock_mod_metadata_provider: MagicMock,
    mock_steam_integration: MagicMock,
    mock_server_manager: MagicMock,
    mock_preferences: MagicMock,
    mock_cache_service: MagicMock,
    mock_ctx: MagicMock,
) -> ModRequiredIdsService:
    # Resolve services from the mock context
    mod_list_api_service = mock_ctx.get("mod_list_api_service")
    server_source_service = mock_ctx.get("server_source")
    a2s_query_service = mock_ctx.get("a2s_query_service")
    return ModRequiredIdsService(
        mod_metadata_provider=mock_mod_metadata_provider,
        steam_integration=mock_steam_integration,
        server_manager=mock_server_manager,
        preferences_controller=mock_preferences,
        cache_service=mock_cache_service,
        mod_list_api_service=mod_list_api_service,
        server_source_service=server_source_service,
        a2s_query_service=a2s_query_service,
    )


def _patch_validate(service: ModRequiredIdsService, return_value: set[str]) -> Any:
    """Patch _validate_dependency_compatibility to bypass ModValidatorService."""
    return patch.object(
        service,
        "_validate_dependency_compatibility",
        new_callable=AsyncMock,
        return_value=return_value,
    )


class TestCacheHit:
    """Cache hit short-circuits the expensive fetch path."""

    @pytest.mark.asyncio
    async def test_cache_hit_returns_cached_value(
        self,
        service: ModRequiredIdsService,
        mock_cache_service: MagicMock,
    ) -> None:
        cached: set[str] = {"100", "200"}
        mock_cache_service.get_required_mods_cache.return_value = cached

        result = await service.get_required_mod_ids()

        assert result == cached
        mock_cache_service.get_required_mods_cache.assert_called_once()
        mock_cache_service.set_required_mods_cache.assert_not_called()

    @pytest.mark.asyncio
    async def test_expired_cache_is_recomputed(
        self,
        service: ModRequiredIdsService,
        mock_cache_service: MagicMock,
        mock_server_manager: MagicMock,
    ) -> None:
        """A cache entry older than REQUIRED_MODS_CACHE_TTL is ignored."""
        mock_cache_service.get_required_mods_cache.return_value = {"999"}
        mock_cache_service.get_required_mods_cache_age.return_value = (
            ModRequiredIdsService.REQUIRED_MODS_CACHE_TTL + 1
        )
        mock_server_manager.get_favorite_servers.return_value = []

        result = await service.get_required_mod_ids()

        assert result == set()
        mock_cache_service.set_required_mods_cache.assert_called_once_with(set())


class TestNoSavedServers:
    """Empty server list early-returns and caches empty set."""

    @pytest.mark.asyncio
    async def test_no_saved_servers_returns_empty(
        self,
        service: ModRequiredIdsService,
        mock_cache_service: MagicMock,
        mock_server_manager: MagicMock,
    ) -> None:
        mock_server_manager.get_favorite_servers.return_value = []

        result = await service.get_required_mod_ids()

        assert result == set()
        mock_cache_service.set_required_mods_cache.assert_called_once_with(set())


class TestServersWithCachedModData:
    """Servers that already have modIds in details use the cached value."""

    @pytest.mark.asyncio
    async def test_servers_with_cached_mods_use_cached(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        mock_server_manager.get_favorite_servers.return_value = [
            {"id": "1", "name": "srv1", "details": {"modIds": ["100", "200"]}},
            {"id": "2", "name": "srv2", "details": {"modIds": ["300"]}},
        ]
        with _patch_validate(service, {"100", "200", "300"}):
            result = await service.get_required_mod_ids()

        assert result == {"100", "200", "300"}
        mock_cache_service.set_required_mods_cache.assert_called_once_with(
            {"100", "200", "300"}
        )


class TestModdedPlaceholderFiltering:
    """The 'modded' string and non-numeric mod IDs are filtered out."""

    @pytest.mark.asyncio
    async def test_modded_placeholder_and_non_numeric_filtered(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
    ) -> None:
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "details": {"modIds": ["modded", "abc", "100", "", None, "200"]},
            },
        ]
        with _patch_validate(service, {"100", "200"}):
            result = await service.get_required_mod_ids()

        assert result == {"100", "200"}


class TestNoContextSkipsFetch:
    """Without ctx, servers needing update return base mods; cache is not set."""

    @pytest.mark.asyncio
    async def test_no_ctx_returns_base_mods(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        service._mod_list_api_service = None
        service._server_source_service = None
        service._a2s_query_service = None
        mock_server_manager.get_favorite_servers.return_value = [
            {"id": "1", "name": "srv1", "details": {"modIds": ["100"]}},
        ]

        with _patch_validate(service, {"100"}):
            result = await service.get_required_mod_ids()

        assert result == {"100"}


class TestCtxNoneWithCachedMods:
    """If a server has no cached mods and ctx is None, returns empty."""

    @pytest.mark.asyncio
    async def test_empty_mods_no_ctx_returns_empty(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        service._mod_list_api_service = None
        service._server_source_service = None
        service._a2s_query_service = None
        mock_server_manager.get_favorite_servers.return_value = [
            {"id": "1", "name": "srv1", "details": {}},
        ]

        result = await service.get_required_mod_ids()

        assert result == set()


class TestFetchServerModsModListApi:
    """ModListApiService path: found, steam-"modded" fallback, empty, error."""

    @pytest.mark.asyncio
    async def test_mod_list_api_found_mods(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": 27015,
                "details": {},
            },
        ]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.return_value = ["100", "200"]
        ctx = MagicMock()
        ctx.get.side_effect = lambda key: {
            "mod_list_api_service": mod_list_service,
            "a2s_query_service": MagicMock(),
            "server_source": MagicMock(),
        }.get(key)
        service._mod_list_api_service = mod_list_service
        service._server_source_service = MagicMock()
        service._a2s_query_service = MagicMock()
        mock_server_manager.add_favorite_server.return_value = True

        with _patch_validate(service, {"100", "200"}):
            result = await service.get_required_mod_ids()

        assert result == {"100", "200"}

    @pytest.mark.asyncio
    async def test_mod_list_api_empty_mods_with_modded_status(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": 27015,
                "details": {},
                "mod_status": "MODDED",
            },
        ]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.return_value = []
        ctx = MagicMock()
        ctx.get.side_effect = lambda key: {
            "mod_list_api_service": mod_list_service,
            "a2s_query_service": MagicMock(),
            "server_source": MagicMock(),
        }.get(key)
        service._mod_list_api_service = mod_list_service
        service._server_source_service = MagicMock()
        service._a2s_query_service = MagicMock()

        result = await service.get_required_mod_ids()

        assert result == set()

    @pytest.mark.asyncio
    async def test_mod_list_api_with_error(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": 27015,
                "details": {},
            },
        ]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.return_value = None
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = None
        server_source.get_server_by_ip_port.return_value = None
        ctx = MagicMock()
        ctx.get.side_effect = lambda key: {
            "mod_list_api_service": mod_list_service,
            "a2s_query_service": MagicMock(),
            "server_source": server_source,
        }.get(key)
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = MagicMock()

        result = await service.get_required_mod_ids()

        assert result == set()


class TestServerSourceFallback:
    """Fallback to server_source.get_server_by_id / get_server_by_ip_port."""

    @pytest.mark.asyncio
    async def test_fallback_server_source_by_id(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        server = {
            "id": "1",
            "name": "srv1",
            "ip": "1.2.3.4",
            "port": 27015,
            "details": {},
        }
        mock_server_manager.get_favorite_servers.return_value = [server]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.return_value = None
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = {
            "id": "1",
            "mods": [{"workshopId": "100"}, {"workshopId": "200"}],
        }
        ctx = MagicMock()
        ctx.get.side_effect = lambda key: {
            "mod_list_api_service": mod_list_service,
            "a2s_query_service": MagicMock(),
            "server_source": server_source,
        }.get(key)
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = MagicMock()
        mock_server_manager.add_favorite_server.return_value = True

        with _patch_validate(service, {"100", "200"}):
            result = await service.get_required_mod_ids()

        assert result == {"100", "200"}

    @pytest.mark.asyncio
    async def test_fallback_server_source_by_ip_port(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        server = {
            "id": "1",
            "name": "srv1",
            "ip": "1.2.3.4",
            "port": 27015,
            "details": {},
        }
        mock_server_manager.get_favorite_servers.return_value = [server]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.return_value = None
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = None
        server_source.get_server_by_ip_port.return_value = {
            "id": "1",
            "mods": [{"workshopId": "300"}],
        }
        ctx = MagicMock()
        ctx.get.side_effect = lambda key: {
            "mod_list_api_service": mod_list_service,
            "a2s_query_service": MagicMock(),
            "server_source": server_source,
        }.get(key)
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = MagicMock()
        mock_server_manager.add_favorite_server.return_value = True

        with _patch_validate(service, {"300"}):
            result = await service.get_required_mod_ids()

        assert result == {"300"}

    @pytest.mark.asyncio
    async def test_fallback_server_source_no_mods(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": 27015,
                "details": {},
            },
        ]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.return_value = None
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = {"id": "1", "mods": []}
        ctx = MagicMock()
        ctx.get.side_effect = lambda key: {
            "mod_list_api_service": mod_list_service,
            "a2s_query_service": MagicMock(),
            "server_source": server_source,
        }.get(key)
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = MagicMock()

        result = await service.get_required_mod_ids()

        assert result == set()


class TestA2SFallback:
    """A2S fallback when server_source returns no mods."""

    @pytest.mark.asyncio
    async def test_a2s_fallback_finds_mods(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        server = {
            "id": "1",
            "name": "srv1",
            "ip": "1.2.3.4",
            "port": 27015,
            "details": {},
        }
        mock_server_manager.get_favorite_servers.return_value = [server]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.return_value = None
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = None
        server_source.get_server_by_ip_port.return_value = None
        a2s_service = MagicMock()
        a2s_service.is_server_cached_offline.return_value = False
        a2s_service.get_server_mods.return_value = (
            [
                DayzMod(hash=0, workshop_id_len=3, workshop_id=100, name="Mod100"),
                DayzMod(hash=0, workshop_id_len=3, workshop_id=200, name="Mod200"),
            ],
            "A2S",
        )
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = a2s_service
        mock_server_manager.add_favorite_server.return_value = True

        with _patch_validate(service, {"100", "200"}):
            result = await service.get_required_mod_ids()

        assert result == {"100", "200"}

    @pytest.mark.asyncio
    async def test_a2s_fallback_steam_id_prefix(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        server = {
            "id": "steam_1",
            "name": "srv1",
            "ip": "1.2.3.4",
            "port": 27015,
            "details": {},
        }
        mock_server_manager.get_favorite_servers.return_value = [server]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.return_value = None
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = None
        server_source.get_server_by_ip_port.return_value = None
        a2s_service = MagicMock()
        a2s_service.is_server_cached_offline.return_value = False
        a2s_service.get_server_mods.return_value = (
            [DayzMod(hash=0, workshop_id_len=3, workshop_id=100, name="Mod100")],
            "A2S",
        )
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = a2s_service
        mock_server_manager.add_favorite_server.return_value = True

        with _patch_validate(service, {"100"}):
            result = await service.get_required_mod_ids()

        assert result == {"100"}


class TestOfflineServerCaching:
    """Offline servers use cached mod data instead of fetching."""

    @pytest.mark.asyncio
    async def test_offline_cached_mods_used(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        server = {
            "id": "1",
            "name": "srv1",
            "ip": "1.2.3.4",
            "port": 27015,
            "details": {"modIds": ["100"]},
        }
        mock_server_manager.get_favorite_servers.return_value = [server]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.return_value = None
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = None
        server_source.get_server_by_ip_port.return_value = None
        a2s_service = MagicMock()
        a2s_service.is_server_cached_offline.return_value = True
        a2s_service.get_server_mods.return_value = None
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = a2s_service

        with _patch_validate(service, {"100"}):
            result = await service.get_required_mod_ids()

        assert result == {"100"}

    @pytest.mark.asyncio
    async def test_offline_no_cached_mods_skips_server(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        server = {
            "id": "1",
            "name": "srv1",
            "ip": "1.2.3.4",
            "port": 27015,
            "details": {},
        }
        mock_server_manager.get_favorite_servers.return_value = [server]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.return_value = None
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = None
        server_source.get_server_by_ip_port.return_value = None
        a2s_service = MagicMock()
        a2s_service.is_server_cached_offline.return_value = True
        a2s_service.get_server_mods.return_value = None
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = a2s_service

        result = await service.get_required_mod_ids()

        assert result == set()


class TestFallbackErrors:
    """Error handling for fetch and dependency resolution."""

    @pytest.mark.asyncio
    async def test_fetch_server_error_continues(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": 27015,
                "details": {},
            },
        ]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.side_effect = RuntimeError("API crash")
        ctx = MagicMock()
        ctx.get.side_effect = lambda key: {
            "mod_list_api_service": mod_list_service,
            "a2s_query_service": MagicMock(),
            "server_source": MagicMock(),
        }.get(key)
        service._mod_list_api_service = mod_list_service
        service._server_source_service = MagicMock()
        service._a2s_query_service = MagicMock()

        result = await service.get_required_mod_ids()

        assert result == set()

    @pytest.mark.asyncio
    async def test_dependency_resolution_failure_falls_back(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        mock_server_manager.get_favorite_servers.return_value = [
            {"id": "1", "name": "srv1", "details": {"modIds": ["100"]}},
        ]

        with patch.object(
            service,
            "_validate_dependency_compatibility",
            new_callable=AsyncMock,
        ) as validate_mock:
            validate_mock.side_effect = RuntimeError("dep resolution failed")

            result = await service.get_required_mod_ids()

        assert result == {"100"}
        validate_mock.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_validation_removes_incompatible(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
    ) -> None:
        mock_server_manager.get_favorite_servers.return_value = [
            {"id": "1", "name": "srv1", "details": {"modIds": ["100", "200"]}},
        ]
        all_deps = {"100", "200", "300", "400"}
        cast(Any, service.mod_metadata_provider).get_mod_dependencies.return_value = (
            all_deps
        )

        with patch.object(
            service,
            "_validate_dependency_compatibility",
            new_callable=AsyncMock,
        ) as validate_mock:
            validate_mock.return_value = {"100", "200"}  # 300, 400 removed

            result = await service.get_required_mod_ids()

        assert result == {"100", "200"}
        validate_mock.assert_awaited_once_with({"100", "200"}, all_deps)


class TestCacheInvalidation:
    """Cache is invalidated after successful mod data updates."""

    @pytest.mark.asyncio
    async def test_cache_invalidated_after_update(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        server = {
            "id": "1",
            "name": "srv1",
            "ip": "1.2.3.4",
            "port": 27015,
            "details": {},
        }
        mock_server_manager.get_favorite_servers.return_value = [server]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.return_value = None
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = {
            "id": "1",
            "mods": [{"workshopId": "100"}],
        }
        ctx = MagicMock()
        ctx.get.side_effect = lambda key: {
            "mod_list_api_service": mod_list_service,
            "a2s_query_service": MagicMock(),
            "server_source": server_source,
        }.get(key)
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = MagicMock()
        mock_server_manager.add_favorite_server.return_value = True
        mock_server_manager.get_favorite_server_by_canonical_id.return_value = {
            "details": {"modIds": ["999"]}
        }

        with _patch_validate(service, {"100"}):
            result = await service.get_required_mod_ids()

        assert result == {"100"}
        mock_cache_service.invalidate_required_mods_cache.assert_called_once()


class TestValidateDependencyCompatibility:
    """_validate_dependency_compatibility delegates to ModValidatorService."""

    @pytest.mark.asyncio
    async def test_validate_delegates_to_validator(
        self,
        service: ModRequiredIdsService,
        mock_mod_metadata_provider: MagicMock,
    ) -> None:
        with patch(
            "core.services.mods.validator_service.ModValidatorService"
        ) as validator_cls:
            mock_validator = MagicMock()
            mock_validator.validate_dependency_compatibility = AsyncMock(
                return_value={"100"}
            )
            validator_cls.return_value = mock_validator

            result = await service._validate_dependency_compatibility(
                {"100"}, {"100", "200"}
            )

        assert result == {"100"}
        validator_cls.assert_called_once_with(mock_mod_metadata_provider)
        mock_validator.validate_dependency_compatibility.assert_awaited_once_with(
            {"100"}, {"100", "200"}
        )


class TestGetFavoriteServers:
    """_get_all_favorite_servers_with_details delegates to server_manager."""

    @pytest.mark.asyncio
    async def test_delegates_to_server_manager(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
    ) -> None:
        servers = [{"id": "1", "name": "srv1"}]
        mock_server_manager.get_favorite_servers.return_value = servers

        result = await service._get_all_favorite_servers_with_details()

        assert result == servers


class TestA2SQueryPortResolution:
    """Regression tests for D1/D7: A2S must query the real query port.

    DayZ servers frequently expose a query port different from the game port
    (e.g. game 2302 -> query 27016). Passing the game port as query port makes
    every A2S mod query time out and wipes the stored mod list.
    """

    @pytest.mark.asyncio
    async def test_a2s_fallback_uses_port_query_when_present(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        server = {
            "id": "steam_1",
            "name": "srv1",
            "ip": "1.2.3.4",
            "port": 2302,
            "portQuery": 27016,
            "details": {},
            "mod_status": "MODDED",
        }
        mock_server_manager.get_favorite_servers.return_value = [server]
        mock_preferences.get.return_value = "steam"

        mod_list_service = MagicMock()
        mod_list_service.query_steam.return_value = ["modded"]
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = None
        server_source.get_server_by_ip_port.return_value = None
        a2s_service = MagicMock()
        a2s_service.is_server_cached_offline.return_value = False
        a2s_service.get_server_mods.return_value = (
            [
                DayzMod(hash=0, workshop_id_len=3, workshop_id=100, name="Mod100"),
                DayzMod(hash=0, workshop_id_len=3, workshop_id=200, name="Mod200"),
            ],
            "A2S",
        )
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = a2s_service

        with _patch_validate(service, {"100", "200"}):
            result = await service.get_required_mod_ids()

        assert result == {"100", "200"}
        # D2: the "modded" placeholder triggers the A2S fallback,
        # D1: and that fallback uses portQuery (27016), not the game port.
        a2s_service.get_server_mods.assert_called_once_with(
            "1.2.3.4", 2302, 27016, timeout=8.0
        )

    @pytest.mark.asyncio
    async def test_a2s_fallback_uses_game_port_when_port_query_is_zero(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        server = {
            "id": "1",
            "name": "srv1",
            "ip": "1.2.3.4",
            "port": 2302,
            "portQuery": 0,
            "details": {},
            "mod_status": "MODDED",
        }
        mock_server_manager.get_favorite_servers.return_value = [server]
        mock_preferences.get.return_value = "steam"

        mod_list_service = MagicMock()
        mod_list_service.query_steam.return_value = ["modded"]
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = None
        server_source.get_server_by_ip_port.return_value = None
        a2s_service = MagicMock()
        a2s_service.is_server_cached_offline.return_value = False
        a2s_service.get_server_mods.return_value = (None, "A2S")
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = a2s_service

        with _patch_validate(service, {"100"}):
            await service.get_required_mod_ids()

        # D7: an invalid portQuery (0) must fall back to the game port.
        a2s_service.get_server_mods.assert_called_once_with(
            "1.2.3.4", 2302, 2302, timeout=5.0
        )

    @pytest.mark.asyncio
    async def test_failed_fetch_never_overwrites_known_mod_ids(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        server = {
            "id": "1",
            "name": "srv1",
            "ip": "1.2.3.4",
            "port": 2302,
            "portQuery": 27016,
            "details": {},
            "mod_status": "MODDED",
        }
        mock_server_manager.get_favorite_servers.return_value = [server]
        mock_preferences.get.return_value = "steam"
        # The store already holds valid mod IDs (written by another component)
        mock_server_manager.get_favorite_server_by_canonical_id.return_value = {
            "id": "1",
            "details": {"modIds": ["999"]},
        }

        mod_list_service = MagicMock()
        mod_list_service.query_steam.return_value = []
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = None
        server_source.get_server_by_ip_port.return_value = None
        a2s_service = MagicMock()
        a2s_service.is_server_cached_offline.return_value = False
        a2s_service.get_server_mods.return_value = (None, "A2S")
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = a2s_service

        await service.get_required_mod_ids()

        # D3: an empty (failed/unknown) result must not be persisted.
        mock_server_manager.add_favorite_server.assert_not_called()


class TestRequiredModsReport:
    """L1: tri-state aggregation (P2/D6).

    A favorite whose mod list cannot be determined must be reported as
    unresolved instead of being silently counted as vanilla.
    """

    @pytest.mark.asyncio
    async def test_report_is_complete_when_all_servers_resolved(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
    ) -> None:
        mock_server_manager.get_favorite_servers.return_value = [
            {"id": "1", "name": "srv1", "details": {"modIds": ["100", "200"]}},
        ]
        with _patch_validate(service, {"100", "200"}):
            report = await service.get_required_mods_report()

        assert report.mod_ids == {"100", "200"}
        assert report.unresolved_servers == []
        assert report.total_servers == 1
        assert report.is_complete is True

    @pytest.mark.asyncio
    async def test_modded_server_with_failed_a2s_is_unresolved(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """A2S timeout on a known-modded server: unknown, never vanilla."""
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": 2302,
                "portQuery": 27016,
                "details": {},
                "mod_status": "MODDED",
                "is_modded": True,
            },
        ]
        mock_preferences.get.return_value = "steam"

        mod_list_service = MagicMock()
        mod_list_service.query_steam.return_value = ["modded"]
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = None
        server_source.get_server_by_ip_port.return_value = None
        a2s_service = MagicMock()
        a2s_service.is_server_cached_offline.return_value = False
        a2s_service.get_server_mods.return_value = (None, "A2S")
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = a2s_service

        report = await service.get_required_mods_report()

        assert report.mod_ids == set()
        assert report.unresolved_servers == ["srv1"]
        assert report.is_complete is False

    @pytest.mark.asyncio
    async def test_a2s_empty_list_confirms_vanilla(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """A2S answering with an empty list is a confirmed vanilla state."""
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": 2302,
                "portQuery": 27016,
                "details": {},
                "mod_status": "MODDED",
                "is_modded": True,
            },
        ]
        mock_preferences.get.return_value = "steam"

        mod_list_service = MagicMock()
        mod_list_service.query_steam.return_value = ["modded"]
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = None
        server_source.get_server_by_ip_port.return_value = None
        a2s_service = MagicMock()
        a2s_service.is_server_cached_offline.return_value = False
        a2s_service.get_server_mods.return_value = ([], "A2S")
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = a2s_service

        report = await service.get_required_mods_report()

        assert report.unresolved_servers == []
        assert report.is_complete is True

    @pytest.mark.asyncio
    async def test_modded_server_with_empty_api_result_is_unresolved(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """MODDED + empty API result must not be flattened into vanilla (L1)."""
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": 2302,
                "portQuery": 27016,
                "details": {},
                "mod_status": "MODDED",
                "is_modded": True,
            },
        ]
        mock_preferences.get.return_value = "steam"

        mod_list_service = MagicMock()
        mod_list_service.query_steam.return_value = []
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = None
        server_source.get_server_by_ip_port.return_value = None
        a2s_service = MagicMock()
        a2s_service.is_server_cached_offline.return_value = False
        a2s_service.get_server_mods.return_value = (None, "A2S")
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = a2s_service

        report = await service.get_required_mods_report()

        assert report.unresolved_servers == ["srv1"]
        assert report.is_complete is False

    @pytest.mark.asyncio
    async def test_offline_placeholder_only_cache_is_unresolved(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """An offline cache holding only ["modded"] is unknown, not vanilla."""
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": 27015,
                "details": {"modIds": ["modded"]},
            },
        ]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.return_value = None
        server_source = MagicMock()
        server_source.get_server_by_id.return_value = None
        server_source.get_server_by_ip_port.return_value = None
        a2s_service = MagicMock()
        a2s_service.is_server_cached_offline.return_value = True
        a2s_service.get_server_mods.return_value = None
        service._mod_list_api_service = mod_list_service
        service._server_source_service = server_source
        service._a2s_query_service = a2s_service

        report = await service.get_required_mods_report()

        assert report.unresolved_servers == ["srv1"]
        assert report.is_complete is False

    @pytest.mark.asyncio
    async def test_get_required_mod_ids_delegates_to_report(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
    ) -> None:
        """Backward-compatible wrapper returns the same ID set (no API break)."""
        mock_server_manager.get_favorite_servers.return_value = [
            {"id": "1", "name": "srv1", "details": {"modIds": ["100"]}},
        ]
        with _patch_validate(service, {"100"}):
            legacy = await service.get_required_mod_ids()
            report = await service.get_required_mods_report()

        assert legacy == report.mod_ids


class TestMissingBranches:
    """Cover remaining uncovered branches in get_required_mods_report."""

    @pytest.mark.asyncio
    async def test_slow_cache_hit_warns(
        self,
        service: ModRequiredIdsService,
        mock_cache_service: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Cache hit slower than 1s logs the slow-cache warning (line 138)."""
        mock_cache_service.get_required_mods_cache.return_value = {"1"}
        ticks = iter([0.0, 5.0])
        monkeypatch.setattr("time.time", lambda: next(ticks, 5.0))
        result = await service.get_required_mod_ids()
        assert result == {"1"}

    @pytest.mark.asyncio
    async def test_mod_list_api_empty_mods_vanilla(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Empty mod_ids + no error + not-known-modded => vanilla (294-295)."""
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": 27015,
                "details": {},
            },
        ]
        mock_preferences.get.return_value = "steam_api"

        mod_list_service = MagicMock()
        mod_list_service.query_steam.return_value = []
        service._mod_list_api_service = mod_list_service
        service._server_source_service = None
        service._a2s_query_service = None

        result = await service.get_required_mod_ids()
        assert result == set()

    @pytest.mark.asyncio
    async def test_fetch_connection_error_returns_none(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """ConnectionError inside fetch is caught -> unresolved (462-463)."""
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": 27015,
                "details": {},
            },
        ]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.side_effect = ConnectionError("net")
        service._mod_list_api_service = mod_list_service
        service._server_source_service = None
        service._a2s_query_service = None

        result = await service.get_required_mod_ids()
        assert result == set()

    @pytest.mark.asyncio
    async def test_gather_base_exception_logged(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """ValueError inside fetch_server_mods -> BaseException result (489-492)."""
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": "not-a-port",
                "details": {},
            },
        ]
        mock_preferences.get.return_value = "unknown_source"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.side_effect = RuntimeError("x")
        service._mod_list_api_service = mod_list_service
        service._server_source_service = None
        service._a2s_query_service = MagicMock()

        result = await service.get_required_mod_ids()
        assert result == set()

    @pytest.mark.asyncio
    async def test_server_without_details_key_gets_updated(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Server lacking 'details' key gets it created on update (499)."""
        server = {
            "id": "1",
            "name": "srv1",
            "ip": "1.2.3.4",
            "port": 27015,
        }
        mock_server_manager.get_favorite_servers.return_value = [server]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.return_value = ["100"]
        service._mod_list_api_service = mod_list_service
        service._server_source_service = None
        service._a2s_query_service = None
        mock_server_manager.add_favorite_server.return_value = True

        cast(Any, service.mod_metadata_provider).get_mod_dependencies = AsyncMock(
            return_value={"100"}
        )
        with _patch_validate(service, {"100"}):
            result = await service.get_required_mod_ids()

        assert result == {"100"}
        assert "details" in server

    @pytest.mark.asyncio
    async def test_empty_fetch_preserves_existing_modids(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Empty fetch result does not overwrite existing modIds (549-556)."""
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": 27015,
                "details": {},
            },
        ]
        mock_preferences.get.return_value = "steam_api"

        mod_list_service = MagicMock()
        mod_list_service.query_steam.return_value = []
        service._mod_list_api_service = mod_list_service
        service._server_source_service = None
        service._a2s_query_service = None
        mock_server_manager.add_favorite_server.return_value = True
        mock_server_manager.get_favorite_server_by_canonical_id.return_value = {
            "details": {"modIds": ["100"]}
        }

        result = await service.get_required_mod_ids()
        assert result == set()
        # Existing modIds preserved -> no overwrite with empty list.
        saved = mock_server_manager.add_favorite_server.call_args_list
        for call in saved:
            assert call.args[0].get("details", {}).get("modIds") != []

    @pytest.mark.asyncio
    async def test_update_loop_outer_exception(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """RuntimeError in fallback_ids lookup is caught (574-575)."""
        mock_server_manager.get_favorite_servers.side_effect = [
            [
                {
                    "id": "1",
                    "name": "srv1",
                    "ip": "1.2.3.4",
                    "port": 27015,
                    "details": {},
                }
            ],
            RuntimeError("manager down"),
        ]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.return_value = ["100"]
        service._mod_list_api_service = mod_list_service
        service._server_source_service = None
        service._a2s_query_service = None

        cast(Any, service.mod_metadata_provider).get_mod_dependencies = AsyncMock(
            return_value={"100"}
        )
        with _patch_validate(service, {"100"}):
            result = await service.get_required_mod_ids()
        assert result == {"100"}

    @pytest.mark.asyncio
    async def test_unresolved_servers_warning_logged(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Unresolved servers are reported on the final report (629)."""
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv-ok",
                "ip": "1.2.3.4",
                "port": 27015,
                "details": {"modIds": ["100"]},
            },
            {
                "id": "2",
                "name": "srv-bad",
                "ip": "5.6.7.8",
                "port": 27016,
                "details": {},
            },
        ]
        mock_preferences.get.return_value = "dayz_sa_launcher"

        mod_list_service = MagicMock()
        mod_list_service.query_dzsa.side_effect = ConnectionError("x")
        service._mod_list_api_service = mod_list_service
        service._server_source_service = None
        service._a2s_query_service = None

        cast(Any, service.mod_metadata_provider).get_mod_dependencies = AsyncMock(
            return_value={"100"}
        )
        with _patch_validate(service, {"100"}):
            report = await service.get_required_mods_report()

        assert report.mod_ids == {"100"}
        assert "srv-bad" in report.unresolved_servers
        assert report.is_complete is False


class TestSelectedSourceIsolation:
    """The selected server source is queried alone; API sources are never
    combined during required-mod resolution (A2S stays the fallback)."""

    @staticmethod
    def _setup_single_server(
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
        source: str,
    ) -> MagicMock:
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": 27015,
                "details": {},
            },
        ]
        mock_preferences.get.return_value = source
        mod_list_service = MagicMock()
        service._mod_list_api_service = mod_list_service
        service._server_source_service = None
        service._a2s_query_service = None
        return mod_list_service

    @pytest.mark.asyncio
    async def test_steam_api_source_queries_steam_only(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        mod_list_service = self._setup_single_server(
            service, mock_server_manager, mock_preferences, "steam_api"
        )
        mod_list_service.query_steam.return_value = ["modded"]

        await service.get_required_mod_ids()

        mod_list_service.query_steam.assert_called_once()
        mod_list_service.query_dzsa.assert_not_called()
        mod_list_service.query_battlemetrics.assert_not_called()
        mod_list_service.query_all_sources.assert_not_called()

    @pytest.mark.asyncio
    async def test_dzsa_source_queries_dzsa_only(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        mod_list_service = self._setup_single_server(
            service, mock_server_manager, mock_preferences, "dayz_sa_launcher"
        )
        mod_list_service.query_dzsa.return_value = ["100", "200"]

        with _patch_validate(service, {"100", "200"}):
            result = await service.get_required_mod_ids()

        assert result == {"100", "200"}
        mod_list_service.query_dzsa.assert_called_once()
        mod_list_service.query_steam.assert_not_called()
        mod_list_service.query_battlemetrics.assert_not_called()
        mod_list_service.query_all_sources.assert_not_called()

    @pytest.mark.asyncio
    async def test_battlemetrics_source_queries_battlemetrics_only(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        mod_list_service = self._setup_single_server(
            service, mock_server_manager, mock_preferences, "battlemetrics"
        )
        mod_list_service.query_battlemetrics.return_value = ["300"]

        with _patch_validate(service, {"300"}):
            result = await service.get_required_mod_ids()

        assert result == {"300"}
        mod_list_service.query_battlemetrics.assert_called_once()
        mod_list_service.query_dzsa.assert_not_called()
        mod_list_service.query_steam.assert_not_called()
        mod_list_service.query_all_sources.assert_not_called()

    @pytest.mark.asyncio
    async def test_unknown_source_queries_no_api(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        mod_list_service = self._setup_single_server(
            service, mock_server_manager, mock_preferences, "unknown_source"
        )

        await service.get_required_mod_ids()

        mod_list_service.query_dzsa.assert_not_called()
        mod_list_service.query_steam.assert_not_called()
        mod_list_service.query_battlemetrics.assert_not_called()
        mod_list_service.query_all_sources.assert_not_called()

    @pytest.mark.asyncio
    async def test_selected_source_unusable_falls_back_to_a2s(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Steam's ["modded"] placeholder is not usable: A2S must answer."""
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "steam_1",
                "name": "srv1",
                "ip": "1.2.3.4",
                "port": 2302,
                "portQuery": 27016,
                "details": {},
                "mod_status": "MODDED",
            },
        ]
        mock_preferences.get.return_value = "steam_api"
        mod_list_service = MagicMock()
        mod_list_service.query_steam.return_value = ["modded"]
        a2s_service = MagicMock()
        a2s_service.is_server_cached_offline.return_value = False
        a2s_service.get_server_mods.return_value = (
            [
                DayzMod(hash=0, workshop_id_len=3, workshop_id=100, name="Mod100"),
            ],
            "A2S",
        )
        service._mod_list_api_service = mod_list_service
        service._server_source_service = None
        service._a2s_query_service = a2s_service

        with _patch_validate(service, {"100"}):
            result = await service.get_required_mod_ids()

        assert result == {"100"}
        mod_list_service.query_dzsa.assert_not_called()
        mod_list_service.query_battlemetrics.assert_not_called()
        a2s_service.get_server_mods.assert_called_once()


class TestReportClassification:
    """Non-Workshop mod IDs are named; unresolvable IDs are excluded."""

    @pytest.mark.asyncio
    async def test_non_numeric_mod_ids_are_reported_non_installable(
        self,
        service: ModRequiredIdsService,
        mock_server_manager: MagicMock,
    ) -> None:
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "details": {"modIds": ["abc", "\u0661\u0662\u0663", "100", "200"]},
            },
        ]
        with _patch_validate(service, {"100", "200"}):
            report = await service.get_required_mods_report()

        # "abc" and the Arabic-Indic digits are not Workshop IDs.
        assert report.non_installable_mods == ["abc", "\u0661\u0662\u0663"]
        assert report.mod_ids == {"100", "200"}
        assert report.unresolved_mods == []

    @pytest.mark.asyncio
    async def test_unresolvable_mod_ids_are_reported(
        self,
        service: ModRequiredIdsService,
        mock_mod_metadata_provider: MagicMock,
        mock_server_manager: MagicMock,
    ) -> None:
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "details": {"modIds": ["100", "999"]},
            },
        ]
        mock_mod_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={"100": {"title": "Mod100"}}
        )
        with _patch_validate(service, {"100", "999"}):
            report = await service.get_required_mods_report()

        assert report.unresolved_mods == ["999"]
        # mod_ids stays complete: unresolved mods are still required,
        # they are only flagged via unresolved_mods / installable_mod_ids.
        assert report.mod_ids == {"100", "999"}
        assert report.installable_mod_ids == {"100"}
        assert report.non_installable_mods == []

    @pytest.mark.asyncio
    async def test_empty_mod_details_fails_open(
        self,
        service: ModRequiredIdsService,
        mock_mod_metadata_provider: MagicMock,
        mock_server_manager: MagicMock,
    ) -> None:
        """An empty metadata response is unverifiable, not proof of absence."""
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "details": {"modIds": ["100", "999"]},
            },
        ]
        mock_mod_metadata_provider.get_workshop_mod_details = AsyncMock(return_value={})
        with _patch_validate(service, {"100", "999"}):
            report = await service.get_required_mods_report()

        assert report.unresolved_mods == []
        assert report.mod_ids == {"100", "999"}

    @pytest.mark.asyncio
    async def test_cache_hit_preserves_classification_fields(
        self,
        service: ModRequiredIdsService,
        mock_mod_metadata_provider: MagicMock,
        mock_server_manager: MagicMock,
    ) -> None:
        """A cache hit must replay non_installable/unresolved mods."""
        mock_server_manager.get_favorite_servers.return_value = [
            {
                "id": "1",
                "name": "srv1",
                "details": {"modIds": ["abc", "100", "999"]},
            },
        ]
        mock_mod_metadata_provider.get_workshop_mod_details = AsyncMock(
            return_value={"100": {"title": "Mod100"}}
        )
        with _patch_validate(service, {"100", "999"}):
            first = await service.get_required_mods_report()
            second = await service.get_required_mods_report()

        assert first.unresolved_mods == ["999"]
        assert second.non_installable_mods == ["abc"]
        assert second.unresolved_mods == ["999"]
        assert second.mod_ids == {"100", "999"}
