"""Tests for the Steam client wrapper autocompletion.

Covers the completion rules of ``compute_wrapper_completions`` and the
``ClientWrapperCompleter``/``QLineEdit`` integration, plus cross-checks that the
suggestions stay coherent with ``_parse_client_wrapper``.
"""

from __future__ import annotations

from PyQt6.QtCore import QStringListModel
from PyQt6.QtWidgets import QApplication, QLineEdit

from core.constants.env_vars import (
    STEAM_CLIENT_WRAPPER_COMMANDS,
    STEAM_CLIENT_WRAPPER_ENV_VARS,
)
from core.services.steam.steam_integration_service import SteamIntegrationService
from gui.common.client_wrapper_completer import (
    ClientWrapperCompleter,
    compute_wrapper_completions,
)


def test_completes_env_var_name_at_start() -> None:
    """A leading assignment token completes against variable names."""
    assert compute_wrapper_completions("SDL_AU") == ["SDL_AUDIODRIVER"]


def test_completes_second_token() -> None:
    """Any leading assignment token is completed, not just the first one."""
    assert compute_wrapper_completions("SDL_AUDIODRIVER=alsa QT_Q") == [
        "SDL_AUDIODRIVER=alsa QT_QPA_PLATFORM"
    ]


def test_no_completion_after_command() -> None:
    """Once the command part started, no variable is suggested."""
    assert compute_wrapper_completions("gamescope -e -- ") == []
    assert compute_wrapper_completions("mangohud ") == []
    assert compute_wrapper_completions("gamemoderun gamescope --") == []


def test_completes_wrapper_command_at_start() -> None:
    """Wrapper commands are suggested while the assignments have not ended."""
    assert compute_wrapper_completions("games") == ["gamescope"]
    assert compute_wrapper_completions("opti") == ["optirun"]
    assert compute_wrapper_completions("primus") == ["primusrun"]


def test_ambiguous_prefix_offers_variables_and_commands() -> None:
    """A lowercase prefix can match both families; both are offered."""
    assert compute_wrapper_completions("game") == [
        "GAMEMODE_AUTO_SUSPEND",
        "GAMEMODE_PRIORITY",
        "gamemoderun",
        "gamescope",
    ]
    ambiguous = compute_wrapper_completions("mangohud")
    assert "MANGOHUD" in ambiguous
    assert "mangohud" in ambiguous


def test_no_completion_for_invalid_identifier() -> None:
    """A token that is not a valid assignment starts the command part."""
    assert compute_wrapper_completions("1440p=1 ") == []
    assert compute_wrapper_completions("1440p=") == []


def test_values_only_after_valid_assignment() -> None:
    """Known values complete a ``NAME=`` token, and never leak past a command."""
    assert compute_wrapper_completions("SDL_AUDIODRIVER=") == [
        "SDL_AUDIODRIVER=alsa",
        "SDL_AUDIODRIVER=pulse",
        "SDL_AUDIODRIVER=pipewire",
    ]
    assert compute_wrapper_completions("LANG=C gamescope -e -- SDL_AUDIODRIVER=") == []


def test_values_filtered_by_prefix() -> None:
    """Value candidates are filtered with the text typed after ``=``."""
    assert compute_wrapper_completions("DXVK_HUD=f") == [
        "DXVK_HUD=fps",
        "DXVK_HUD=full",
        "DXVK_HUD=fps,memory,gpuload",
    ]


def test_no_value_suggestion_for_free_text_variable() -> None:
    """Variables without documented values offer no suggestion."""
    assert compute_wrapper_completions("MANGOHUD_OUTPUT=") == []


def test_no_completion_when_cursor_not_at_end() -> None:
    """Nothing is suggested mid-line, to avoid discarding trailing text."""
    assert compute_wrapper_completions("SDL_AUDIODRIVER=", cursor=3) == []


def test_empty_text_yields_no_completion() -> None:
    """An empty (or blank) field does not pop up the whole list."""
    assert compute_wrapper_completions("") == []
    assert compute_wrapper_completions("   ") == []


def test_all_suggestions_match_the_parser() -> None:
    """Every suggestion is interpreted the way it is advertised."""
    for name in STEAM_CLIENT_WRAPPER_ENV_VARS:
        overrides, command = SteamIntegrationService._parse_client_wrapper(f"{name}=1")
        assert overrides == {name: "1"}
        assert command == []
    for name in STEAM_CLIENT_WRAPPER_COMMANDS:
        overrides, command = SteamIntegrationService._parse_client_wrapper(name)
        assert overrides == {}
        assert command == [name]


def test_suggestions_sorted_and_unique() -> None:
    """Both collections stay sorted, duplicate-free and disjoint."""
    for collection in (STEAM_CLIENT_WRAPPER_ENV_VARS, STEAM_CLIENT_WRAPPER_COMMANDS):
        assert list(collection) == sorted(collection)
        assert len(collection) == len(set(collection))
    assert all(name.isidentifier() for name in STEAM_CLIENT_WRAPPER_ENV_VARS)
    assert not set(STEAM_CLIENT_WRAPPER_ENV_VARS) & set(STEAM_CLIENT_WRAPPER_COMMANDS)


def test_completer_attaches_to_line_edit(qapp: QApplication) -> None:
    """The completer installs itself and keeps its model in sync."""
    line_edit = QLineEdit()
    completer = ClientWrapperCompleter(line_edit)
    assert line_edit.completer() is completer

    line_edit.setText("SDL_AU")
    model = completer.model()
    assert isinstance(model, QStringListModel)
    assert model.stringList() == ["SDL_AUDIODRIVER"]

    line_edit.setText("gamescope -e -- ")
    assert model.stringList() == []


def test_completer_keeps_known_values(qapp: QApplication) -> None:
    """Known values are offered once a complete assignment is typed."""
    assert qapp is not None
    line_edit = QLineEdit()
    completer = ClientWrapperCompleter(line_edit)
    line_edit.setText("DXVK_HUD=")
    model = completer.model()
    assert isinstance(model, QStringListModel)
    assert "DXVK_HUD=fps" in model.stringList()
