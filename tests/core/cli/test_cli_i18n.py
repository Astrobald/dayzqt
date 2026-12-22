"""Tests for the CLI i18n wiring (setup_i18n before parser construction)."""

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from core.cli import main as cli_main
from core.config.app_config import AppConfig


def test_stored_language_preference_reads_config(
    monkeypatch: Any, tmp_path: Path
) -> None:
    config = tmp_path / "config.json"
    config.write_text('{"LANGUAGE": "fr"}', encoding="utf-8")

    class _Config:
        @classmethod
        def get_config_path(cls) -> Path:
            return config

    monkeypatch.setattr(AppConfig, "get_config_path", _Config.get_config_path)
    assert cli_main._stored_language_preference() == "fr"


def test_stored_language_preference_accepts_lowercase_key(
    monkeypatch: Any, tmp_path: Path
) -> None:
    config = tmp_path / "config.json"
    config.write_text('{"language": "de"}', encoding="utf-8")

    class _Config:
        @classmethod
        def get_config_path(cls) -> Path:
            return config

    monkeypatch.setattr(AppConfig, "get_config_path", _Config.get_config_path)
    assert cli_main._stored_language_preference() == "de"


def test_cli_loads_language_from_stored_preference(
    monkeypatch: Any,
    capsys: Any,
    tmp_path: Path,
) -> None:
    prefs = MagicMock()
    prefs.unset.return_value = False
    ctx = MagicMock()
    ctx.get.return_value = prefs
    monkeypatch.setattr(cli_main, "create_cli_context", lambda: ctx)
    monkeypatch.setattr(cli_main, "_stored_language_preference", lambda: "fr")

    assert cli_main.main(["config", "unset", "KEY"]) == 1
    assert "n'est pas défini" in capsys.readouterr().err
