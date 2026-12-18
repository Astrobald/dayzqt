"""Pre-launch summary of the selected server's mods.

This module provides pure computation of a pre-launch summary showing
mods that are up-to-date, need updating, need downloading, or are
non-installable, plus a total download size estimate with a
large-volume warning.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from core.i18n import _, ngettext
from core.types.mod_status import ModStatus
from core.utils.mod_id_rules import is_ascii_digit_mod_id

if TYPE_CHECKING:
    from core.interfaces.mod_interfaces import IModMetadataProvider

# Threshold above which a "large volume" warning is shown (1 GiB).
LARGE_DOWNLOAD_VOLUME_BYTES: int = 1024 * 1024 * 1024


def format_download_size(size_bytes: int) -> str:
    """Format a byte count as a human-readable download size."""
    size_value = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size_value < 1024.0:
            return f"{size_value:.1f} {unit}"
        size_value /= 1024.0
    return f"{size_value:.1f} PB"


@dataclass(frozen=True)
class RequiredModsSummary:
    """Pre-launch summary of the selected server's mods."""

    up_to_date_count: int
    to_update_count: int
    to_download_count: int
    non_installable_count: int
    non_installable_ids: list[str]
    total_download_size_bytes: int
    download_size_human: str
    volume_warning: bool


def _is_workshop_id(mod_id: str) -> bool:
    """Return ``True`` when the ID can be resolved through the workshop."""
    return is_ascii_digit_mod_id(mod_id)


async def compute_server_mods_summary(
    mod_rows: list[dict[str, Any]],
    metadata_provider: IModMetadataProvider,
) -> RequiredModsSummary:
    """Compute a pre-launch summary from the displayed mod rows.

    Rows carry the resolved ``ModStatus`` of each mod, so counts match
    what the table shows for the selected server. Mod IDs that are not
    numeric workshop IDs (local mods) are classified as non-installable.

    Args:
        mod_rows: Display rows of the selected server's mods.
        metadata_provider: Source of mod metadata for size estimation.

    Returns:
        A RequiredModsSummary with counts and size estimates.
    """
    to_download_ids: list[str] = []
    to_update_ids: list[str] = []
    non_installable_ids: list[str] = []
    up_to_date_count = 0

    for mod in mod_rows:
        mod_id = str(mod.get("mod_id") or "")
        if not mod_id:
            continue
        status = mod.get("status")
        status_value = status.value if isinstance(status, ModStatus) else status
        if not _is_workshop_id(mod_id):
            non_installable_ids.append(mod_id)
        elif status_value == ModStatus.NOT_INSTALLED.value:
            to_download_ids.append(mod_id)
        elif status_value == ModStatus.NEEDS_UPDATE.value:
            to_update_ids.append(mod_id)
        else:
            up_to_date_count += 1

    # Workshop re-downloads the full item on update, so sizes of mods
    # needing an update count toward the download estimate too.
    size_ids = to_download_ids + to_update_ids
    total_size = 0
    if size_ids:
        mod_details = await metadata_provider.get_workshop_mod_details(size_ids)
        for mod_id in size_ids:
            details = mod_details.get(mod_id)
            if isinstance(details, dict):
                with contextlib.suppress(ValueError, TypeError):
                    total_size += int(details.get("file_size", 0) or 0)

    volume_warning = total_size >= LARGE_DOWNLOAD_VOLUME_BYTES
    download_size_human = format_download_size(total_size)

    return RequiredModsSummary(
        up_to_date_count=up_to_date_count,
        to_update_count=len(to_update_ids),
        to_download_count=len(to_download_ids),
        non_installable_count=len(non_installable_ids),
        non_installable_ids=sorted(non_installable_ids),
        total_download_size_bytes=total_size,
        download_size_human=download_size_human,
        volume_warning=volume_warning,
    )


def build_summary_message(summary: RequiredModsSummary) -> str:
    """Build a user-facing i18n message from the summary."""
    parts: list[str] = []
    if summary.up_to_date_count:
        parts.append(
            ngettext(
                "{count} mod up to date",
                "{count} mods up to date",
                summary.up_to_date_count,
            ).format(count=summary.up_to_date_count)
        )
    if summary.to_update_count:
        parts.append(
            ngettext(
                "{count} mod to update",
                "{count} mods to update",
                summary.to_update_count,
            ).format(count=summary.to_update_count)
        )
    if summary.to_download_count:
        parts.append(
            ngettext(
                "{count} mod to download",
                "{count} mods to download",
                summary.to_download_count,
            ).format(count=summary.to_download_count)
        )
    if summary.non_installable_count:
        parts.append(
            ngettext(
                "{count} mod non-installable",
                "{count} mods non-installable",
                summary.non_installable_count,
            ).format(count=summary.non_installable_count)
        )

    msg = " / ".join(parts)

    if summary.total_download_size_bytes > 0:
        msg += " \u2014 " + _("~{size} to download").format(
            size=summary.download_size_human
        )
    if summary.volume_warning:
        msg += " \u2014 " + _("\u26a0\ufe0f First join may be long (large volume)")
    return msg
