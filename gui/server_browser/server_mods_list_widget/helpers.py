"""Helpers for ServerModsListWidget.

This module contains standalone utilities used by the mod list widget,
notably file size formatting and small pure helpers.
"""

import html
import re
from typing import Any

from PyQt6.QtCore import QDate, QDateTime, QLocale

from core.i18n import _

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_BBCODE_TAG_RE = re.compile(r"\[/?[a-zA-Z0-9*]+(?:=[^\]]*?)?\]")
_SEPARATOR_RE = re.compile(r"^[ \t]*[-=*_#~]{3,}[ \t]*$", re.MULTILINE)
_WHITESPACE_RE = re.compile(r"[^\S\n]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def format_file_size(size_bytes: Any) -> str:
    """Format file size in bytes to human readable format."""
    try:
        size_bytes = int(size_bytes)
    except (ValueError, TypeError):
        return "0 B"

    if size_bytes <= 0:
        return "0 B"

    size_names = ["B", "KB", "MB", "GB", "TB"]
    size_index = 0
    size_value = float(size_bytes)
    while size_value >= 1024 and size_index < len(size_names) - 1:
        size_value /= 1024
        size_index += 1

    return f"{size_value:.1f} {size_names[size_index]}"


def format_time_updated(time_updated: Any) -> str:
    """Format a Workshop update timestamp to a localized date string."""
    try:
        time_updated_int = int(time_updated)
    except (ValueError, TypeError):
        return _("Unknown")

    if time_updated_int <= 0:
        return _("Unknown")

    try:
        date: QDate = QDateTime.fromSecsSinceEpoch(time_updated_int).date()
    except OverflowError:
        return _("Unknown")
    if not date.isValid():
        return _("Unknown")

    return QLocale().toString(date, QLocale.FormatType.ShortFormat)


def clean_mod_description(raw: str) -> str:
    """Clean a Steam Workshop mod description for tooltip display.

    Strips BBCode tags (with or without attributes), decodes HTML entities,
    removes unicode control characters, collapses horizontal whitespace,
    replaces separator lines with an em-dash, and collapses runs of blank
    lines to a single blank line.
    """
    cleaned = _CONTROL_CHAR_RE.sub("", raw)
    cleaned = _BBCODE_TAG_RE.sub("", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned)
    cleaned = _SEPARATOR_RE.sub("—", cleaned)
    cleaned = "\n".join(line.strip() for line in cleaned.splitlines())
    cleaned = _BLANK_LINES_RE.sub("\n\n", cleaned)
    return cleaned.strip()
