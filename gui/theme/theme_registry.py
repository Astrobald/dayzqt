"""Data-driven theme registry — themes defined by JSON files.

A theme file declares a name, whether it is dark or light, an optional
accent colour, and a set of :class:`ThemePalette` overrides. Files are
loaded from two directories, in order:

- ``gui/resources/themes/`` — bundled with the application;
- ``<user config dir>/themes/`` — user-provided themes
  (``~/.config/dayzqt/themes/`` on Linux, honoring ``XDG_CONFIG_HOME``).

A user theme whose ``name`` matches a bundled one replaces it, so users can
override shipped themes without touching the package. ``Native`` is reserved
(it follows the OS dynamically) and cannot be redefined by any JSON file.
``Light`` and ``Dark`` may be redefined, but only by a file in the user
directory — the last entry of :func:`theme_search_dirs` — so a broken user
file simply falls back to the built-in palette.

See ``gui/resources/README.md`` for the JSON format and examples.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

from core.utils.safe_logging import get_safe_logger
from gui.theme.colors import ThemePalette, build_palette

logger = get_safe_logger(__name__)

__all__ = [
    "RESERVED_THEME_NAMES",
    "USER_OVERRIDABLE_NAMES",
    "ThemeDefinition",
    "build_theme_palette",
    "get_available_themes",
    "list_theme_definitions",
    "resolve_theme",
    "theme_load_errors",
    "theme_search_dirs",
]

#: Theme names no JSON file may use: ``Native`` follows the OS dynamically.
RESERVED_THEME_NAMES = frozenset({"Native"})

#: Built-in theme names a user-level JSON file may redefine. The last
#: directory of :func:`theme_search_dirs` (the user dir) is allowed to
#: override them; bundled files never are.
USER_OVERRIDABLE_NAMES = frozenset({"Light", "Dark"})

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")

_OVERRIDABLE_FIELDS = frozenset(
    f.name for f in fields(ThemePalette) if f.name not in {"is_dark", "accent_color"}
)
_NULLABLE_FIELDS = frozenset(
    f.name
    for f in fields(ThemePalette)
    if f.name not in {"is_dark", "accent_color"} and "None" in str(f.type)
)
_TUPLE_FIELDS = frozenset(
    f.name
    for f in fields(ThemePalette)
    if f.name not in {"is_dark", "accent_color"} and "tuple" in str(f.type)
)


def _tuple_arity(field_type: str) -> int | None:
    """Return the fixed arity of a ``tuple[...]`` annotation, if any."""
    match = re.search(r"tuple\[([^\]]+)\]", field_type)
    if match is None or "..." in match.group(1):
        return None
    return len([part for part in match.group(1).split(",") if part.strip()])


# Exact component count each tuple field requires (e.g. RGBA fav background
# needs 4, RGB fav foreground needs 3). ``None`` means variable length.
_TUPLE_ARITY: dict[str, int | None] = {
    f.name: _tuple_arity(str(f.type))
    for f in fields(ThemePalette)
    if f.name in _TUPLE_FIELDS
}


@dataclass(frozen=True)
class ThemeDefinition:
    """A named theme: dark/light flag, optional accent, palette overrides.

    ``sync_highlight`` marks the built-in Light/Dark themes, whose ``HIGHLIGHT``
    follows ``PRIMARY``. JSON themes leave it ``False`` so an explicit
    ``HIGHLIGHT`` override is never overwritten.
    """

    name: str
    is_dark: bool
    accent_color: str | None = None
    description: str = ""
    overrides: Mapping[str, Any] = field(default_factory=dict)
    sync_highlight: bool = False

    def build_palette(self) -> ThemePalette:
        """Build the frozen palette for this theme definition."""
        palette = build_palette(self.is_dark, self.accent_color)
        if self.overrides:
            palette = _replace_fields(palette, self.overrides)
        if self.accent_color is None and "HIGHLIGHT" not in self.overrides:
            # Without an accent or an explicit HIGHLIGHT, selections and
            # widget highlights follow PRIMARY so the theme stays coherent.
            palette = replace(palette, HIGHLIGHT=palette.PRIMARY)
        return palette


_BUILTIN_THEMES = (
    ThemeDefinition(name="Light", is_dark=False, sync_highlight=True),
    ThemeDefinition(name="Dark", is_dark=True, sync_highlight=True),
)


def _replace_fields(
    palette: ThemePalette, overrides: Mapping[str, Any]
) -> ThemePalette:
    """Return ``palette`` with ``overrides`` applied, tuple-safe."""
    kwargs = dict(overrides)
    for key in _TUPLE_FIELDS:
        value = kwargs.get(key)
        if isinstance(value, list):
            kwargs[key] = tuple(value)
    return replace(palette, **kwargs)


def _bundled_theme_dir() -> Path:
    """Return the directory of the themes shipped with the application."""
    return Path(__file__).resolve().parent.parent / "resources" / "themes"


def _user_theme_dir() -> Path:
    """Return the directory of user-provided themes (``<config>/themes``)."""
    from core.config.app_config import AppConfig

    return AppConfig.get_user_config_dir() / "themes"


def theme_search_dirs() -> list[Path]:
    """Return theme directories; the user dir comes last so it overrides bundled files."""
    return [_bundled_theme_dir(), _user_theme_dir()]


def _is_valid_override(key: str, value: Any) -> bool:
    """Check that ``value`` is a legal override for palette field ``key``."""
    if key not in _OVERRIDABLE_FIELDS:
        return False
    if value is None:
        return key in _NULLABLE_FIELDS
    if key in _TUPLE_FIELDS:
        if not (
            isinstance(value, list)
            and all(isinstance(c, int) and 0 <= c <= 255 for c in value)
        ):
            return False
        expected = _TUPLE_ARITY.get(key)
        if expected is not None:
            return len(value) == expected
        return len(value) in (3, 4)
    return isinstance(value, str) and _HEX_COLOR.match(value) is not None


def _load_overrides(raw: Any, source: Path) -> dict[str, Any]:
    """Validate the ``overrides`` object of a theme file."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        logger.warning("Theme file %s: 'overrides' must be an object", source)
        return {}
    overrides: dict[str, Any] = {}
    for key, value in raw.items():
        if _is_valid_override(key, value):
            overrides[key] = value
        else:
            logger.warning(
                "Theme file %s: ignoring invalid override %r (type %s)",
                source,
                key,
                type(value).__name__,
            )
    return overrides


