"""Tests for ModInfoManager.create_server_mods_data dedup behavior.

Regression: ``create_server_mods_data`` previously called
``get_workshop_mod_details`` twice in a row (once via
``create_mod_list_info`` and once for file_size / time_updated).
Both calls used the same ``force_refresh=True`` argument, doubling
the API traffic and invalidating the metadata cache twice per install.
"""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from gui.common.mod_info_manager import ModInfoManager


def _details_for(mod_ids: list[str]) -> dict[str, dict[str, Any]]:
    return {
        mod_id: {
            "name": f"Mod {mod_id}",
            "file_size": 1024,
            "time_updated": 1700000000,
        }
        for mod_id in mod_ids
    }


def _stub_mod_info_return() -> MagicMock:
    return MagicMock(
        id="x",
        name="x",
        status_text="",
        status_color="",
        status_tooltip="",
        status=MagicMock(value="ok"),
        is_installed=True,
        needs_update=False,
        description="",
        preview_url="",
    )


def _build_manager() -> ModInfoManager:
    """Build a real ``ModInfoManager`` with a mocked provider.

    We only call the production methods that don't depend on
    ``__init__`` having run end-to-end (steam path resolution etc.).
    """
    manager = ModInfoManager.__new__(ModInfoManager)
    manager.mod_metadata_provider = MagicMock()
    manager.workshop_display_service = MagicMock()
    return manager


def _stub_status_and_info(manager: ModInfoManager, mod_ids: list[str]) -> None:
    manager.get_mod_status_info = AsyncMock(  # type: ignore[method-assign]
        return_value={mod_id: MagicMock() for mod_id in mod_ids}
    )
    manager.create_mod_info = AsyncMock(  # type: ignore[method-assign]
        return_value=_stub_mod_info_return()
    )


class TestCreateServerModsDataDedup:
    """``create_server_mods_data`` must call ``get_workshop_mod_details`` only
    once per invocation, even though it needs the data for two purposes."""

    @pytest.mark.asyncio
    async def test_get_workshop_mod_details_called_once(self) -> None:
        mod_ids = ["1", "2", "3"]
        details = _details_for(mod_ids)

        manager = _build_manager()
        provider_mock = AsyncMock(return_value=details)
        with patch.object(
            manager.mod_metadata_provider,
            "get_workshop_mod_details",
            new=provider_mock,
        ):
            _stub_status_and_info(manager, mod_ids)
            await manager.create_server_mods_data(mod_ids, force_refresh=True)

        provider_mock.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_force_refresh_only_propagates_to_first_call(self) -> None:
        """Only the first call should pass force_refresh=True. The second
        (now removed) used to do so too and would re-invalidate the cache."""
        mod_ids = ["1"]
        details = _details_for(mod_ids)

        manager = _build_manager()
        provider_mock = AsyncMock(return_value=details)
        with patch.object(
            manager.mod_metadata_provider,
            "get_workshop_mod_details",
            new=provider_mock,
        ):
            _stub_status_and_info(manager, mod_ids)
            await manager.create_server_mods_data(mod_ids, force_refresh=True)

        provider_mock.assert_awaited_once_with(mod_ids, force_refresh=True)

    @pytest.mark.asyncio
    async def test_create_mod_list_info_reuses_details(self) -> None:
        """When ``create_mod_list_info`` is called with ``mod_details``
        pre-populated, the provider must NOT be queried again."""
        mod_ids = ["1", "2"]
        details = _details_for(mod_ids)

        manager = _build_manager()
        provider_mock = AsyncMock(return_value=details)
        with patch.object(
            manager.mod_metadata_provider,
            "get_workshop_mod_details",
            new=provider_mock,
        ):
            _stub_status_and_info(manager, mod_ids)
            await manager.create_mod_list_info(
                mod_ids, force_refresh=True, mod_details=details
            )

        # The pre-fetched details must be honoured; the provider must NOT
        # be queried again.
        provider_mock.assert_not_awaited()
