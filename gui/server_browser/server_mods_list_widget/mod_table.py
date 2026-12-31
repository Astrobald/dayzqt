"""Mod table responsibilities for ServerModsListWidget.

This module owns table setup and all table-population logic, including:
- widget initialization for the mod table
- population from fetched mod metadata
- fallback population from raw mod ids
- actions column widget creation
- preview image fetching and URL validation
"""

from __future__ import annotations

import asyncio
import base64
import html
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import aiohttp
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QHeaderView,
    QLabel,
    QProgressBar,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.i18n import _
from core.types.mod_status import ModStatus
from core.utils.safe_logging import get_safe_logger
from gui.common.progress_bar_style import apply_primary_progress_colors
from gui.server_browser.server_mods_list_widget.helpers import (
    clean_mod_description,
    format_file_size,
    format_time_updated,
)
from gui.theming.font_utils import get_font_css, get_header_font_css

if TYPE_CHECKING:
    from gui.server_browser.server_mods_list_widget.main import ServerModsListWidget

logger = get_safe_logger(__name__)
# Status priority for default table sort. Lower value = higher in the list.
# The "action needed" group gathers everything that requires user attention
# (not installed, needs update). The "warning" group holds version warnings.
# Everything else ("ok" / unknown) lands at the bottom. Within each group
# rows are sorted alphabetically by mod name.
#
# IMPORTANT: keys MUST come from ``ModStatus.value`` (the single source of
# truth for the wire format used in the mod dict's ``status`` field). The
# ``validate_status_sort_priorities`` helper below runs at import time
# and fails loudly if a new ``ModStatus`` member is added without a
# priority, so a silent default ("unknown sorts as installed") bug
# cannot ship.
STATUS_SORT_PRIORITY: dict[str, int] = {
    ModStatus.NOT_INSTALLED.value: 0,
    ModStatus.NEEDS_UPDATE.value: 1,
    ModStatus.VERSION_WARNING.value: 2,
}
_STATUS_SORT_DEFAULT = 3
# Cache the set of known wire values once at import time so we don't pay
# the cost of building a set on every call.
_KNOWN_STATUS_VALUES: frozenset[str] = frozenset(
    member.value for member in ModStatus
) | frozenset(STATUS_SORT_PRIORITY.keys())


def validate_status_sort_priorities() -> None:
    """Fail loudly if ``STATUS_SORT_PRIORITY`` is out of sync with.

    ``ModStatus``.

    This is called once at import time. Without this guard, someone could
    add a new ``ModStatus`` member (e.g. ``REPAIR_REQUIRED``) and the new
    state would silently fall into the default "bottom" group because the
    priority dict has no entry for it — a confusing UX regression that
    would only show up in production.
    """
    # Every priority key must come from ModStatus, and vice versa the
    # interesting statuses (those that are NOT installed/ok) must have a
    # priority. The set of keys in the priority dict must therefore
    # include all non-installed ModStatus values; if a new one is added
    # without updating the dict we want an import-time failure.
    priority_keys = set(STATUS_SORT_PRIORITY.keys())
    for member in ModStatus:
        if member == ModStatus.INSTALLED or member == ModStatus.UNKNOWN:
            # These deliberately map to the default bucket ("everything
            # else") — no priority entry is required.
            continue
        if member.value not in priority_keys:
            raise RuntimeError(
                f"ModStatus.{member.name} ('{member.value}') has no entry "
                f"in STATUS_SORT_PRIORITY. Update the sort priorities in "
                f"gui/server_browser/server_mods_list_widget/mod_table.py "
                f"so the new status is placed in the right group."
            )


validate_status_sort_priorities()


def _coerce_status_value(raw: Any) -> str:
    """Return a comparable string for a mod dict's ``status`` field.

    The field is typed as ``str`` (``ModStatus.value``) but defensively
    accept ``ModStatus`` enums, ``None`` and other types so a bug
    elsewhere cannot crash the table sort.
    """
    if raw is None:
        return ""
    if isinstance(raw, ModStatus):
        return raw.value
    if isinstance(raw, str):
        return raw
    return str(raw)


