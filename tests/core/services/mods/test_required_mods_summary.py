"""Tests for the pre-launch mods summary."""

from __future__ import annotations

from typing import Any

import pytest

from core.services.mods.required_mods_summary import (
    LARGE_DOWNLOAD_VOLUME_BYTES,
    RequiredModsSummary,
    build_summary_message,
    compute_server_mods_summary,
)
from core.types.mod_status import ModStatus


@pytest.fixture
def dummy_provider() -> Any:
    """Mock metadata provider returning file_size per mod ID."""

    class _Provider:
        def __init__(self, details: dict[str, dict[str, Any]] | None = None):
            self._details = details or {}

        async def get_workshop_mod_details(self, mod_ids: list[str]) -> dict[str, Any]:
            return {mid: self._details.get(mid, {}) for mid in mod_ids}

    return _Provider()


def _row(mod_id: str, status: str) -> dict[str, Any]:
    return {"mod_id": mod_id, "status": status}


@pytest.mark.asyncio
async def test_compute_summary_counts_by_status(dummy_provider: Any) -> None:
    """Rows are bucketed by their displayed status."""
    rows = [
        _row("1", ModStatus.INSTALLED.value),
        _row("2", ModStatus.VERSION_WARNING.value),
        _row("3", ModStatus.UNKNOWN.value),
        _row("4", ModStatus.NEEDS_UPDATE.value),
        _row("5", ModStatus.NOT_INSTALLED.value),
    ]
    summary = await compute_server_mods_summary(rows, dummy_provider)
    assert summary.up_to_date_count == 3
    assert summary.to_update_count == 1
    assert summary.to_download_count == 1
    assert summary.non_installable_count == 0


@pytest.mark.asyncio
async def test_compute_summary_non_workshop_ids(dummy_provider: Any) -> None:
    """Non-numeric mod IDs are non-installable, not downloadable."""
    rows = [
        _row("LocalMod@mod.cpp", ModStatus.NOT_INSTALLED.value),
        _row("\u0669\u0669\u0669", ModStatus.NOT_INSTALLED.value),  # non-ASCII digits
        _row("123", ModStatus.INSTALLED.value),
    ]
    summary = await compute_server_mods_summary(rows, dummy_provider)
    assert summary.non_installable_count == 2
    assert set(summary.non_installable_ids) == {
        "LocalMod@mod.cpp",
        "\u0669\u0669\u0669",
    }
    assert summary.up_to_date_count == 1
    assert summary.to_download_count == 0


@pytest.mark.asyncio
async def test_compute_summary_size_includes_updates(dummy_provider: Any) -> None:
    """file_size of mods needing update counts toward the estimate."""
    dummy_provider._details = {
        "4": {"file_size": 1073741824},  # 1 GiB
        "5": {"file_size": 536870912},  # 512 MiB
    }
    rows = [
        _row("4", ModStatus.NEEDS_UPDATE.value),
        _row("5", ModStatus.NOT_INSTALLED.value),
    ]
    summary = await compute_server_mods_summary(rows, dummy_provider)
    assert summary.total_download_size_bytes == 1073741824 + 536870912
    assert summary.volume_warning is True
    assert summary.download_size_human != "0 B"


@pytest.mark.asyncio
async def test_compute_summary_volume_warning_requires_strictly_more_than_threshold(
    dummy_provider: Any,
) -> None:
    """Exactly the threshold does not trigger the volume warning."""
    dummy_provider._details = {"4": {"file_size": 1024 * 1024 * 1024}}
    rows = [_row("4", ModStatus.NOT_INSTALLED.value)]
    summary = await compute_server_mods_summary(rows, dummy_provider)
    assert summary.total_download_size_bytes == LARGE_DOWNLOAD_VOLUME_BYTES
    assert summary.volume_warning is False


@pytest.mark.asyncio
async def test_compute_summary_empty_rows(dummy_provider: Any) -> None:
    """No rows produce an empty summary."""
    summary = await compute_server_mods_summary([], dummy_provider)
    assert summary.up_to_date_count == 0
    assert summary.to_update_count == 0
    assert summary.to_download_count == 0
    assert summary.non_installable_count == 0
    assert summary.total_download_size_bytes == 0
    assert not summary.volume_warning


@pytest.mark.asyncio
async def test_compute_summary_enum_status(dummy_provider: Any) -> None:
    """ModStatus enum values are accepted as well as raw strings."""
    rows = [{"mod_id": "7", "status": ModStatus.NEEDS_UPDATE}]
    summary = await compute_server_mods_summary(rows, dummy_provider)
    assert summary.to_update_count == 1


def test_build_summary_message_only_nonzero_parts() -> None:
    """Zero-count categories are omitted from the message."""
    summary = RequiredModsSummary(
        up_to_date_count=63,
        to_update_count=4,
        to_download_count=0,
        non_installable_count=0,
        non_installable_ids=[],
        total_download_size_bytes=0,
        download_size_human="0 B",
        volume_warning=False,
    )
    msg = build_summary_message(summary)
    assert "63 mods up to date" in msg
    assert "4 mods to update" in msg
    assert "to download" not in msg.split("—")[0]
    assert "non-installable" not in msg


def test_build_summary_message_plural_forms() -> None:
    """ngettext picks singular for count=1, plural otherwise."""
    summary = RequiredModsSummary(
        up_to_date_count=1,
        to_update_count=0,
        to_download_count=2,
        non_installable_count=1,
        non_installable_ids=["x"],
        total_download_size_bytes=0,
        download_size_human="0 B",
        volume_warning=False,
    )
    msg = build_summary_message(summary)
    assert "1 mod up to date" in msg
    assert "2 mods to download" in msg
    assert "1 mod non-installable" in msg


def test_build_summary_message_with_size_and_warning() -> None:
    """Size suffix and volume warning are appended when applicable."""
    summary = RequiredModsSummary(
        up_to_date_count=0,
        to_update_count=1,
        to_download_count=0,
        non_installable_count=0,
        non_installable_ids=[],
        total_download_size_bytes=LARGE_DOWNLOAD_VOLUME_BYTES,
        download_size_human="1.0 GB",
        volume_warning=True,
    )
    msg = build_summary_message(summary)
    assert "1.0 GB" in msg
    assert "\u26a0\ufe0f First join may be long (large volume)" in msg


def test_build_summary_message_empty() -> None:
    """An all-zero summary produces an empty message."""
    summary = RequiredModsSummary(
        up_to_date_count=0,
        to_update_count=0,
        to_download_count=0,
        non_installable_count=0,
        non_installable_ids=[],
        total_download_size_bytes=0,
        download_size_human="0 B",
        volume_warning=False,
    )
    assert build_summary_message(summary) == ""
