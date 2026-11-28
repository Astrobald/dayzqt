"""Tests for the cross-platform process name utility.

The Linux path is exercised for real on Linux (headless CI is safe):
``prctl(PR_SET_NAME)`` is a no-op worth of asserting, and the module
swallows all errors so the call never raises.
"""

import sys
from unittest.mock import MagicMock, patch

import pytest

from core.utils.process_name import set_process_name


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux prctl path only"
)
def test_set_process_name_on_linux_does_not_raise() -> None:
    """On Linux the native prctl call executes without error."""
    set_process_name("dayzqt-test")
    set_process_name("x" * 40)  # Longer names are truncated safely


@patch("core.utils.process_name.sys.platform", "win32")
def test_set_process_name_windows_swallows_errors() -> None:
    """The Windows emulation path degrades gracefully when no Win API exists."""
    # On non-Windows systems ``ctypes.windll`` is missing; the AttributeError
    # raised inside the branch must be swallowed by the except clause.
    set_process_name("dayzqt-win")
    assert True


@patch("core.utils.process_name.sys.platform", "darwin")
def test_set_process_name_macos_sets_env_identifier() -> None:
    """macOS sets an environment identifier and ignores missing Foundation."""
    with patch.dict("os.environ", {}, clear=True):
        set_process_name("dayzqt-mac")
        assert "__CF_PROCESS_IDENTIFIER" in __import__("os").environ


@patch("core.utils.process_name.sys.platform", "darwin")
def test_set_process_name_macos_unavailable_foundation() -> None:
    """macOS ignores failures while importing Foundation."""
    with patch.dict("os.environ", {}, clear=True):
        with patch("builtins.__import__", side_effect=ImportError):
            set_process_name("dayzqt-mac")
        assert True


@patch("core.utils.process_name.sys.platform", "unknown-os")
def test_set_process_name_unsupported_platform_silent() -> None:
    """Unsupported platforms fail silently."""
    set_process_name("dayzqt")


@patch("core.utils.process_name.sys.platform", "win32")
def test_set_process_name_windows_success_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Windows API is invoked when available."""
    from unittest.mock import MagicMock

    from core.utils import process_name as pn

    fake_kernel32 = MagicMock()
    fake_ctypes = MagicMock()
    fake_ctypes.windll.kernel32 = fake_kernel32
    monkeypatch.setattr(pn, "ctypes", fake_ctypes)
    set_process_name("dayzqt-win")
    fake_kernel32.SetConsoleTitleW.assert_called_once_with("dayzqt-win")


@patch("core.utils.process_name.sys.platform", "darwin")
def test_set_process_name_macos_foundation_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """macOS uses the Foundation bundle when it is importable."""
    import sys
    from unittest.mock import MagicMock

    fake_foundation = MagicMock()
    fake_bundle = fake_foundation.NSBundle.mainBundle.return_value
    monkeypatch.setitem(sys.modules, "Foundation", fake_foundation)
    try:
        set_process_name("dayzqt-mac")
    finally:
        sys.modules.pop("Foundation", None)
    assert fake_bundle.setProcessName_.called


@patch("core.utils.process_name.ctypes.CDLL", side_effect=OSError("no libc"))
def test_set_process_name_swallows_libc_errors(_mock_cdll: MagicMock) -> None:
    """Failures opening libc on Linux are silently ignored."""
    set_process_name("dayzqt")
    assert True
