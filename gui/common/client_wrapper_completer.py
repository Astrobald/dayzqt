"""Autocompletion for the "Steam Client Wrapper" settings field.

The field grammar is ``VAR=value … [command …]``: leading ``KEY=VALUE`` tokens
are environment assignments applied to the Steam client process, and the first
token that is not an assignment starts the wrapper command — exactly as
``SteamIntegrationService._parse_client_wrapper`` interprets it. This module
offers candidates that follow the same grammar.
"""

from __future__ import annotations

from PyQt6.QtCore import QStringListModel, Qt
from PyQt6.QtWidgets import QCompleter, QLineEdit

from core.constants.env_vars import (
    KNOWN_VALUE_SUGGESTIONS,
    STEAM_CLIENT_WRAPPER_COMMANDS,
    STEAM_CLIENT_WRAPPER_ENV_VARS,
)

# Offered while no command token has been typed yet: variable names and wrapper
# commands together, since ``MANGOHUD`` and ``mangohud`` are legitimately
# ambiguous in this field.
_ASSIGNMENT_CANDIDATES: tuple[str, ...] = (
    *STEAM_CLIENT_WRAPPER_ENV_VARS,
    *STEAM_CLIENT_WRAPPER_COMMANDS,
)


def _is_assignment(token: str) -> bool:
    """Return True for a ``KEY=VALUE`` token whose key is a valid identifier.

    Mirrors the predicate used by
    :meth:`SteamIntegrationService._parse_client_wrapper`.
    """
    key, separator, _ = token.partition("=")
    return bool(separator) and key.isidentifier()


def _matching(candidates: tuple[str, ...], prefix: str) -> list[str]:
    """Return the ``candidates`` starting with ``prefix``, case-insensitively."""
    lowered = prefix.lower()
    return [
        candidate for candidate in candidates if candidate.lower().startswith(lowered)
    ]


def compute_wrapper_completions(text: str, cursor: int | None = None) -> list[str]:
    """Return full-line completion candidates for the token under the cursor.

    Args:
        text: Current content of the "Steam Client Wrapper" field.
        cursor: Cursor position, defaulting to the end of ``text``. Candidates
            are only produced when the cursor is at the end, so accepting a
            suggestion never discards text typed after it.

    Returns:
        Full replacement strings for the field (leading text preserved). Empty
        when nothing should be suggested.

    """
    position = len(text) if cursor is None else cursor
    if position != len(text):
        return []

    head_text = text[:position]
    if not head_text.strip():
        return []

    tokens = head_text.split()
    if head_text[-1].isspace():
        current = ""
        head = head_text
        preceding = tokens
    else:
        current = tokens[-1]
        preceding = tokens[:-1]
        head = head_text[: len(head_text) - len(current)]

    # Once a non-assignment token has been typed, the command part has started
    # and no variable or value suggestion applies any more.
    if any(not _is_assignment(token) for token in preceding):
        return []

    if "=" in current:
        name, _, value = current.partition("=")
        if not name.isidentifier():
            return []
        # Values replace only the part typed after ``=``.
        base = f"{head}{name}="
        suggestions = _matching(KNOWN_VALUE_SUGGESTIONS.get(name.upper(), ()), value)
    else:
        base = head
        suggestions = _matching(_ASSIGNMENT_CANDIDATES, current)
    return [f"{base}{suggestion}" for suggestion in suggestions]


class ClientWrapperCompleter(QCompleter):
    """Autocompletion attached to a "Steam Client Wrapper" line edit."""

    def __init__(self, line_edit: QLineEdit) -> None:
        """Attach the completer to ``line_edit`` and activate it.

        Args:
            line_edit: Field to complete; it becomes the completer's widget.

        """
        super().__init__(line_edit)
        self._line_edit = line_edit
        self._completion_model = QStringListModel([], self)
        self.setModel(self._completion_model)
        self.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        line_edit.textChanged.connect(self.refresh)
        line_edit.setCompleter(self)
        self.refresh()

    def refresh(self) -> None:
        """Recompute the candidates from the current field content."""
        text = self._line_edit.text()
        self._completion_model.setStringList(compute_wrapper_completions(text))
        self.setCompletionPrefix(text)
