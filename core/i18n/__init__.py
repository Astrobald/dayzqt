"""Internationalization (i18n) support for DayZQt.

This module provides gettext-based translation for the application UI.
Translations are loaded once at startup (no hot reload): the language is
resolved from the user preference, falling back to the system locale and
then to English. Source strings are English message ids.

Public API:
    setup_i18n: Load the translation catalog for the resolved language.
    _: Translate a message (gettext).
    ngettext: Translate a message with plural forms.
    current_language: Return the active language code.
    resolve_language: Resolve a preference value to a supported language code.
    system_language: Detect the system locale language.
    LANGUAGE_CHOICES: Supported languages for the settings UI.

Catalog layout::

    core/i18n/locales/<lang>/LC_MESSAGES/dayzqt.po   (sources)
    core/i18n/locales/<lang>/LC_MESSAGES/dayzqt.mo   (compiled)
"""

import gettext
import locale
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Final

# Language code used when no translation catalog is needed: message ids
# are already English.
SOURCE_LANGUAGE: Final[str] = "en"

# Preference value meaning "follow the system locale".
AUTO_LANGUAGE: Final[str] = ""


@dataclass(frozen=True)
class LanguageInfo:
    """Description of a supported UI language.

    Attributes:
        code: gettext catalog directory name (e.g. "fr").
        native_name: Language name in its own language, for the settings UI.
    """

    code: str
    native_name: str


# Supported target languages. English is the source language and needs no
# catalog, but is listed so the settings combo can offer it explicitly.
LANGUAGE_CHOICES: Final[tuple[LanguageInfo, ...]] = (
    LanguageInfo(SOURCE_LANGUAGE, "English"),
    LanguageInfo("fr", "Français"),
    LanguageInfo("es", "Español"),
    LanguageInfo("pt", "Português"),
    LanguageInfo("de", "Deutsch"),
    LanguageInfo("ru", "\u0420\u0443\u0441\u0441\u043a\u0438\u0439"),
    LanguageInfo("ja", "\u65e5\u672c\u8a9e"),
    LanguageInfo("zh", "\u4e2d\u6587"),
    LanguageInfo("ar", "\u0627\u0644\u0639\u0631\u0628\u064a\u0629"),
)

_SUPPORTED_CODES: Final[frozenset[str]] = frozenset(
    info.code for info in LANGUAGE_CHOICES
)

_LOCALES_DIR: Final[Path] = Path(__file__).parent / "locales"
_DOMAIN: Final[str] = "dayzqt"

_translation: gettext.NullTranslations = gettext.NullTranslations()
_language_code: str = SOURCE_LANGUAGE


def _normalize(code: str | None) -> str:
    """Reduce a locale tag to a supported base language code.

    Examples: "fr_FR.UTF-8" -> "fr", "zh_CN" -> "zh", "pt_BR" -> "pt".
    Returns an empty string when nothing usable can be extracted.
    """
    if not code:
        return ""
    # LANGUAGE is a colon-separated list ("fr:en"); take the first entry.
    base = (
        code.split(":")[0]
        .replace(".", "_")
        .replace("-", "_")
        .split("_")[0]
        .split("@")[0]
        .strip()
        .lower()
    )
    if base == "zh":
        # Any Chinese variant maps to the single zh catalog.
        return "zh"
    return base if base in _SUPPORTED_CODES else ""


def system_language() -> str:
    """Detect the system locale language.

    Checks the standard locale environment variables first, then falls back
    to the process locale. Returns a supported language code or an empty
    string when detection fails or the language is unsupported.
    """
    for env_var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        candidate = os.environ.get(env_var, "")
        normalized = _normalize(candidate)
        if normalized:
            return normalized
    try:
        loc = locale.getlocale()[0]
    except (ValueError, TypeError):
        loc = None
    return _normalize(loc)


def resolve_language(preference: str | None) -> str:
    """Resolve a stored language preference to a supported language code.

    Args:
        preference: The LANGUAGE preference value. Empty/None means
            "system default"; otherwise a language code or locale tag.

    Returns:
        A supported language code ("en" included). Falls back to the
        system language, then to English.
    """
    if preference:
        normalized = _normalize(preference)
        if normalized:
            return normalized
    detected = system_language()
    return detected or SOURCE_LANGUAGE


def setup_i18n(language: str | None = AUTO_LANGUAGE) -> str:
    """Load the gettext catalog for the resolved language.

    Must be called once at startup, before any UI string is translated.
    A missing catalog falls back to the untranslated English message ids.

    Args:
        language: Stored LANGUAGE preference ("" for system default).

    Returns:
        The resolved language code.
    """
    global _translation, _language_code

    code = resolve_language(language)
    _language_code = code

    if code == SOURCE_LANGUAGE:
        _translation = gettext.NullTranslations()
    else:
        try:
            _translation = gettext.translation(
                _DOMAIN,
                localedir=str(_LOCALES_DIR),
                languages=[code],
                fallback=False,
            )
        except (OSError, FileNotFoundError):
            _translation = gettext.NullTranslations()

    return code


def current_language() -> str:
    """Return the active language code."""
    return _language_code


def _(message: str) -> str:
    """Translate a message (gettext shorthand).

    The English source string is the message id.
    """
    return _translation.gettext(message)


def ngettext(singular: str, plural: str, n: int) -> str:
    """Translate a message with plural forms.

    Args:
        singular: English singular form (message id).
        plural: English plural form.
        n: Count used to select the plural form.
    """
    return _translation.ngettext(singular, plural, n)
