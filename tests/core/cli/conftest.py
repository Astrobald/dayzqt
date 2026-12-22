"""Fixtures for CLI tests.

The CLI resolves the UI language from the stored preference (or the
system locale when absent); these tests assert English output, so the
config store is pinned to an English preference and system language
detection is neutralized.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from core.config.app_config import AppConfig


class _FakeConfig:
    """Stub replacing AppConfig.get_config_path."""

    _path: Path

    @classmethod
    def get_config_path(cls) -> Path:
        return cls._path


@pytest.fixture(autouse=True)
def _force_english_cli(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: Any,
) -> Iterator[None]:
    config = tmp_path_factory.mktemp("cli-cfg") / "config.json"
    config.write_text('{"LANGUAGE": "en"}', encoding="utf-8")
    _FakeConfig._path = config
    monkeypatch.setattr(AppConfig, "get_config_path", _FakeConfig.get_config_path)
    monkeypatch.setattr("core.i18n.system_language", lambda: "")
    yield
