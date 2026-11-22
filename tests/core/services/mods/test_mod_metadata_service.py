"""Tests for ModMetadataService."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.interfaces.mod_interfaces import IModDependencyResolver, IModMetadataProvider
from core.interfaces.steam_interfaces_async import IWorkshopAPIClientAsync
from core.services.mods.mod_metadata_service import ModMetadataService


@pytest.fixture
def mock_workshop_client() -> MagicMock:
    """Provides a mock IWorkshopAPIClientAsync."""
    return MagicMock(spec=IWorkshopAPIClientAsync)


@pytest.fixture
def mock_dependency_resolver() -> MagicMock:
    """Provides a mock IModDependencyResolver."""
    return MagicMock(spec=IModDependencyResolver)


@pytest.fixture
def service(
    mock_workshop_client: MagicMock,
    mock_dependency_resolver: MagicMock,
) -> ModMetadataService:
    """Provides a ModMetadataService with mocked dependencies."""
    return ModMetadataService(
        workshop_api_client=mock_workshop_client,
        mod_dependency_resolver=mock_dependency_resolver,
    )


class TestInit:
    """Tests for ModMetadataService.__init__."""

    def test_init_stores_dependencies(
        self,
        mock_workshop_client: MagicMock,
        mock_dependency_resolver: MagicMock,
    ) -> None:
        """Constructor stores both dependency references."""
        service = ModMetadataService(
            workshop_api_client=mock_workshop_client,
            mod_dependency_resolver=mock_dependency_resolver,
        )
        assert service.workshop_api_client is mock_workshop_client
        assert service.mod_dependency_resolver is mock_dependency_resolver


class TestGetWorkshopModDetails:
    """Tests for ModMetadataService.get_workshop_mod_details."""

    @pytest.mark.asyncio
    async def test_delegates_to_workshop_client(
        self,
        service: ModMetadataService,
        mock_workshop_client: MagicMock,
    ) -> None:
        """Call is forwarded to workshop_api_client with same args."""
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={"mod1": {"name": "Test Mod"}}
        )

        def callback(cur: int, total: int) -> None:
            pass

        result = await service.get_workshop_mod_details(
            ["mod1"], progress_callback=callback, force_refresh=True
        )
        mock_workshop_client.get_mod_details_async.assert_awaited_once_with(
            ["mod1"], callback, True
        )
        assert result == {"mod1": {"name": "Test Mod"}}

    @pytest.mark.asyncio
    async def test_no_callback_defaults_to_none(
        self,
        service: ModMetadataService,
        mock_workshop_client: MagicMock,
    ) -> None:
        """progress_callback defaults to None when omitted."""
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={"mod1": {"name": "Test"}}
        )
        await service.get_workshop_mod_details(["mod1"])
        mock_workshop_client.get_mod_details_async.assert_awaited_once_with(
            ["mod1"], None, False
        )


class TestGetModDependencies:
    """Tests for ModMetadataService.get_mod_dependencies."""

    @pytest.mark.asyncio
    async def test_delegates_to_resolver(
        self,
        service: ModMetadataService,
        mock_dependency_resolver: MagicMock,
    ) -> None:
        """Call is forwarded to dependency resolver."""
        expected: set[str] = {"mod1", "mod2", "mod3"}
        mock_dependency_resolver.get_mod_dependencies_async = AsyncMock(
            return_value=expected
        )
        result = await service.get_mod_dependencies(["mod1"])
        mock_dependency_resolver.get_mod_dependencies_async.assert_awaited_once_with(
            ["mod1"]
        )
        assert result == expected


class TestGetValidModDependencies:
    """Tests for ModMetadataService.get_valid_mod_dependencies (sync)."""

    def test_delegates_to_resolver(
        self,
        service: ModMetadataService,
        mock_dependency_resolver: MagicMock,
    ) -> None:
        """Call is forwarded to dependency resolver."""
        expected: dict[str, Any] = {
            "valid_mods": [],
            "invalid_mods": [],
            "warnings": [],
        }
        mock_dependency_resolver.get_valid_mod_dependencies.return_value = expected
        result = service.get_valid_mod_dependencies(["mod1"])
        mock_dependency_resolver.get_valid_mod_dependencies.assert_called_once_with(
            ["mod1"]
        )
        assert result == expected


class TestGetValidModDependenciesAsync:
    """Tests for ModMetadataService.get_valid_mod_dependencies_async."""

    @pytest.mark.asyncio
    async def test_delegates_to_resolver(
        self,
        service: ModMetadataService,
        mock_dependency_resolver: MagicMock,
    ) -> None:
        """Call is forwarded to dependency resolver."""
        expected: dict[str, Any] = {
            "valid_mods": [],
            "invalid_mods": [],
            "warnings": [],
        }
        mock_dependency_resolver.get_valid_mod_dependencies_async = AsyncMock(
            return_value=expected
        )
        result = await service.get_valid_mod_dependencies_async(["mod1"])
        mock_dependency_resolver.get_valid_mod_dependencies_async.assert_awaited_once_with(
            ["mod1"]
        )
        assert result == expected


class TestClearModCache:
    """Tests for ModMetadataService.clear_mod_cache."""

    def test_delegates_to_workshop_client(
        self,
        service: ModMetadataService,
        mock_workshop_client: MagicMock,
    ) -> None:
        """Call is forwarded to workshop_api_client.clear_cache."""
        service.clear_mod_cache(["mod1", "mod2"])
        mock_workshop_client.clear_cache.assert_called_once_with(["mod1", "mod2"])

    def test_clear_empty_list(
        self,
        service: ModMetadataService,
        mock_workshop_client: MagicMock,
    ) -> None:
        """Clearing an empty list of mod IDs is forwarded."""
        service.clear_mod_cache([])
        mock_workshop_client.clear_cache.assert_called_once_with([])


class TestImplementsInterface:
    """Verify ModMetadataService satisfies its interface contract."""

    def test_is_imod_metadata_provider(
        self,
        service: ModMetadataService,
    ) -> None:
        """ModMetadataService is an instance of IModMetadataProvider."""
        assert isinstance(service, IModMetadataProvider)


class TestGetModName:
    """Cover get_mod_name title lookup."""

    @pytest.mark.asyncio
    async def test_returns_title_when_present(
        self, service: ModMetadataService, mock_workshop_client: MagicMock
    ) -> None:
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={"123": {"title": "My Mod"}}
        )
        assert await service.get_mod_name("123") == "My Mod"

    @pytest.mark.asyncio
    async def test_returns_mod_id_when_missing(
        self, service: ModMetadataService, mock_workshop_client: MagicMock
    ) -> None:
        mock_workshop_client.get_mod_details_async = AsyncMock(return_value={})
        assert await service.get_mod_name("999") == "999"

    @pytest.mark.asyncio
    async def test_returns_mod_id_when_title_not_str(
        self, service: ModMetadataService, mock_workshop_client: MagicMock
    ) -> None:
        mock_workshop_client.get_mod_details_async = AsyncMock(
            return_value={"5": {"title": 123}}
        )
        assert await service.get_mod_name("5") == "5"
