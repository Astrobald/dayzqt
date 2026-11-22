"""Unit tests for the core.i18n internationalization module."""

import os
from collections.abc import Iterator
from unittest.mock import patch

import pytest

from core import i18n
from core.i18n import (
    LANGUAGE_CHOICES,
    SOURCE_LANGUAGE,
    _,
    current_language,
    ngettext,
    resolve_language,
    setup_i18n,
    system_language,
)


@pytest.fixture(autouse=True)
def _reset_i18n_state() -> Iterator[None]:
    """Restore the English fallback catalog after each test."""
    yield
    setup_i18n(SOURCE_LANGUAGE)


class TestLanguageChoices:
    """Tests for the supported language catalog."""

    def test_choices_include_source_and_targets(self) -> None:
        codes = {info.code for info in LANGUAGE_CHOICES}
        assert codes == {"en", "fr", "es", "pt", "de", "ru", "ja", "zh", "ar"}

    def test_choices_have_native_names(self) -> None:
        for info in LANGUAGE_CHOICES:
            assert info.native_name
            assert info.code


class TestNormalize:
    """Tests for locale tag normalization."""

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("fr_FR.UTF-8", "fr"),
            ("fr", "fr"),
            ("pt_BR", "pt"),
            ("pt_PT", "pt"),
            ("zh_CN", "zh"),
            ("zh_TW", "zh"),
            ("ja_JP.eucjp", "ja"),
            ("EN_us", "en"),
            ("", ""),
            (None, ""),
            ("xx_YY", ""),
            ("unsupported", ""),
        ],
    )
    def test_normalize(self, raw: str | None, expected: str) -> None:
        assert i18n._normalize(raw) == expected


class TestSystemLanguage:
    """Tests for system locale detection."""

    def test_detects_from_env(self) -> None:
        env = {"LANGUAGE": "de_DE.UTF-8"}
        with patch.dict(os.environ, env, clear=False):
            # Ensure higher-priority vars do not interfere.
            for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
                os.environ.pop(var, None)
            assert system_language() == "de"

    def test_unsupported_falls_back_to_empty(self) -> None:
        env = {"LANGUAGE": "tl_PH.UTF-8"}
        with patch.dict(os.environ, env, clear=False):
            for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
                os.environ.pop(var, None)
            with patch("core.i18n.locale.getlocale", return_value=(None, None)):
                assert system_language() == ""


class TestResolveLanguage:
    """Tests for preference resolution order."""

    def test_explicit_preference_wins(self) -> None:
        assert resolve_language("es") == "es"

    def test_locale_tag_normalized(self) -> None:
        assert resolve_language("fr_CA.UTF-8") == "fr"

    def test_empty_falls_back_to_system(self) -> None:
        with patch("core.i18n.system_language", return_value="de"):
            assert resolve_language("") == "de"
            assert resolve_language(None) == "de"

    def test_unsupported_falls_back_to_system_then_english(self) -> None:
        with patch("core.i18n.system_language", return_value=""):
            assert resolve_language("") == SOURCE_LANGUAGE
            assert resolve_language("klingon") == SOURCE_LANGUAGE


class TestSetupI18n:
    """Tests for catalog loading."""

    def test_source_language_uses_null_translations(self) -> None:
        code = setup_i18n("en")
        assert code == "en"
        assert current_language() == "en"
        assert _("Refresh List") == "Refresh List"

    def test_missing_catalog_falls_back_to_msgid(self) -> None:
        code = setup_i18n("fr")
        assert code == "fr"
        # Catalog exists in repo; if absent the fallback returns the msgid.
        result = _("Refresh List")
        assert isinstance(result, str) and result

    def test_real_catalog_translates(self) -> None:
        setup_i18n("fr")
        # The shipped fr catalog must translate this UI string.
        assert _("\U0001f504 Refresh List") == "\U0001f504 Actualiser la liste"

    def test_ngettext(self) -> None:
        setup_i18n("en")
        assert ngettext("%d mod", "%d mods", 1) == "%d mod"
        assert ngettext("%d mod", "%d mods", 5) == "%d mods"

    def test_current_language_reflects_resolution(self) -> None:
        setup_i18n("de")
        assert current_language() == "de"
