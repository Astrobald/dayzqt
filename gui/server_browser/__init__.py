"""Server browser components for DayZ server discovery and management."""

from __future__ import annotations

import importlib
from typing import Any

_EXPORT_MODULES: dict[str, str] = {
    "IServerBrowserController": "gui.server_browser.controller",
    "ServerBrowserController": "gui.server_browser.controller",
    "DistanceCalculator": "gui.server_browser.selected_server_components",
    "FavoritesManager": "gui.server_browser.selected_server_components",
    "IDistanceCalculator": "gui.server_browser.selected_server_components",
    "IFavoritesManager": "gui.server_browser.selected_server_components",
    "ILaunchManager": "gui.server_browser.selected_server_components",
    "IServerDataRefresher": "gui.server_browser.selected_server_components",
    "IServerDisplayManager": "gui.server_browser.selected_server_components",
    "IServerModQueryService": "gui.server_browser.selected_server_components",
    "LaunchManager": "gui.server_browser.selected_server_components",
    "ServerDataRefresher": "gui.server_browser.selected_server_components",
    "ServerDisplayManager": "gui.server_browser.selected_server_components",
    "ServerModQueryService": "gui.server_browser.selected_server_components",
    "SelectedServerWidget": "gui.server_browser.selected_server_widget",
    "ServerBrowserTab": "gui.server_browser.server_browser_tab",
    "ServerFiltersWidget": "gui.server_browser.server_filters_widget",
    "ServerSearchWidget": "gui.server_browser.server_search_widget",
    "ServerTableWidget": "gui.server_browser.view.server_table_widget",
}

__all__ = [
    "DistanceCalculator",
    "FavoritesManager",
    "IDistanceCalculator",
    "IFavoritesManager",
    "ILaunchManager",
    "IServerBrowserController",
    "IServerDataRefresher",
    "IServerDisplayManager",
    "IServerModQueryService",
    "LaunchManager",
    "SelectedServerWidget",
    "ServerBrowserController",
    "ServerBrowserTab",
    "ServerDataRefresher",
    "ServerDisplayManager",
    "ServerFiltersWidget",
    "ServerModQueryService",
    "ServerSearchWidget",
    "ServerTableWidget",
]


def __getattr__(name: str) -> Any:
    """Resolve re-exported names lazily to avoid import cycles."""
    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = importlib.import_module(module_name)
    return getattr(module, name)
