from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def _reset_dialog_throttle() -> Iterator[None]:
    """Reset DialogFactory throttle before each test."""
    try:
        from gui.common.dialog_factory import DialogFactory

        DialogFactory.reset_throttle()
    except (ImportError, AttributeError):
        pass
    yield


@pytest.fixture(autouse=True)
def restore_theme_colors() -> Iterator[None]:
    """Restore the installed theme palette after a test.

    The palette is a frozen :class:`ThemePalette`: a theme change swaps the
    whole palette in via ``install_palette``. Under pytest-xdist a worker
    reuses the same interpreter for many tests, so a test that pins a theme
    would otherwise leak into the next one.

    Autouse: isolation must not depend on each test remembering to ask for
    it. Restoring the palette object is one assignment, cheaper than
    snapshotting its 78 fields.
    """
    from gui.theme.colors import current_palette, install_palette

    installed = current_palette()
    try:
        yield
    finally:
        install_palette(installed)
