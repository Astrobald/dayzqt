"""Incremental reader for Steam client launch activity in console_log.txt.

Steam logs every ``LaunchApp`` state transition and game process spawn in
``<steam_path>/logs/console_log.txt``. Tailing that file lets the launcher
tell whether an ``-applaunch`` request was received by the client — and is
possibly waiting on a user dialog — instead of guessing from process
presence alone. When the log is unavailable the caller falls back to timed
retries.
"""

import re
from pathlib import Path

# console_log.txt entries look like:
#   [2026-12-21 15:10:04] GameAction [AppID 221100, ActionID 1] : LaunchApp changed task to CreatingProcess with ""
#   [2026-12-21 15:10:04] Game process added : AppID 221100 "...", ProcID 86532, IP 0.0.0.0:0
_APPID_RE_TEMPLATE = r"AppID {app_id}\b"
_LAUNCH_APP_MARKER = "LaunchApp"
_GAME_PROCESS_MARKER = "Game process"


class SteamLaunchLogWatcher:
    """Track LaunchApp activity for one app in Steam's console log.

    The watcher tails the log incrementally: it starts at the current end
    of file and only inspects bytes appended afterwards, so entries from
    previous sessions are ignored. ``poll`` returns True once a
    ``LaunchApp`` or ``Game process`` line for the watched app id appears,
    meaning Steam accepted (or is still processing) the launch request —
    including the case where it waits for a user dialog — and retries must
    stop.
    """

    def __init__(self, log_path: Path, app_id: str) -> None:
        """Create a watcher; use :meth:`create` to prime the offset."""
        self._log_path = log_path
        self._app_id_re = re.compile(_APPID_RE_TEMPLATE.format(app_id=app_id))
        self._offset: int | None = None
        self._seen = False

    @classmethod
    def create(
        cls, steam_path: Path | None, app_id: str
    ) -> "SteamLaunchLogWatcher | None":
        """Build a watcher for ``<steam_path>/logs/console_log.txt``.

        Returns None when no Steam path is known or the log file does not
        exist yet; callers then use timed retries instead.
        """
        if steam_path is None:
            return None
        log_path = steam_path / "logs" / "console_log.txt"
        try:
            offset = log_path.stat().st_size
        except OSError:
            return None
        watcher = cls(log_path, app_id)
        watcher._offset = offset
        return watcher

    @property
    def activity_seen(self) -> bool:
        """Return True once launch activity for the app was observed."""
        return self._seen

    def poll(self) -> bool:
        """Scan newly appended bytes; True once activity is seen.

        A shrinking file means the log rotated: the offset resets so the
        fresh file is read from the start.
        """
        if self._seen or self._offset is None:
            return self._seen
        try:
            size = self._log_path.stat().st_size
        except OSError:
            return False
        if size < self._offset:
            self._offset = 0
        if size == self._offset:
            return False
        try:
            with self._log_path.open("r", encoding="utf-8", errors="replace") as fh:
                fh.seek(self._offset)
                chunk = fh.read()
                self._offset = fh.tell()
        except OSError:
            return False
        return self._scan(chunk)

    def _scan(self, chunk: str) -> bool:
        for line in chunk.splitlines():
            if not self._app_id_re.search(line):
                continue
            if _LAUNCH_APP_MARKER in line or _GAME_PROCESS_MARKER in line:
                self._seen = True
                return True
        return False