def load_theme_definition(
    path: Path,
    *,
    allow_builtin_names: bool = False,
    errors: list[str] | None = None,
) -> ThemeDefinition | None:
    """Load one theme JSON file. Returns ``None`` on any error.

    ``Native`` is always rejected; ``Light``/``Dark`` are rejected unless
    ``allow_builtin_names`` is set (user directory only). When ``errors``
    is a list, a short ``"<file>: <reason>"`` description of each rejection
    is appended to it.
    """

    def reject(reason: str) -> None:
        if errors is not None:
            errors.append(f"{path.name}: {reason}")

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Cannot read theme file %s: %s", path, exc)
        reject(str(exc))
        return None
    if not isinstance(data, dict):
        logger.warning("Theme file %s: top level must be a JSON object", path)
        reject("top level must be a JSON object")
        return None

    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        logger.warning("Theme file %s: missing or invalid 'name'", path)
        reject("missing or invalid 'name'")
        return None
    name = name.strip()
    if name in RESERVED_THEME_NAMES or (
        name in USER_OVERRIDABLE_NAMES and not allow_builtin_names
    ):
        logger.warning(
            "Theme file %s: name %r is reserved for a built-in theme", path, name
        )
        reject(f"name '{name}' is reserved for a built-in theme")
        return None

    is_dark = data.get("is_dark")
    if not isinstance(is_dark, bool):
        logger.warning("Theme file %s: 'is_dark' must be true or false", path)
        reject("'is_dark' must be true or false")
        return None

    accent_color = data.get("accent_color")
    if accent_color is not None and not (
        isinstance(accent_color, str) and _HEX_COLOR.match(accent_color)
    ):
        logger.warning("Theme file %s: 'accent_color' must be a #rrggbb string", path)
        reject("'accent_color' must be a #rrggbb string")
        return None

    description = data.get("description", "")
    if not isinstance(description, str):
        description = ""

    return ThemeDefinition(
        name=name,
        is_dark=is_dark,
        accent_color=accent_color,
        description=description,
        overrides=MappingProxyType(_load_overrides(data.get("overrides"), path)),
    )


def list_theme_definitions(
    search_dirs: list[Path] | None = None,
    *,
    errors: list[str] | None = None,
) -> list[ThemeDefinition]:
    """Return custom theme definitions; later dirs override earlier ones by name.

    Only the last search dir (the user dir) may redefine the built-in
    ``Light``/``Dark`` names. When ``errors`` is a list, rejection reasons
    from :func:`load_theme_definition` are appended to it.
    """
    dirs = search_dirs if search_dirs is not None else theme_search_dirs()
    by_name: dict[str, ThemeDefinition] = {}
    for index, directory in enumerate(dirs):
        if not directory.is_dir():
            continue
        allow_builtin_names = index == len(dirs) - 1
        for path in sorted(directory.glob("*.json")):
            definition = load_theme_definition(
                path, allow_builtin_names=allow_builtin_names, errors=errors
            )
            if definition is not None:
                by_name[definition.name] = definition
    return [by_name[name] for name in sorted(by_name)]


def theme_load_errors(search_dirs: list[Path] | None = None) -> list[str]:
    """Return ``"<file>: <reason>"`` descriptions of theme files that failed to load."""
    errors: list[str] = []
    list_theme_definitions(search_dirs, errors=errors)
    return errors


def resolve_theme(
    name: str, search_dirs: list[Path] | None = None
) -> ThemeDefinition | None:
    """Resolve a theme name to its definition.

    JSON definitions take precedence over the built-in ``Light``/``Dark`` so
    a user file can redefine them; ``Native`` is handled separately by the
    theme manager (it follows the OS) and returns ``None`` here.
    """
    for definition in list_theme_definitions(search_dirs):
        if definition.name == name:
            return definition
    for builtin in _BUILTIN_THEMES:
        if builtin.name == name:
            return builtin
    return None


def build_theme_palette(
    name: str, search_dirs: list[Path] | None = None
) -> ThemePalette:
    """Build the palette for ``name``; raises ``KeyError`` if unknown."""
    definition = resolve_theme(name, search_dirs)
    if definition is None:
        raise KeyError(f"Unknown theme: {name}")
    return definition.build_palette()


def get_available_themes(search_dirs: list[Path] | None = None) -> list[str]:
    """Return theme names for the UI: built-ins first, then custom themes.

    A user-level ``Light``/``Dark`` redefinition keeps the built-in slot —
    the name is not duplicated.
    """
    custom = [d.name for d in list_theme_definitions(search_dirs)]
    names = ["Native", "Light", "Dark"]
    names.extend(sorted(name for name in custom if name not in names))
    return names