def _warn_on_unknown_status(mod_id: Any, raw_status: Any) -> None:
    """Log (once-ish) when a mod carries a status the sort dict doesn't.

    know about. Helps catch schema drift early.
    """
    if raw_status in (None, ""):
        return
    if isinstance(raw_status, ModStatus):
        return
    if not isinstance(raw_status, str):
        return
    if raw_status in _KNOWN_STATUS_VALUES:
        return
    logger.warning(
        "Unknown mod status '%s' for mod_id=%s — placing it in the default "
        "(bottom) group. Update ModStatus in gui/common/mod_info_manager.py "
        "if this is a new state.",
        raw_status,
        mod_id,
    )


def sort_mods_for_display(mods: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return a copy of ``mods`` ordered for display in the table.

    Order:
        1. ``not_installed`` (action required) — alphabetical
        2. ``needs_update`` (action required) — alphabetical
        3. ``version_warning`` (installed but flagged) — alphabetical
        4. everything else (installed, unknown, etc.) — alphabetical

    The sort is stable: within each group, mods with the same status keep
    their relative order, then a deterministic alphabetical tiebreaker is
    applied using ``mod_name`` (case-insensitive).
    """

    def sort_key(mod: dict[str, Any]) -> tuple[int, str, str]:
        raw_status = mod.get("status")
        _warn_on_unknown_status(mod.get("mod_id"), raw_status)
        status = _coerce_status_value(raw_status)
        priority = STATUS_SORT_PRIORITY.get(status, _STATUS_SORT_DEFAULT)
        name = str(mod.get("mod_name", ""))
        mod_id = str(mod.get("mod_id", ""))
        return (priority, name.casefold(), mod_id)

    return sorted(mods, key=sort_key)


class ModTableBuilder:
    """Build and populate the server mods table widget."""

    def __init__(self, parent: ServerModsListWidget) -> None:
        """Initialize the ModTableBuilder."""
        self.parent = parent

    def setup_ui(self, layout: QVBoxLayout) -> None:
        """Create the mod table, progress bar and empty state widgets."""
        parent = self.parent

        parent.mod_table = QTableWidget()
        parent.mod_table.setColumnCount(3)
        parent.mod_table.setHorizontalHeaderLabels(
            [_("Mod Name"), _("Status"), _("Actions")]
        )
        parent.mod_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        parent.mod_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        parent.mod_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        parent.mod_table.setAlternatingRowColors(True)
        parent.mod_table.setSortingEnabled(True)
        parent.mod_table.setShowGrid(True)
        parent.mod_table.setGridStyle(Qt.PenStyle.SolidLine)
        parent.mod_table.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )

        header = parent.mod_table.horizontalHeader()
        if header:
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
            parent.mod_table.setColumnWidth(2, 70)
            header.setStretchLastSection(False)
            header.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)

        vertical_header = parent.mod_table.verticalHeader()
        if vertical_header is not None:
            vertical_header.setVisible(False)

        # Global progress bar sits above the table so it cannot be
        # confused with the action button below the panel, matching the
        # position used by the embedded launch progress panel. It shares
        # the action button colors: primary fill, contrast text.
        parent.progress_bar = QProgressBar()
        parent.progress_bar.setVisible(False)
        apply_primary_progress_colors(parent.progress_bar)
        layout.addWidget(parent.progress_bar)

        layout.addWidget(parent.mod_table, 1)

        parent.top_stretch_index = layout.count()
        layout.addStretch()

        parent.empty_container = QWidget()
        parent.empty_container.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        empty_layout = QVBoxLayout(parent.empty_container)
        empty_layout.setContentsMargins(0, 0, 0, 0)
        empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.setSpacing(10)

        parent.empty_icon = QLabel("\U0001f5a5\ufe0f")
        parent.empty_icon.setStyleSheet("font-size: 48px;")
        parent.empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(parent.empty_icon)

        parent.empty_title = QLabel(_("No Server Selected"))
        parent.empty_title.setStyleSheet(get_header_font_css(bold=True))
        parent.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(parent.empty_title)

        parent.empty_description = QLabel(
            _("Select a server from the list to view and manage its mods")
        )
        parent.empty_description.setWordWrap(True)
        parent.empty_description.setStyleSheet(
            f"color: {parent._text_color}; {get_font_css()}"
        )
        parent.empty_description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(parent.empty_description)

        parent.empty_hint = QLabel(
            "\U0001f4a1 " + _("Tip: Click on a server in the browser to see its mods")
        )
        parent.empty_hint.setWordWrap(True)
        parent.empty_hint.setStyleSheet(
            f"color: {parent._hint_color}; {get_font_css(italic=True)}"
        )
        parent.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(parent.empty_hint)

        layout.addWidget(parent.empty_container)

        layout.addStretch()
        parent.empty_stretch_index = layout.count() - 1

        parent.mod_table.setVisible(False)

    def populate_with_data(
        self, mod_data: list[dict[str, Any]], update_model: bool = True
    ) -> None:
        """Populate the table using fetched mod metadata.

        Args:
            mod_data: Mod metadata rows to display.
            update_model: When False, the call only fills the table rows
                and leaves ``parent._current_mods`` untouched (used for
                search-filtered displays).
        """
        parent = self.parent
        # Default sort: action-needed first (not_installed, needs_update),
        # then version_warning, then everything else; alphabetical within
        # each group. User can still click column headers to re-sort.
        sorted_mods = sort_mods_for_display(mod_data)
        if update_model:
            parent._current_mods = list(sorted_mods)
        parent.mod_table.setRowCount(len(sorted_mods))
        for _r in range(parent.mod_table.rowCount()):
            parent.mod_table.setCellWidget(_r, 2, None)
        parent.mod_table.setSortingEnabled(False)

        for row, mod in enumerate(sorted_mods):
            name_item = QTableWidgetItem(mod["mod_name"])
            name_item.setTextAlignment(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            mod_id_str = str(mod["mod_id"])
            name_item.setData(Qt.ItemDataRole.UserRole, mod_id_str)
            mod_description = mod.get("description")

            tooltip_parts = [
                f"<b>{html.escape(str(mod['mod_name']))}</b>",
                f"<b>Workshop ID: {html.escape(mod_id_str)}</b>",
            ]

            file_size = mod.get("file_size", 0)
            time_updated = mod.get("time_updated", 0)
            try:
                file_size = int(file_size)
            except (ValueError, TypeError):
                file_size = 0

            try:
                time_updated = int(time_updated)
            except (ValueError, TypeError):
                time_updated = 0

            if file_size > 0:
                size_text = format_file_size(file_size)
                date_text = format_time_updated(time_updated)
                tooltip_parts.append(
                    "<b>"
                    + _("Size: {} • Last update: {}").format(size_text, date_text)
                    + "</b>"
                )

            preview_image_data_uri = mod.get("preview_image_data_uri")
            if preview_image_data_uri:
                tooltip_parts.append(
                    f'<img src="{html.escape(str(preview_image_data_uri))}" '
                    'width="350">'
                )

            if mod_description:
                cleaned_description = clean_mod_description(mod_description)
                if cleaned_description.strip():
                    description_lines = cleaned_description.splitlines()
                    if len(description_lines) > 15:
                        truncated_description = "<br>".join(
                            html.escape(line) for line in description_lines[:15]
                        )
                        tooltip_parts.append(
                            '<table width="350"><tr><td style="text-align: justify;">'
                            + _("Description: {}").format(truncated_description)
                            + "<br>"
                            + _("... ({} more lines)").format(
                                len(description_lines) - 15
                            )
                            + "</td></tr></table>"
                        )
                    else:
                        html_description = "<br>".join(
                            html.escape(line) for line in description_lines
                        )
                        tooltip_parts.append(
                            '<table width="350"><tr><td style="text-align: justify;">'
                            + _("Description: {}").format(html_description)
                            + "</td></tr></table>"
                        )

            name_item.setToolTip("<br>".join(tooltip_parts))

            status_item = QTableWidgetItem(mod["status_text"])
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            status_item.setForeground(
                QColor(parent._resolve_status_color(parent._palette, mod.get("status")))
            )
            status_item.setToolTip(mod["status_tooltip"])

            parent.mod_table.setItem(row, 0, name_item)
            parent.mod_table.setItem(row, 1, status_item)
            parent._add_actions_widget(row, mod_id_str)

        parent.mod_table.setSortingEnabled(True)
        parent.repair_button.setEnabled(bool(sorted_mods))
        parent.refresh_button.setEnabled(bool(sorted_mods))

    def populate_fallback(
        self, mod_ids: list[str], names: dict[str, str] | None = None
    ) -> None:
        """Populate the table from raw mod ids when metadata fetch failed.

        Args:
            mod_ids: List of mod IDs to display.
            names: Optional dict mapping mod_id → real workshop title/name.
                When provided, use the real name instead of the ``Mod {id}``
                fallback for mods that have a match.
        """
        parent = self.parent
        # Build minimal mod dicts so we can apply the same priority sort
        # as the metadata-driven path. All fallback rows are treated as
        # ``ModStatus.NOT_INSTALLED`` (we couldn't fetch their state), so
        # they end up at the top of the list — which is what the user
        # wants to see when metadata fetch failed.
        fallback_rows: list[dict[str, Any]] = []
        for mod_id in mod_ids:
            mod_id_str = str(mod_id)
            mod_info = parent._get_mod_info(mod_id_str)
            mod_name = (names or {}).get(mod_id_str) or mod_info.get(
                "name", _("Mod {}").format(mod_id_str)
            )
            fallback_rows.append(
                {
                    "mod_id": mod_id_str,
                    "mod_name": mod_name,
                    "status": ModStatus.NOT_INSTALLED.value,
                }
            )
        sorted_rows = sort_mods_for_display(fallback_rows)

        parent._current_mods = []
        parent.mod_table.setRowCount(len(sorted_rows))
        for _r in range(parent.mod_table.rowCount()):
            parent.mod_table.setCellWidget(_r, 2, None)
        parent.mod_table.setSortingEnabled(False)

        # ``_current_mods`` must mirror what is actually displayed. The
        # previous code stored the minimal ``_get_mod_info`` payload
        # (``workshop_id`` / ``name``) instead of the enriched rows, which
        # broke three consumers: the theme re-render (needs ``mod_name``),
        # the action button state (needs ``status``) and the install/repair
        # helpers (need ``mod_id``).
        display_rows: list[dict[str, Any]] = []
        for row, mod in enumerate(sorted_rows):
            mod_id_str = str(mod["mod_id"])
            mod_info = parent._get_mod_info(mod_id_str)
            if names and mod_id_str in names:
                mod_name = names[mod_id_str]
            else:
                mod_name = mod_info.get("name", _("Mod {}").format(mod_id_str))
            status_text, status_color, status_tooltip = parent._get_mod_status(
                mod_id_str, mod_info
            )
            display_rows.append(
                {
                    **mod,
                    "mod_name": mod_name,
                    "status_text": status_text,
                    "status_color": status_color,
                    "status_tooltip": status_tooltip,
                    "is_installed": False,
                }
            )

            name_item = QTableWidgetItem(mod_name)
            name_item.setTextAlignment(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            name_item.setData(Qt.ItemDataRole.UserRole, mod_id_str)
            name_item.setToolTip(
                _("<b>{}</b><br><b>Workshop ID: {}</b>").format(mod_name, mod_id_str)
            )

            status_item = QTableWidgetItem(status_text)
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            status_item.setForeground(QColor(status_color))
            status_item.setToolTip(status_tooltip)

            parent.mod_table.setItem(row, 0, name_item)
            parent.mod_table.setItem(row, 1, status_item)
            parent._add_actions_widget(row, mod_id_str)

        parent._current_mods = display_rows
        parent.mod_table.setSortingEnabled(True)
        parent.repair_button.setEnabled(bool(display_rows))
        parent.refresh_button.setEnabled(bool(display_rows))

    def clear_table(self) -> None:
        """Wipe the mod table immediately.

        Used when the user switches servers so the previous server's
        rows are not displayed while the new A2S query is in flight.
        Also clears the ``_current_mods`` cache so any in-flight refresh
        for the *previous* server cannot repopulate stale data once the
        new server's data arrives.
        """
        parent = self.parent
        # Clear cell widgets and items. setItem(None) detaches items
        # cleanly, preventing "item already owned" errors on repopulate.
        for row in range(parent.mod_table.rowCount()):
            parent.mod_table.setCellWidget(row, 0, None)
            parent.mod_table.setCellWidget(row, 1, None)
            parent.mod_table.setCellWidget(row, 2, None)
            # Detach items by setting them to None (Qt handles cleanup)
            parent.mod_table.setItem(row, 0, None)
            parent.mod_table.setItem(row, 1, None)
        parent.mod_table.setRowCount(0)
        parent._current_mods = []
        parent._all_mods = []

    def create_actions_widget(self, row: int, mod_id: str) -> None:
        """Delegate to parent widget action-widget factory."""
        self.parent._add_actions_widget(row, mod_id)

    @staticmethod
    def is_valid_preview_url(url: str) -> bool:
        """Validate preview URL to prevent SSRF and injection attacks.

        Uses domain-suffix matching so Steam CDN migrations keep working
        (e.g. ``cdn.cloudflare.steamstatic.com`` →
        ``shared.cloudflare.steamstatic.com`` →
        ``store_item_assets/...steamusercontent.com``).
        """
        try:
            parsed = urlparse(url)
        except ValueError:
            return False

        allowed_schemes = {"http", "https"}
        allowed_domain_suffixes = (
            ".steamcommunity.com",
            ".steamusercontent.com",
            ".steamstatic.com",
            ".steampowered.com",
        )

        if parsed.scheme not in allowed_schemes:
            return False
        hostname = parsed.hostname
        if not hostname:
            return False
        # Exact apex domain or an explicit subdomain of a trusted base.
        if hostname.endswith(allowed_domain_suffixes):
            return True
        trusted_apexes = {
            "steamcommunity.com",
            "steamusercontent.com",
            "steamstatic.com",
            "steampowered.com",
        }
        return hostname in trusted_apexes

    async def fetch_preview_images(self, mod_data: list[dict[str, Any]]) -> None:
        """Fetch preview images for mods and store them as base64 data URIs."""
        mods_with_urls = [mod for mod in mod_data if mod.get("preview_url")]

        if not mods_with_urls:
            return

        async with aiohttp.ClientSession() as session:
            tasks = [
                self._fetch_single_image_with_session(mod, session)
                for mod in mods_with_urls
            ]
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _fetch_single_image_with_session(
        self, mod: dict[str, Any], session: aiohttp.ClientSession
    ) -> None:
        """Fetch a single preview image asynchronously with shared session."""
        preview_url = mod.get("preview_url")
        if not preview_url or not self.is_valid_preview_url(preview_url):
            if preview_url:
                logger.warning(
                    "Invalid preview URL for mod %s: %s",
                    mod.get("mod_id"),
                    preview_url,
                )
            return

        try:
            async with session.get(
                preview_url, timeout=aiohttp.ClientTimeout(total=10)
            ) as response:
                if response.status != 200:
                    logger.warning(
                        "Preview image for mod %s returned HTTP %d",
                        mod.get("mod_id"),
                        response.status,
                    )
                    return
                image_data = await response.read()
                content_type = response.headers.get("Content-Type", "image/jpeg")

            image_base64 = base64.b64encode(image_data).decode("utf-8")
            mod["preview_image_data_uri"] = f"data:{content_type};base64,{image_base64}"
        except aiohttp.ClientError as e:
            logger.warning(
                "Network error fetching preview image for mod %s: %s",
                mod.get("mod_id"),
                e,
            )
            mod.pop("preview_image_data_uri", None)
        except (ValueError, TypeError) as e:
            logger.error(
                "Encoding error fetching preview image for mod %s: %s",
                mod.get("mod_id"),
                e,
            )
            mod.pop("preview_image_data_uri", None)
