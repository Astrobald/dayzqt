"""Regression guard for the Play button reentrancy fix.

The Play button must not be re-triggered while a connection is in
progress. This test pins the guard in the source so a future refactor
cannot silently drop it.
"""

from pathlib import Path


def test_connect_in_progress_guard_present() -> None:
    source = Path("gui/server_browser/view/panels/server_mods_panel.py").read_text()
    assert "_connect_in_progress" in source
    assert "PREPARING" in source
