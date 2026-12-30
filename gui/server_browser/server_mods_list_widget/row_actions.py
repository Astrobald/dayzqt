"""Per-row action buttons for ServerModsListWidget.

Extracted from ``main.py`` as a mixin: builds the Workshop / install /
delete button container placed in the Actions column of each mod row.
"""

from __future__ import annotations

import html
from typing import TYPE_CHECKING, Any

from PyQt6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from core.config.default_config import DefaultConfig
from core.i18n import _
from gui.server_browser.server_mods_list_widget.helpers import format_file_size

if TYPE_CHECKING:
    from gui.server_browser.server_mods_list_widget.mod_operations import (
        ModOperations,
    )


class RowActionsMixin:
    """Actions-column widget factory for mod table rows."""

    # Type-only attribute contracts provided by ServerModsListWidget.
    mod_table: Any
    _current_mods: list[dict[str, Any]]
    on_open_workshop: Any
    _mod_operations: ModOperations
    _services_available: bool

    _INSTALL_BUTTON_PROPERTY = "dayzqt_install_button"

    def set_services_available(self, available: bool) -> None:
        """Enable/disable per-mod install buttons on reachability changes."""
        if self._services_available == available:
            return
        self._services_available = available
        viewport = self.mod_table.viewport()
        if viewport is None:
            return
        for button in viewport.findChildren(QPushButton):
            if button.property(self._INSTALL_BUTTON_PROPERTY):
                self._apply_availability_to_install_button(button)

    def _apply_availability_to_install_button(self, button: QPushButton) -> None:
        """Apply the current availability state to an install/update button.

        The original tooltip is preserved in a dynamic property so it can be
        restored when services come back.
        """
        if self._services_available:
            original = button.property("offline_orig_tooltip")
            if original is not None:
                button.setToolTip(str(original))
                button.setProperty("offline_orig_tooltip", None)
            button.setEnabled(True)
        else:
            if button.property("offline_orig_tooltip") is None:
                button.setProperty("offline_orig_tooltip", button.toolTip())
            button.setToolTip(
                "<b>\u26a0 "
                + _("Steam services unreachable")
                + "</b><br>"
                + _("Mod download is disabled until connectivity returns.")
            )
            button.setEnabled(False)

    def _add_actions_widget(self, row: int, mod_id: str) -> None:
        """Create and add the actions widget for the Actions column."""
        container = QWidget(self.mod_table.viewport())
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        open_btn = QPushButton("\U0001f517")
        open_btn.setToolTip(
            _("<div>Open mod {} in Steam Workshop</div>").format(mod_id)
        )
        open_btn.setFixedSize(
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
        )
        open_btn.clicked.connect(lambda: self.on_open_workshop(mod_id))
        open_btn.setAccessibleName(_("Open mod {} in Steam Workshop").format(mod_id))
        layout.addWidget(open_btn)

        install_btn = QPushButton("\U0001f4e5")
        tooltip_parts = []
        for mod in self._current_mods:
            if str(mod.get("mod_id")) == mod_id:
                mod_name = mod.get("mod_name", _("Mod {}").format(mod_id))
                mod_status = mod.get("status", "unknown")
                status_text = mod.get("status_text", _("Unknown"))

                file_size = mod.get("file_size", 0)
                try:
                    file_size_int = int(file_size)
                    if file_size_int > 0:
                        file_size = format_file_size(file_size_int)
                    else:
                        file_size = None
                except (ValueError, TypeError):
                    file_size = None

                if mod_status == "not_installed":
                    tooltip_parts.append("<b>" + _("Action: Install new mod") + "</b>")
                elif mod_status == "needs_update":
                    tooltip_parts.append(
                        "<b>" + _("Action: Update to latest version") + "</b>"
                    )
                elif mod_status == "version_warning":
                    tooltip_parts.append(
                        "<b>"
                        + _("Action: No update required (mod is up-to-date)")
                        + "</b>"
                    )
                else:
                    tooltip_parts.append(
                        "<b>" + _("Action: Ensure mod is up-to-date") + "</b>"
                    )

                tooltip_parts.insert(0, f"<b>{html.escape(str(mod_name))}</b>")
                tooltip_parts.append(f"<b>Workshop ID: {html.escape(str(mod_id))}</b>")
                tooltip_parts.append(
                    "<b>"
                    + _("Status: {}").format(html.escape(str(status_text)))
                    + "</b>"
                )

                if file_size:
                    tooltip_parts.append(
                        "<b>" + _("Download size: {}").format(file_size) + "</b>"
                    )

                tooltip_parts.append("\U0001f4e5 " + _("Download via Steam Workshop"))
                tooltip_parts.append(
                    "\u23f3 " + _("Automatic validation (SHA-256 + structure)")
                )
                tooltip_parts.append(
                    "\U0001f4c2 " + _("Save to Steam workshop directory")
                )

                break
        else:
            tooltip_parts = [
                "<b>" + _("Mod {}").format(html.escape(str(mod_id))) + "</b>",
                f"<b>Workshop ID: {html.escape(str(mod_id))}</b>",
                "<b>" + _("Action: Install or update") + "</b>",
            ]

        install_btn.setToolTip("<br>".join(tooltip_parts))
        install_btn.setFixedSize(
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
        )
        install_btn.clicked.connect(
            lambda: self._mod_operations.handle_install_update(mod_id)
        )
        install_btn.setProperty(self._INSTALL_BUTTON_PROPERTY, True)
        install_btn.setAccessibleName(_("Install or update mod {}").format(mod_id))
        self._apply_availability_to_install_button(install_btn)
        layout.addWidget(install_btn)

        delete_btn = QPushButton("\U0001f5d1\ufe0f")
        delete_btn.setToolTip(_("<div>Delete mod {}</div>").format(mod_id))
        delete_btn.setFixedSize(
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
        )
        delete_btn.clicked.connect(
            lambda: self._mod_operations.handle_delete_mod(mod_id)
        )
        delete_btn.setAccessibleName(_("Delete mod {}").format(mod_id))
        layout.addWidget(delete_btn)

        layout.addStretch()
        self.mod_table.setCellWidget(row, 2, container)
