"""Tests for core.utils.memory_utils."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import psutil
import pytest

from core.utils.memory_utils import get_process_rss_bytes


def test_returns_process_rss() -> None:
    process = MagicMock()
    process.memory_info.return_value.rss = 2048
    with patch("core.utils.memory_utils.psutil.Process", return_value=process):
        assert get_process_rss_bytes() == 2048


@pytest.mark.parametrize("error", [psutil.AccessDenied(), OSError("denied")])
def test_returns_none_when_process_unreadable(error: Exception) -> None:
    with patch("core.utils.memory_utils.psutil.Process", side_effect=error):
        assert get_process_rss_bytes() is None


def test_unexpected_error_propagates() -> None:
    with (
        patch(
            "core.utils.memory_utils.psutil.Process",
            side_effect=RuntimeError("boom"),
        ),
        pytest.raises(RuntimeError),
    ):
        get_process_rss_bytes()
