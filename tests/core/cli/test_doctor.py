"""Tests for the ``doctor`` CLI command."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

import core.cli.main as cli_main
from core.cli.commands import doctor as doctor_mod
from core.cli.main import main
from core.types.ownership_status import OwnershipStatus


def _ctx(services: dict[str, Any]) -> MagicMock:
    ctx = MagicMock()
    ctx.get_service_names.return_value = list(services)
    ctx.get.side_effect = lambda name: services.get(name)
    return ctx


def _make_finder(**returns: Any) -> MagicMock:
    finder = MagicMock()
    for method, value in returns.items():
        getattr(finder, method).return_value = value
    return finder


def test_check_steam_executable_found() -> None:
    finder = _make_finder(find_steam_executable="/usr/bin/steam")
    result = doctor_mod._check_steam_executable(
        _ctx({"steam_executable_finder": finder})
    )
    assert result["ok"] is True
    assert "/usr/bin/steam" in result["message"]


def test_check_steam_executable_not_found() -> None:
    finder = _make_finder(find_steam_executable=None)
    result = doctor_mod._check_steam_executable(
        _ctx({"steam_executable_finder": finder})
    )
    assert result["ok"] is False
    assert "not found" in result["message"]


def test_check_steam_running_true() -> None:
    finder = _make_finder(is_steam_running=True)
    result = doctor_mod._check_steam_running(_ctx({"steam_executable_finder": finder}))
    assert result["ok"] is True
    assert "running" in result["message"]


def test_check_steam_running_false() -> None:
    finder = _make_finder(is_steam_running=False)
    result = doctor_mod._check_steam_running(_ctx({"steam_executable_finder": finder}))
    assert result["ok"] is False
    assert "not running" in result["message"]


def test_check_steam_path_found() -> None:
    from pathlib import Path

    steam = MagicMock()
    steam.find_steam_path.return_value = Path("/home/user/.steam")
    result = doctor_mod._check_steam_path(_ctx({"steam_integration_service": steam}))
    assert result["ok"] is True
    assert "/home/user/.steam" in result["message"]


def test_check_steam_path_not_found() -> None:
    steam = MagicMock()
    steam.find_steam_path.return_value = None
    result = doctor_mod._check_steam_path(_ctx({"steam_integration_service": steam}))
    assert result["ok"] is False
    assert "not found" in result["message"]


def test_check_steam_libraries() -> None:
    steam = MagicMock()
    steam.get_steam_library_paths.return_value = ["/lib1", "/lib2"]
    result = doctor_mod._check_steam_libraries(
        _ctx({"steam_integration_service": steam})
    )
    assert result["ok"] is True
    assert "2 library folder(s)" in result["message"]


def test_check_dayz_path_found() -> None:
    from pathlib import Path

    steam = MagicMock()
    steam.get_steam_library_paths.return_value = ["/lib1"]
    steam.find_dayz_game_path.return_value = Path("/lib1/steamapps/common/DayZ")
    result = doctor_mod._check_dayz_path(_ctx({"steam_integration_service": steam}))
    assert result["ok"] is True
    assert "DayZ" in result["message"]


def test_check_dayz_path_not_found() -> None:
    steam = MagicMock()
    steam.get_steam_library_paths.return_value = ["/lib1"]
    steam.find_dayz_game_path.return_value = None
    result = doctor_mod._check_dayz_path(_ctx({"steam_integration_service": steam}))
    assert result["ok"] is False
    assert "not found" in result["message"]


def test_check_dayz_prerequisites_valid() -> None:
    steam = MagicMock()
    steam.get_steam_library_paths.return_value = ["/lib1"]
    steam.find_dayz_game_path.return_value = "/lib1/DayZ"
    steam.validate_dayz_prerequisites.return_value = {"valid": True}
    result = doctor_mod._check_dayz_prerequisites(
        _ctx({"steam_integration_service": steam})
    )
    assert result["ok"] is True


def test_check_dayz_prerequisites_invalid() -> None:
    steam = MagicMock()
    steam.get_steam_library_paths.return_value = ["/lib1"]
    steam.find_dayz_game_path.return_value = "/lib1/DayZ"
    steam.validate_dayz_prerequisites.return_value = {
        "valid": False,
        "errors": ["missing file"],
    }
    result = doctor_mod._check_dayz_prerequisites(
        _ctx({"steam_integration_service": steam})
    )
    assert result["ok"] is False
    assert "missing file" in result["message"]


def test_check_dayz_owned() -> None:
    prefs = MagicMock()
    prefs.get.return_value = "76561197960287930"
    verifier = MagicMock()
    verifier.verify_dayz_ownership.return_value = OwnershipStatus.OWNED
    services = {"preferences_controller": prefs, "steam_ownership_verifier": verifier}
    result = doctor_mod._check_dayz_owned(_ctx(services))
    assert result["ok"] is True
    assert "owned" in result["message"].lower()


def test_check_dayz_owned_not_owned() -> None:
    prefs = MagicMock()
    prefs.get.return_value = "76561197960287930"
    verifier = MagicMock()
    verifier.verify_dayz_ownership.return_value = OwnershipStatus.NOT_OWNED
    services = {"preferences_controller": prefs, "steam_ownership_verifier": verifier}
    result = doctor_mod._check_dayz_owned(_ctx(services))
    assert result["ok"] is False


def test_check_dayz_owned_no_steam_id() -> None:
    prefs = MagicMock()
    prefs.get.return_value = ""
    verifier = MagicMock()
    services = {"preferences_controller": prefs, "steam_ownership_verifier": verifier}
    result = doctor_mod._check_dayz_owned(_ctx(services))
    assert result.get("skip") is True


def test_check_steam_api_key_configured() -> None:
    prefs = MagicMock()
    prefs.get.return_value = "ABC123"
    result = doctor_mod._check_steam_api_key(_ctx({"preferences_controller": prefs}))
    assert result["ok"] is True


def test_check_steam_api_key_not_configured() -> None:
    prefs = MagicMock()
    prefs.get.return_value = ""
    result = doctor_mod._check_steam_api_key(_ctx({"preferences_controller": prefs}))
    assert result["ok"] is False


def test_check_servers_cache() -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = [[{"id": "1"}, {"id": "2"}]]
    result = doctor_mod._check_servers_cache(_ctx({"server_source": source}))
    assert result["ok"] is True
    assert "servers" in result["message"]


def test_check_servers_cache_empty() -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = [[]]
    result = doctor_mod._check_servers_cache(_ctx({"server_source": source}))
    assert result["ok"] is False
    assert "no servers" in result["message"]


def test_check_mods_installed() -> None:
    facade = MagicMock()
    facade.get_installed_mods.return_value = {"mod1", "mod2"}
    result = doctor_mod._check_mods_installed(_ctx({"mod_management_facade": facade}))
    assert result["ok"] is True
    assert "2 mod(s)" in result["message"]


def test_check_config_file_present() -> None:
    prefs = MagicMock()
    prefs.get_config.return_value = {"key": "value"}
    result = doctor_mod._check_config_file(_ctx({"preferences_controller": prefs}))
    assert result["ok"] is True


def test_check_config_file_empty() -> None:
    prefs = MagicMock()
    prefs.get_config.return_value = {}
    result = doctor_mod._check_config_file(_ctx({"preferences_controller": prefs}))
    assert result["ok"] is False


def test_check_steam_executable_not_found_has_fix() -> None:
    finder = _make_finder(find_steam_executable=None)
    result = doctor_mod._check_steam_executable(
        _ctx({"steam_executable_finder": finder})
    )
    assert result["ok"] is False
    assert "fix" in result
    assert "Install Steam" in result["fix"]


def test_check_steam_api_key_not_configured_has_fix() -> None:
    prefs = MagicMock()
    prefs.get.return_value = ""
    result = doctor_mod._check_steam_api_key(_ctx({"preferences_controller": prefs}))
    assert result["ok"] is False
    assert result["fix"] == "Add a Steam Web API key in Settings > API"


def test_check_servers_cache_empty_has_fix() -> None:
    source = MagicMock()
    source.get_servers_paginated.return_value = [[]]
    result = doctor_mod._check_servers_cache(_ctx({"server_source": source}))
    assert result["ok"] is False
    assert result["fix"] == "Refresh the server list in the Server Browser"


def test_check_dayz_owned_not_owned_has_fix() -> None:
    prefs = MagicMock()
    prefs.get.return_value = "76561197960287930"
    verifier = MagicMock()
    verifier.verify_dayz_ownership.return_value = OwnershipStatus.NOT_OWNED
    services = {"preferences_controller": prefs, "steam_ownership_verifier": verifier}
    result = doctor_mod._check_dayz_owned(_ctx(services))
    assert result["ok"] is False
    assert result["fix"] == "Purchase DayZ on Steam"


def test_check_dayz_owned_no_steam_id_has_fix() -> None:
    prefs = MagicMock()
    prefs.get.return_value = ""
    verifier = MagicMock()
    services = {"preferences_controller": prefs, "steam_ownership_verifier": verifier}
    result = doctor_mod._check_dayz_owned(_ctx(services))
    assert result.get("skip") is True
    assert result["fix"] == "Set your Steam ID in Settings > Account"


def test_check_ok_has_no_fix() -> None:
    finder = _make_finder(find_steam_executable="/usr/bin/steam")
    result = doctor_mod._check_steam_executable(
        _ctx({"steam_executable_finder": finder})
    )
    assert result["ok"] is True
    assert "fix" not in result


def test_doctor_json_output_includes_fix(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    prefs = MagicMock()
    prefs.get.return_value = ""
    prefs.get_config.return_value = {}
    steam = MagicMock()
    steam.find_steam_executable.return_value = None
    steam.is_steam_running.return_value = False
    steam.find_steam_path.return_value = None
    steam.get_steam_library_paths.return_value = []
    steam.find_dayz_game_path.return_value = None
    steam.validate_dayz_prerequisites.return_value = {"valid": False}
    verifier = MagicMock()
    verifier.verify_dayz_ownership.return_value = "NOT_OWNED"
    source = MagicMock()
    source.get_servers_paginated.return_value = [[]]
    facade = MagicMock()
    facade.get_installed_mods.return_value = set()

    services = {
        "preferences_controller": prefs,
        "steam_executable_finder": steam,
        "steam_integration_service": steam,
        "steam_ownership_verifier": verifier,
        "server_source": source,
        "mod_management_facade": facade,
    }
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _ctx(services))

    assert main(["doctor", "--format", "json"]) == 1
    out = capsys.readouterr().out
    import json

    data = json.loads(out)
    assert isinstance(data, list)
    steam_exe = next(item for item in data if item["name"] == "steam_executable")
    assert steam_exe["ok"] is False
    assert (
        steam_exe["fix"]
        == "Install Steam or configure the Steam executable path in Settings"
    )


def test_doctor_table_output_includes_fix(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    prefs = MagicMock()
    prefs.get.return_value = ""
    prefs.get_config.return_value = {}
    steam = MagicMock()
    steam.find_steam_executable.return_value = None
    steam.is_steam_running.return_value = False
    steam.find_steam_path.return_value = None
    steam.get_steam_library_paths.return_value = []
    steam.find_dayz_game_path.return_value = None
    steam.validate_dayz_prerequisites.return_value = {"valid": False}
    verifier = MagicMock()
    verifier.verify_dayz_ownership.return_value = "NOT_OWNED"
    source = MagicMock()
    source.get_servers_paginated.return_value = [[]]
    facade = MagicMock()
    facade.get_installed_mods.return_value = set()

    services = {
        "preferences_controller": prefs,
        "steam_executable_finder": steam,
        "steam_integration_service": steam,
        "steam_ownership_verifier": verifier,
        "server_source": source,
        "mod_management_facade": facade,
    }
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _ctx(services))

    assert main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "steam_executable" in out
    assert "Install Steam or configure" in out


def test_doctor_table_row_without_fix_shows_empty(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    _patch_checks(
        monkeypatch,
        [{"ok": True, "message": "fine"}],
    )
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _ctx({}))

    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "fine" in out


def test_doctor_json_output(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    prefs = MagicMock()
    prefs.get.return_value = ""
    prefs.get_config.return_value = {}
    steam = MagicMock()
    steam.find_steam_executable.return_value = None
    steam.is_steam_running.return_value = False
    steam.find_steam_path.return_value = None
    steam.get_steam_library_paths.return_value = []
    steam.find_dayz_game_path.return_value = None
    steam.validate_dayz_prerequisites.return_value = {"valid": False}
    verifier = MagicMock()
    verifier.verify_dayz_ownership.return_value = "NOT_OWNED"
    source = MagicMock()
    source.get_servers_paginated.return_value = [[]]
    facade = MagicMock()
    facade.get_installed_mods.return_value = set()

    services = {
        "preferences_controller": prefs,
        "steam_executable_finder": steam,
        "steam_integration_service": steam,
        "steam_ownership_verifier": verifier,
        "server_source": source,
        "mod_management_facade": facade,
    }
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _ctx(services))

    assert main(["doctor", "--format", "json"]) == 1
    out = capsys.readouterr().out
    import json

    data = json.loads(out)
    assert isinstance(data, list)
    names = {item["name"] for item in data}
    assert "steam_executable" in names
    assert "dayz_path" in names


def test_doctor_table_output(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    prefs = MagicMock()
    prefs.get.return_value = ""
    prefs.get_config.return_value = {}
    steam = MagicMock()
    steam.find_steam_executable.return_value = None
    steam.is_steam_running.return_value = False
    steam.find_steam_path.return_value = None
    steam.get_steam_library_paths.return_value = []
    steam.find_dayz_game_path.return_value = None
    steam.validate_dayz_prerequisites.return_value = {"valid": False}
    verifier = MagicMock()
    verifier.verify_dayz_ownership.return_value = "NOT_OWNED"
    source = MagicMock()
    source.get_servers_paginated.return_value = [[]]
    facade = MagicMock()
    facade.get_installed_mods.return_value = set()

    services = {
        "preferences_controller": prefs,
        "steam_executable_finder": steam,
        "steam_integration_service": steam,
        "steam_ownership_verifier": verifier,
        "server_source": source,
        "mod_management_facade": facade,
    }
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _ctx(services))

    assert main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "steam_executable" in out
    assert "dayz_path" in out


def _patch_checks(
    monkeypatch: pytest.MonkeyPatch, results: list[dict[str, Any]]
) -> None:
    """Replace ``_CHECKS`` with stubs returning ``results`` in order."""
    stubs = []
    for result in results:

        def _stub(_ctx: Any, _result: dict[str, Any] = result) -> dict[str, Any]:
            return dict(_result)

        stubs.append(_stub)
    monkeypatch.setattr(doctor_mod, "_CHECKS", stubs)


def test_doctor_exit_code_all_ok(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    _patch_checks(monkeypatch, [{"ok": True, "message": "fine"}])
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _ctx({}))

    assert main(["doctor"]) == 0


def test_doctor_exit_code_skip_only_is_neutral(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    _patch_checks(monkeypatch, [{"skip": True, "message": "not applicable"}])
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _ctx({}))

    assert main(["doctor"]) == 0


def test_doctor_exit_code_failed_check(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    _patch_checks(
        monkeypatch,
        [
            {"ok": True, "message": "fine"},
            {"ok": False, "message": "broken"},
            {"skip": True, "message": "n/a"},
        ],
    )
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: _ctx({}))

    assert main(["doctor", "--format", "json"]) == 1
