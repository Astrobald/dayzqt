"""Tests for the ``mods`` CLI command."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

import core.cli.main as cli_main
from core.cli.commands import mods as mods_mod
from core.cli.main import main


def _ctx(services: dict[str, Any]) -> MagicMock:
    ctx = MagicMock()
    ctx.get_service_names.return_value = list(services)
    ctx.get.side_effect = lambda name: services[name]
    return ctx


@pytest.fixture()
def facade(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    fake = MagicMock()
    monkeypatch.setattr(mods_mod, "run_async", lambda factory: factory())
    return fake


def test_mods_list(
    monkeypatch: pytest.MonkeyPatch, facade: MagicMock, capsys: Any
) -> None:
    facade.get_installed_mods.return_value = {"2", "1"}
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"mod_management_facade": facade})
    )

    assert main(["mods", "list"]) == 0
    assert "1" in capsys.readouterr().out


def test_mods_subscribe(
    monkeypatch: pytest.MonkeyPatch, facade: MagicMock, capsys: Any
) -> None:
    facade.subscribe_to_mod.return_value = True
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"mod_management_facade": facade})
    )

    assert main(["mods", "subscribe", "123"]) == 0
    facade.subscribe_to_mod.assert_called_once()
    call = facade.subscribe_to_mod.call_args
    assert call.args == ("123",)
    assert callable(call.kwargs["progress_callback"])


def test_mods_subscribe_progress_callback_renders(
    monkeypatch: pytest.MonkeyPatch, facade: MagicMock, capsys: Any
) -> None:
    from core.types.mod_progress import ModDownloadPhase, ModProgress

    def fake_subscribe(mod_id: str, progress_callback: Any = None) -> bool:
        assert progress_callback is not None
        progress_callback(
            ModProgress(
                mod_id=mod_id,
                phase=ModDownloadPhase.DOWNLOADING,
                percent=42,
                downloaded=500 * 1024 * 1024,
                total=1024 * 1024 * 1024,
            )
        )
        return True

    facade.subscribe_to_mod.side_effect = fake_subscribe
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"mod_management_facade": facade})
    )

    assert main(["mods", "subscribe", "123"]) == 0
    out = capsys.readouterr().out
    assert "42%" in out
    assert "500.0 MiB" in out


def test_mods_list_uses_title(
    monkeypatch: pytest.MonkeyPatch, facade: MagicMock, capsys: Any
) -> None:
    facade.get_installed_mods.return_value = {"1"}
    facade.get_mod_details.return_value = {"1": {"title": "Community Mod"}}
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"mod_management_facade": facade})
    )

    assert main(["mods", "list"]) == 0
    assert "1\tCommunity Mod" in capsys.readouterr().out


def test_mods_info_missing_exits_1(
    monkeypatch: pytest.MonkeyPatch, facade: MagicMock, capsys: Any
) -> None:
    facade.get_mod_details.return_value = {}
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"mod_management_facade": facade})
    )

    assert main(["mods", "info", "999"]) == 1


def test_mods_unsubscribe_sync(
    monkeypatch: pytest.MonkeyPatch, facade: MagicMock, capsys: Any
) -> None:
    facade.unsubscribe_from_mods.return_value = True
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"mod_management_facade": facade})
    )

    assert main(["mods", "unsubscribe", "1", "2"]) == 0
    facade.unsubscribe_from_mods.assert_called_once()
    assert facade.unsubscribe_from_mods.call_args.args[0] == ["1", "2"]


def test_mods_list_json(
    monkeypatch: pytest.MonkeyPatch, facade: MagicMock, capsys: Any
) -> None:
    import json

    from core.cli import render

    facade.get_installed_mods.return_value = {"1"}
    facade.get_mod_details.return_value = {"1": {"title": "Community Mod"}}
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"mod_management_facade": facade})
    )
    try:
        assert main(["--json", "mods", "list"]) == 0
        assert json.loads(capsys.readouterr().out) == [
            {"id": "1", "name": "Community Mod"}
        ]
    finally:
        render.set_json(False)


def test_mods_deps_excludes_requested_mod(
    monkeypatch: pytest.MonkeyPatch, facade: MagicMock, capsys: Any
) -> None:
    resolver = MagicMock()
    resolver.get_mod_dependencies.return_value = {"123", "456"}
    monkeypatch.setattr(
        cli_main,
        "create_cli_context",
        lambda: _ctx(
            {"mod_dependency_resolver": resolver, "mod_management_facade": facade}
        ),
    )

    assert main(["mods", "deps", "123"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == ["456"]


def test_mods_update_failure_sentinel_exits_1(
    monkeypatch: pytest.MonkeyPatch, facade: MagicMock, capsys: Any
) -> None:
    facade.update_all_required_mods.return_value = (-1, 0)
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"mod_management_facade": facade})
    )

    assert main(["mods", "update"]) == 1


def test_mods_update(
    monkeypatch: pytest.MonkeyPatch, facade: MagicMock, capsys: Any
) -> None:
    facade.update_all_required_mods.return_value = (2, 0)
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"mod_management_facade": facade})
    )

    assert main(["mods", "update"]) == 0
    assert "updated=2" in capsys.readouterr().out


def test_mods_list_details_failure_lists_ids(
    monkeypatch: pytest.MonkeyPatch, facade: MagicMock, capsys: Any
) -> None:
    facade.get_installed_mods.return_value = {"1"}
    facade.get_mod_details.side_effect = OSError("api down")
    monkeypatch.setattr(
        cli_main, "create_cli_context", lambda: _ctx({"mod_management_facade": facade})
    )

    assert main(["mods", "list"]) == 0
    assert "1\t1" in capsys.readouterr().out
