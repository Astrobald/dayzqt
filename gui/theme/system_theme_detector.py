"""Operating-system theme detection for Native mode.

Probes the desktop environment (GNOME, KDE, XFCE, Cinnamon) through
``gsettings``, ``xfconf-query`` and ``kreadconfig*`` to determine whether the
OS uses a dark color scheme and which accent color it uses. Every probe is
best-effort: missing tools or unexpected output fall through to the next
backend, ending with Qt's own style hints and the window palette luminance.
"""

import os
import re
import subprocess
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPalette

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QApplication

__all__ = [
    "DEFAULT_SYSTEM_ACCENT_COLOR",
    "GNOME_ACCENT_COLORS",
    "detect_system_accent_color",
    "detect_system_dark",
]

GNOME_ACCENT_COLORS: dict[str, str] = {
    "blue": "#3584e4",
    "teal": "#0085a3",
    "green": "#28965b",
    "yellow": "#f1c40f",
    "orange": "#ff7860",
    "red": "#c0392b",
    "pink": "#e91e63",
    "purple": "#9b59b6",
    "slate": "#78909c",
}

# Documented fallback accent color used when GNOME/KDE/XFCE detection fails
# (e.g. in dark style where the accent-color key is unavailable).
DEFAULT_SYSTEM_ACCENT_COLOR: str = "#3584e4"


def _run_probe(cmd: list[str]) -> str | None:
    """Run a detection command and return stripped stdout on success."""
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (subprocess.SubprocessError, FileNotFoundError):
        return None
    if result.returncode:
        return None
    return result.stdout.strip()


def _normalize_accent_value(value: str) -> str | None:
    """Normalize a raw accent-color setting to ``#rrggbb`` or a named color."""
    if value.startswith("'") and value.endswith("'"):
        value = value[1:-1]
    if re.match(r"^#[0-9a-fA-F]{6}$", value):
        return value
    return GNOME_ACCENT_COLORS.get(value)


def _detect_gnome_accent() -> str | None:
    """Read ``org.gnome.desktop.interface accent-color``."""
    value = _run_probe(
        [
            "gsettings",
            "get",
            "org.gnome.desktop.interface",
            "accent-color",
        ]
    )
    if value is None:
        return None
    return _normalize_accent_value(value)


def _detect_cinnamon_accent() -> str | None:
    """Read ``org.cinnamon.desktop.interface accent-color``."""
    value = _run_probe(
        [
            "gsettings",
            "get",
            "org.cinnamon.desktop.interface",
            "accent-color",
        ]
    )
    if value is None:
        return None
    return _normalize_accent_value(value)


def read_kde_config(group: str, key: str) -> str | None:
    """Read an effective ``kdeglobals`` value via kreadconfig.

    ``kreadconfig6``/``kreadconfig5`` resolve the layered KConfig lookup,
    including ``kdedefaults`` where Plasma Look-and-Feel packages write
    their ``widgetStyle``/``ColorScheme`` defaults.
    """
    for kreadconfig_cmd in ("kreadconfig6", "kreadconfig5"):
        value = _run_probe(
            [
                kreadconfig_cmd,
                "--file",
                "kdeglobals",
                "--group",
                group,
                "--key",
                key,
            ]
        )
        if value and value.strip():
            return value.strip()
    return None


def _detect_kde_accent() -> str | None:
    """Read the KDE accent color from ``kdeglobals`` via kreadconfig."""
    value = read_kde_config("ColorEffects:Accent", "Color")
    if value is None:
        return None
    if value.startswith("'") and value.endswith("'"):
        value = value[1:-1]
    value = value.strip()
    if not value:
        return None
    normalized = value[1:] if value.startswith("#") else value
    if len(normalized) == 8:
        normalized = normalized[:6]
    if re.match(r"^[0-9a-fA-F]{6}$", normalized):
        return f"#{normalized}"
    return None


def detect_system_accent_color() -> str | None:
    """Detect the system accent color via gsettings or KDE config."""
    accent = _detect_gnome_accent()
    if accent is not None:
        return accent

    # XFCE has no dedicated accent-color key; nothing to probe.
    if "CINNAMON" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        accent = _detect_cinnamon_accent()
        if accent is not None:
            return accent

    kde_theme = os.environ.get("KDE_FULL_SESSION", "")
    if kde_theme and os.environ.get("QT_QPA_PLATFORMTHEME", "").lower() == "kde":
        accent = _detect_kde_accent()
        if accent is not None:
            return accent

    # Fallback: a documented default accent color when detection fails
    # (notably under GNOME dark style where the accent-color key may be
    # unavailable or return an unrecognized value).
    return DEFAULT_SYSTEM_ACCENT_COLOR


def _gnome_color_scheme_is_dark() -> bool | None:
    """Return True/False from ``org.gnome.desktop.interface color-scheme``."""
    value = _run_probe(
        [
            "gsettings",
            "get",
            "org.gnome.desktop.interface",
            "color-scheme",
        ]
    )
    if value is None:
        return None
    if value in ("'prefer-dark'", "'dark'"):
        return True
    if value in ("'default'", "'prefer-light'", "'light'"):
        return False
    return None


