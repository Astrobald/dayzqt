"""Steam section logic for EnvironmentSettingsPage.

This module owns the Steam launch options import and application logic,
keeping the main widget focused on UI orchestration.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import TYPE_CHECKING

from core.constants.env_vars import STANDARD_ENV_VARS
from core.services.path_auto_detector import resolve_steam_path
from core.utils.safe_logging import get_safe_logger
from gui.main.settings.environment_settings_page.launch_options_worker import (
    LaunchOptionsImportWorker,
)

if TYPE_CHECKING:
    from gui.main.settings.environment_settings_page.main import EnvironmentSettingsPage

logger = get_safe_logger(__name__)

# Workers that outlived their wait() timeout are kept referenced here so the
# running QThread is never destroyed mid-flight; each removes itself on
# 'finished'.
_orphaned_workers: set[LaunchOptionsImportWorker] = set()


class SteamSection:
    """Steam launch options import and sync logic."""

    def __init__(self, parent: EnvironmentSettingsPage) -> None:
        """Initialize the Steam section.

        Args:
            parent: The owning EnvironmentSettingsPage.

        """
        self.parent = parent

    def resolve_steam_path(self) -> Path | None:
        """Resolve the Steam installation path (configured pref or detected)."""
        parent = self.parent
        return resolve_steam_path(
            parent.preferences_controller.get("steam_path"),
            parent._path_auto_detector,
        )

    def import_launch_options_from_steam(self) -> None:
        """Start a background import of Steam's Launch Options.

        The blocking file I/O (Steam path resolution + localconfig.vdf parse)
        runs in a worker thread so opening the Settings stays responsive even
        with a large localconfig.vdf. Results are merged into the fields via
        :meth:`on_launch_options_imported`.
        """
        parent = self.parent
        parent._stop_import_thread()
        configured = parent.preferences_controller.get("steam_path")
        configured_str = str(configured) if configured else ""

        from core.utils.game_app_id import get_game_app_id

        parent._import_thread = LaunchOptionsImportWorker(
            configured_str,
            launch_options_service=parent._steam_launch_options_service,
            app_id=get_game_app_id(parent.preferences_controller),
        )
        parent._import_thread.imported.connect(parent._on_launch_options_imported)
        parent._import_thread.failed.connect(parent._on_launch_options_import_failed)
        parent._import_thread.start()

    def on_launch_options_imported(
        self, env_vars: dict[str, str], wrapper: str
    ) -> None:
        """Merge imported Launch Options into the fields, then clean up."""
        parent = self.parent
        parent._apply_imported_launch_options(env_vars, wrapper)
        parent._stop_import_thread()

    def on_launch_options_import_failed(self) -> None:
        """Leave the fields untouched when the import failed, then clean up."""
        parent = self.parent
        parent._stop_import_thread()

    def apply_imported_launch_options(
        self, env_vars: dict[str, str], wrapper: str
    ) -> None:
        """Merge Steam's unmanaged env vars and wrapper into the fields.

        Custom Variables become the union of the current field content and the
        imported unmanaged variables, deduplicated by key (imported/Steam value
        wins on conflict, as localconfig.vdf is the source of truth). Variables
        managed by dedicated widgets (``STANDARD_ENV_VARS``) are excluded. The
        wrapper is only overwritten when Steam actually defines one, so an
        un-launched wrapper typed in DayZQt is preserved.

        Args:
            env_vars: Environment variables parsed from Steam Launch Options.
            wrapper: Wrapper command parsed from Steam Launch Options.

        """
        parent = self.parent
        imported = {
            key: value
            for key, value in env_vars.items()
            if key not in STANDARD_ENV_VARS
        }

        existing = parent.audio_vars_edit.get_vars_dict()
        merged = {**existing, **imported}

        parent.audio_vars_edit.set_vars_dict(merged)
        if wrapper:
            parent.launch_wrapper_edit.setText(wrapper)

    def stop_import_thread(self) -> None:
        """Stop and dispose of the import worker thread if any.

        Never blocks the GUI thread: a still-running worker is orphaned and
        cleaned up on ``finished``. Its signals are disconnected first so a
        late result cannot merge a stale import into the fields — or into a
        newer import started after this call.
        """
        parent = self.parent
        thread = parent._import_thread
        if thread is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                thread.imported.disconnect(parent._on_launch_options_imported)
                thread.failed.disconnect(parent._on_launch_options_import_failed)
            thread.quit()
            if thread.isRunning():
                _orphaned_workers.add(thread)
                thread.finished.connect(lambda _t=thread: _orphaned_workers.discard(_t))
                thread.finished.connect(thread.deleteLater)
            else:
                thread.deleteLater()
        parent._import_thread = None
