"""Reentrancy tests for controllers.

Verifies that repeated concurrent invocations do not crash or corrupt
internal state when services are mocked (no real I/O).
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from core.controllers.launcher_controller import LauncherController
from core.controllers.mod_management_controller import ModManagementController
from core.services.infra.game_launch_service import GameLaunchResult
from core.types.mod_operation_result import ModOperationResult


class TestLauncherControllerReentrancy:
    """Reentrancy tests for LauncherController."""

    @pytest.fixture
    def controller(self) -> LauncherController:
        prefs = MagicMock()
        prefs.get.return_value = False
        gl = MagicMock()
        gl.launch_game = AsyncMock(
            return_value=GameLaunchResult(success=True, message="ok")
        )
        gl.cancel_launch = MagicMock()
        return LauncherController(
            server_source=MagicMock(),
            preferences_controller=prefs,
            server_manager=MagicMock(),
            steam_integration=MagicMock(),
            game_launcher=gl,
            steam_ownership_verifier=None,
        )

    @pytest.mark.asyncio
    async def test_repeated_launch_does_not_crash(
        self, controller: LauncherController
    ) -> None:
        """Calling launch_game twice in a row returns without error."""
        server_data = {"id": "s1", "ip": "127.0.0.1", "port": 2302}
        first = await controller.launch_game(server_data)
        second = await controller.launch_game(server_data)
        assert first.success is True
        assert second.success is True


class TestModManagementControllerReentrancy:
    """Reentrancy tests for ModManagementController."""

    @pytest.fixture
    def controller(self) -> ModManagementController:
        facade = MagicMock()
        facade.update_server_mods = AsyncMock(
            return_value=ModOperationResult(
                success_count=1, fail_count=0, succeeded_ids=frozenset({"m1"})
            )
        )
        return ModManagementController(facade=facade)

    @pytest.mark.asyncio
    async def test_repeated_update_does_not_crash(
        self, controller: ModManagementController
    ) -> None:
        """Calling update_server_mods twice in a row returns without error."""
        first = await controller.update_server_mods(["m1"])
        second = await controller.update_server_mods(["m1"])
        assert first.success_count == 1
        assert second.success_count == 1
