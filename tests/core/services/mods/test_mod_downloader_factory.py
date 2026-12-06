"""Tests for ModDownloaderFactory."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from core.interfaces.infrastructure_interfaces import IExternalLinkService
from core.interfaces.mod_interfaces import (
    IACFManager,
    IModDownloader,
    IModMetadataProvider,
)
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.mods.mod_downloader_factory import ModDownloaderFactory
from tests.mock_factories import make_service_mock


@pytest.fixture
def mock_external_links() -> MagicMock:
    return make_service_mock(IExternalLinkService)


@pytest.fixture
def mock_steam_integration() -> MagicMock:
    mock = make_service_mock(ISteamIntegrationService)
    mock.app_id = "221100"
    return mock


@pytest.fixture
def mock_acf_manager() -> MagicMock:
    return make_service_mock(IACFManager)


@pytest.fixture
def mock_metadata_provider() -> MagicMock:
    return make_service_mock(IModMetadataProvider)


@pytest.fixture
def factory(
    mock_external_links: MagicMock,
    mock_steam_integration: MagicMock,
    mock_acf_manager: MagicMock,
    mock_metadata_provider: MagicMock,
) -> ModDownloaderFactory:
    return ModDownloaderFactory(
        external_link_service=mock_external_links,
        steam_integration_service=mock_steam_integration,
        acf_manager=mock_acf_manager,
        mod_metadata_provider=mock_metadata_provider,
    )


class TestInit:
    """Tests for ModDownloaderFactory.__init__."""

    def test_init_stores_all_dependencies(
        self,
        mock_external_links: MagicMock,
        mock_steam_integration: MagicMock,
        mock_acf_manager: MagicMock,
        mock_metadata_provider: MagicMock,
    ) -> None:
        """Constructor stores all four service references."""
        factory = ModDownloaderFactory(
            external_link_service=mock_external_links,
            steam_integration_service=mock_steam_integration,
            acf_manager=mock_acf_manager,
            mod_metadata_provider=mock_metadata_provider,
        )
        assert factory.external_link_service is mock_external_links
        assert factory.steam_integration_service is mock_steam_integration
        assert factory.acf_manager is mock_acf_manager
        assert factory.mod_metadata_provider is mock_metadata_provider

    def test_init_sets_override_to_none(self, factory: ModDownloaderFactory) -> None:
        """_override_downloader defaults to None."""
        assert factory._override_downloader is None


class TestCreateDownloader:
    """Tests for ModDownloaderFactory.create_downloader."""

    @patch("core.services.mods.mod_downloader_factory.WorkshopModDownloader")
    def test_create_downloader_delegates_to_legacy_constructor(
        self,
        mock_downloader_cls: MagicMock,
        factory: ModDownloaderFactory,
        mock_external_links: MagicMock,
        mock_steam_integration: MagicMock,
        mock_acf_manager: MagicMock,
        mock_metadata_provider: MagicMock,
    ) -> None:
        """create_downloader calls WorkshopModDownloader.legacy_constructor."""
        mock_instance: MagicMock = MagicMock()
        mock_downloader_cls.legacy_constructor.return_value = mock_instance

        result = factory.create_downloader()

        mock_downloader_cls.legacy_constructor.assert_called_once_with(
            mock_external_links,
            mock_steam_integration,
            mock_acf_manager,
            mock_metadata_provider,
            221100,
            workshop_api_client=None,
        )
        assert result is mock_instance

    @patch("core.services.mods.mod_downloader_factory.WorkshopModDownloader")
    def test_create_downloader_forwards_workshop_api_client(
        self,
        mock_downloader_cls: MagicMock,
        mock_external_links: MagicMock,
        mock_steam_integration: MagicMock,
        mock_acf_manager: MagicMock,
        mock_metadata_provider: MagicMock,
    ) -> None:
        """create_downloader forwards the Workshop API client when set."""
        api_client: MagicMock = MagicMock()
        factory = ModDownloaderFactory(
            external_link_service=mock_external_links,
            steam_integration_service=mock_steam_integration,
            acf_manager=mock_acf_manager,
            mod_metadata_provider=mock_metadata_provider,
            workshop_api_client=api_client,
        )
        mock_downloader_cls.legacy_constructor.return_value = MagicMock()

        factory.create_downloader()

        assert (
            mock_downloader_cls.legacy_constructor.call_args.kwargs[
                "workshop_api_client"
            ]
            is api_client
        )


class TestOverrideDownloader:
    """Tests for ModDownloaderFactory.override_downloader."""

    def test_override_sets_internal_reference(
        self, factory: ModDownloaderFactory
    ) -> None:
        """override_downloader stores the provided downloader."""
        mock_downloader: MagicMock = MagicMock(spec=IModDownloader)
        factory.override_downloader(mock_downloader)
        assert factory._override_downloader is mock_downloader

    def test_override_logs_info(
        self,
        factory: ModDownloaderFactory,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """override_downloader logs an info message."""
        mock_downloader: MagicMock = MagicMock(spec=IModDownloader)
        with caplog.at_level(
            "INFO", logger="core.services.mods.mod_downloader_factory"
        ):
            factory.override_downloader(mock_downloader)
        assert "overridden" in caplog.text.lower()


class TestGetModDownloader:
    """Tests for ModDownloaderFactory.get_mod_downloader."""

    @patch("core.services.mods.mod_downloader_factory.WorkshopModDownloader")
    def test_returns_override_when_set(
        self,
        mock_downloader_cls: MagicMock,
        factory: ModDownloaderFactory,
    ) -> None:
        """get_mod_downloader returns the override when one is set."""
        override: MagicMock = MagicMock(spec=IModDownloader)
        factory.override_downloader(override)

        result = factory.get_mod_downloader()

        assert result is override
        mock_downloader_cls.legacy_constructor.assert_not_called()

    @patch("core.services.mods.mod_downloader_factory.WorkshopModDownloader")
    def test_creates_new_when_no_override(
        self,
        mock_downloader_cls: MagicMock,
        factory: ModDownloaderFactory,
    ) -> None:
        """get_mod_downloader calls create_downloader when no override."""
        mock_instance: MagicMock = MagicMock(spec=IModDownloader)
        mock_downloader_cls.legacy_constructor.return_value = mock_instance

        result = factory.get_mod_downloader()

        assert result is mock_instance
        mock_downloader_cls.legacy_constructor.assert_called_once()