def _gtk_theme_is_dark() -> bool:
    """Return True when the GTK theme name contains ``dark``."""
    value = _run_probe(
        [
            "gsettings",
            "get",
            "org.gnome.desktop.interface",
            "gtk-theme",
        ]
    )
    return value is not None and "dark" in value.lower()


def _xfce_theme_is_dark() -> bool:
    """Return True when the XFCE theme name contains ``dark``."""
    value = _run_probe(
        [
            "xfconf-query",
            "-c",
            "xsettings",
            "-p",
            "/Net/ThemeName",
        ]
    )
    return value is not None and "dark" in value.lower()


def _cinnamon_color_scheme_is_dark() -> bool | None:
    """Return True/False from ``org.cinnamon.desktop.interface color-scheme``."""
    value = _run_probe(
        [
            "gsettings",
            "get",
            "org.cinnamon.desktop.interface",
            "color-scheme",
        ]
    )
    if value is None:
        return None
    if value in ("'prefer-dark'", "'dark'"):
        return True
    if value in ("'default'", "'prefer-light'", "'light'"):
        return False
    return None


def _kde_color_scheme_is_dark() -> bool | None:
    """Return True/False when KDE reports a color scheme, None if unknown.

    The effective ``kdeglobals`` is read through kreadconfig so Look-and-
    Feel defaults (``kdedefaults``) are included. The resolved
    ``[Colors:Window] BackgroundNormal`` luminance is preferred over the
    scheme name, which misses schemes like ``BreezeTwilight`` (dark) and
    ``OxygenCold`` (light).
    """
    kde_theme = os.environ.get("KDE_FULL_SESSION", "")
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    is_kde = (
        bool(kde_theme)
        or "KDE" in desktop
        or "PLASMA" in desktop
        or os.environ.get("QT_QPA_PLATFORMTHEME", "").lower() == "kde"
    )
    if not is_kde:
        return None
    if kde_theme and "dark" in kde_theme.lower():
        return True

    rgb = read_kde_config("Colors:Window", "BackgroundNormal")
    if rgb:
        try:
            r, g, b = (int(c) for c in rgb.split(",")[:3])
        except ValueError:
            pass
        else:
            luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
            return luminance < 0.5

    scheme = read_kde_config("General", "ColorScheme")
    if scheme is not None:
        return "dark" in scheme.lower()
    return None


def _qt_color_scheme_is_dark(app: "QApplication") -> bool | None:
    """Return the scheme reported by Qt style hints, if available."""
    style_hints = app.styleHints()
    if style_hints is None:
        return None
    try:
        scheme = style_hints.colorScheme()
    except (AttributeError, TypeError):
        return None
    if scheme == Qt.ColorScheme.Dark:
        return True
    if scheme == Qt.ColorScheme.Light:
        return False
    return None


def _window_palette_is_dark(app: "QApplication") -> bool:
    """Fall back to the window background luminance."""
    window_color = app.palette().color(QPalette.ColorRole.Window)
    luminance = (
        0.299 * window_color.red()
        + 0.587 * window_color.green()
        + 0.114 * window_color.blue()
    ) / 255.0
    return luminance < 0.5


def probe_system_dark() -> bool | None:
    """Probe the OS dark scheme via subprocesses only.

    Covers every detection step that does not need a ``QApplication``, so it
    is safe to call from a worker thread. Returns None when the probes are
    inconclusive and Qt/palette fallbacks are required.
    """
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    kde_session = (
        bool(os.environ.get("KDE_FULL_SESSION", "").strip())
        or "KDE" in desktop
        or "PLASMA" in desktop
    )

    if kde_session:
        # Under Plasma, kdeglobals (including Look-and-Feel defaults) is
        # authoritative; stale GNOME/GTK keys must not override it.
        kde_dark = _kde_color_scheme_is_dark()
        if kde_dark is not None:
            return kde_dark
        return None

    is_dark = _gnome_color_scheme_is_dark()
    if is_dark is not None:
        return is_dark

    if _gtk_theme_is_dark():
        return True

    if desktop == "XFCE" and _xfce_theme_is_dark():
        return True

    if "CINNAMON" in desktop:
        is_dark = _cinnamon_color_scheme_is_dark()
        if is_dark is not None:
            return is_dark

    kde_dark = _kde_color_scheme_is_dark()
    if kde_dark is not None:
        return kde_dark

    return None


def detect_system_dark(app: "QApplication") -> bool:
    """Detect whether the OS uses a dark color scheme."""
    probed = probe_system_dark()
    if probed is not None:
        return probed

    qt_dark = _qt_color_scheme_is_dark(app)
    if qt_dark is not None:
        return qt_dark

    return _window_palette_is_dark(app)
