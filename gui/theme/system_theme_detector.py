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

from gui.theme.palette_engine import PaletteEngine

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QApplication

__all__ = [
    "DEFAULT_SYSTEM_ACCENT_COLOR",
    "GNOME_ACCENT_COLORS",
    "detect_system_accent_color",
    "detect_system_dark",
    "is_kde_session",
    "kde_color_value_to_hex",
    "qt_color_scheme_is_dark",
    "read_kde_config",
    "window_palette_is_dark",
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


def kde_color_value_to_hex(value: str) -> str | None:
    """Convert a kdeglobals color value to ``#rrggbb``.

    Accepts comma-separated channels (``61,133,232`` integers or
    ``0.2,0.5,0.9`` floats) and ``#rrggbb``/``rrggbb`` hex forms.
    """
    value = value.strip().strip("'").strip('"')
    if not value:
        return None
    if value.startswith("#"):
        hexpart = value[1:]
        if len(hexpart) == 8:
            hexpart = hexpart[2:]
        if len(hexpart) == 6 and all(c in "0123456789abcdefABCDEF" for c in hexpart):
            return f"#{hexpart.lower()}"
        return None
    parts = [part.strip() for part in value.split(",")]
    if len(parts) != 3:
        return None
    channels: list[int] = []
    for part in parts:
        try:
            number = float(part)
        except ValueError:
            return None
        if "." in part or "e" in part.lower():
            if not 0.0 <= number <= 1.0:
                return None
            channels.append(round(number * 255))
        else:
            ivalue = int(number)
            if not 0 <= ivalue <= 255:
                return None
            channels.append(ivalue)
    return f"#{channels[0]:02x}{channels[1]:02x}{channels[2]:02x}"


def _detect_kde_accent() -> str | None:
    """Read the KDE accent color from ``kdeglobals`` via kreadconfig."""
    # Plasma 6 stores the custom accent in [General] AccentColor; the
    # legacy [ColorEffects:Accent] Color key is kept as a fallback.
    for group, key in (
        ("General", "AccentColor"),
        ("ColorEffects:Accent", "Color"),
    ):
        value = read_kde_config(group, key)
        if value is None:
            continue
        hexcolor = kde_color_value_to_hex(value)
        if hexcolor is not None:
            return hexcolor
    return None


def _detect_kde_scheme_accent() -> str | None:
    """Return the accent baked into the active KDE color scheme.

    With "accent color: from current color scheme" (the Plasma default),
    no global accent is stored and highlighted elements use the scheme's
    own ``[Colors:Selection]`` background.
    """
    value = read_kde_config("Colors:Selection", "BackgroundNormal")
    if value is None:
        return None
    return kde_color_value_to_hex(value)


def is_kde_session() -> bool:
    """Return True when running under a KDE Plasma session.

    Checks ``KDE_FULL_SESSION``, ``XDG_CURRENT_DESKTOP`` and
    ``QT_QPA_PLATFORMTHEME`` so every caller shares the same definition of
    a Plasma session.
    """
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    if "KDE" in desktop or "PLASMA" in desktop:
        return True
    if os.environ.get("KDE_FULL_SESSION", "").strip():
        return True
    return os.environ.get("QT_QPA_PLATFORMTHEME", "").lower() == "kde"


def detect_system_accent_color() -> str | None:
    """Detect the system accent color via KDE config or gsettings.

    Under a KDE Plasma session ``kdeglobals`` is authoritative: the custom
    accent ([General] AccentColor), then the scheme accent
    ([Colors:Selection]), then the documented default. GNOME/Cinnamon
    probes are skipped so stale keys from another desktop cannot override
    the Plasma accent.
    """
    if is_kde_session():
        accent = _detect_kde_accent()
        if accent is not None:
            return accent
        accent = _detect_kde_scheme_accent()
        if accent is not None:
            return accent
        return DEFAULT_SYSTEM_ACCENT_COLOR

    accent = _detect_gnome_accent()
    if accent is not None:
        return accent

    # XFCE has no dedicated accent-color key; nothing to probe.
    if "CINNAMON" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        accent = _detect_cinnamon_accent()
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
    if not is_kde_session():
        return None

    rgb = read_kde_config("Colors:Window", "BackgroundNormal")
    if rgb:
        hexcolor = kde_color_value_to_hex(rgb)
        if hexcolor is not None:
            red, green, blue = PaletteEngine.hex_to_rgb_tuple(hexcolor)
            return PaletteEngine.is_dark_rgb(red, green, blue)

    scheme = read_kde_config("General", "ColorScheme")
    if scheme is not None:
        return "dark" in scheme.lower()
    return None


def qt_color_scheme_is_dark(app: "QApplication") -> bool | None:
    """Return the scheme reported by Qt style hints, if available.

    Requires a ``QApplication``; call from the GUI thread only.
    """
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


def window_palette_is_dark(app: "QApplication") -> bool:
    """Fall back to the window background luminance.

    Requires a ``QApplication``; call from the GUI thread only.
    """
    window_color = app.palette().color(QPalette.ColorRole.Window)
    return PaletteEngine.is_dark_rgb(
        window_color.red(), window_color.green(), window_color.blue()
    )


def probe_system_dark() -> bool | None:
    """Probe the OS dark scheme via subprocesses only.

    Covers every detection step that does not need a ``QApplication``, so it
    is safe to call from a worker thread. Returns None when the probes are
    inconclusive and Qt/palette fallbacks are required.
    """
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    kde_session = is_kde_session()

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

    qt_dark = qt_color_scheme_is_dark(app)
    if qt_dark is not None:
        return qt_dark

    return window_palette_is_dark(app)
