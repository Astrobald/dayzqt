"""Shared fixtures for end-to-end flow tests.

The flows exercise real widgets/controllers with real worker threads; only
the external service boundaries (network, Steam, filesystem caches fed by
services) are mocked.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtWidgets import QApplication

from gui.server_browser.selected_server_widget.main import SelectedServerWidget


@pytest.fixture
def selected_server_widget(qapp: QApplication, qtbot: Any) -> SelectedServerWidget:
    """Build a real SelectedServerWidget with a fully mocked service graph."""
    mock_prefs = MagicMock()
    mock_launcher = MagicMock()
    mock_a2s = MagicMock()
    mock_mod_meta = MagicMock()
    mock_steam = MagicMock()
    mock_server_mgr = MagicMock()

    with patch("gui.composition_root.create_application_context") as ctx_factory:
        mock_ctx = MagicMock()
        ctx_factory.return_value = mock_ctx
        mock_ctx.get.return_value = MagicMock()

        widget = SelectedServerWidget(
            preferences_controller=mock_prefs,
            launcher_controller=mock_launcher,
            a2s_query_service=mock_a2s,
            mod_metadata_provider=mock_mod_meta,
            steam_integration_service=mock_steam,
            server_manager_service=mock_server_mgr,
            workshop_display_service=MagicMock(),
            a2s_query_lock_manager=MagicMock(),
            theme_manager=MagicMock(),
        )
        qtbot.addWidget(widget)
        return widget
