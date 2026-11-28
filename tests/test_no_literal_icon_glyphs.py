"""Regression guard against literal icon glyphs in the Python sources.

Icon glyphs (emojis, status symbols, spinner frames) must be written with
Unicode escape sequences, e.g. ``"\\u2705"`` or ``"\\U0001f4e5"``, so the
sources stay ASCII-only and render identically in every editor and terminal.

French typography (accents, em dashes, bullets, arrows) and ASCII-art
separators still appear literally because they carry no icon meaning. The
scan covers the project sources, not third-party vendor code.
"""

import os
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import pytest

PROJECT_ROOT = Path(__file__).parent.parent

#: Directories never scanned: caches, build output, vendor and virtualenv.
EXCLUDED_DIR_NAMES = frozenset(
    {
        ".git",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".venv",
        "__pycache__",
        "build",
        "dist",
        "node_modules",
        "vendor",
    }
)

#: Prefixed directories never scanned: the user's extracted game code and
#: virtualenv variants such as ``.venv-3.12``.
EXCLUDED_DIR_PREFIXES = ("User_", ".venv")

#: Legitimate non-ASCII characters: French typography and ASCII-art separators.
ALLOWED_RANGES: tuple[tuple[int, int, str], ...] = (
    (0x00A0, 0x00FF, "Latin-1 supplement: accents, degree, plus-minus, squared"),
    (0x2010, 0x2027, "punctuation: em dash, curly quotes, bullet, ellipsis"),
    (0x2190, 0x21FF, "arrows, such as the rightwards arrow"),
    (0x2200, 0x22FF, "math operators, such as almost equal and greater or equal"),
    (0x2500, 0x257F, "box drawing used as ASCII-art separators"),
)

#: Glyphs tolerated outside :data:`ALLOWED_RANGES` inside ASCII-art diagrams.
ALLOWED_DIAGRAM_GLYPHS: dict[int, str] = {
    0x25BC: "down-pointing triangle used in a download event diagram",
}


class IconGlyph(NamedTuple):
    """A literal icon glyph found in a source file."""

    path: str
    line: int
    column: int
    character: str
    name: str

    def describe(self) -> str:
        """Return the glyph location and its Unicode identification."""
        return (
            f"{self.path}:{self.line}:{self.column} {self.character!r} "
            f"(U+{ord(self.character):04X} {self.name})"
        )


def _iter_python_sources() -> Iterator[Path]:
    """Yield every project Python file that must stay free of icon glyphs."""
    for dirpath, dirnames, filenames in os.walk(PROJECT_ROOT):
        dirnames[:] = [
            name
            for name in dirnames
            if name not in EXCLUDED_DIR_NAMES
            and not name.startswith(EXCLUDED_DIR_PREFIXES)
        ]
        for filename in sorted(filenames):
            if filename.endswith(".py"):
                yield Path(dirpath) / filename


ICON_SOURCES: tuple[Path, ...] = tuple(_iter_python_sources())


def _is_icon_glyph(character: str) -> bool:
    """Return whether *character* must be escaped instead of literal."""
    codepoint = ord(character)
    if codepoint < 0x80:
        return False
    if codepoint in ALLOWED_DIAGRAM_GLYPHS:
        return False
    return not any(start <= codepoint <= end for start, end, _ in ALLOWED_RANGES)


def _read_source(path: Path) -> str:
    """Return the UTF-8 text of *path*, failing the test on decoding errors."""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        pytest.fail(f"{path.relative_to(PROJECT_ROOT)} is not valid UTF-8: {error}")


def _find_literal_icon_glyphs(path: Path) -> list[IconGlyph]:
    """Return every literal icon glyph contained in *path*."""
    relative_path = path.relative_to(PROJECT_ROOT).as_posix()
    found: list[IconGlyph] = []
    for line_number, line in enumerate(_read_source(path).splitlines(), start=1):
        for column, character in enumerate(line, start=1):
            if _is_icon_glyph(character):
                found.append(
                    IconGlyph(
                        path=relative_path,
                        line=line_number,
                        column=column,
                        character=character,
                        name=unicodedata.name(character, "UNKNOWN"),
                    )
                )
    return found


class TestNoLiteralIconGlyphs:
    """Test that icon glyphs are written as Unicode escape sequences."""

    def test_no_literal_icon_glyph_in_sources(self) -> None:
        """Test that no scanned Python source contains a literal icon glyph."""
        violations = [
            glyph.describe()
            for path in ICON_SOURCES
            for glyph in _find_literal_icon_glyphs(path)
        ]

        assert not violations, (
            "Literal icon glyphs are forbidden: use a Unicode escape such as "
            "'\\u2705' or '\\U0001f4e5' so the sources stay ASCII-only.\n"
            + "\n".join(violations)
        )

    def test_icon_escape_convention_is_used(self) -> None:
        """Test that known icon sites rely on escapes, keeping the guard useful."""
        expected_escapes = {
            "core/services/mods/mod_file_system_service.py": "\\u2705",
            "gui/common/launch_progress_panel.py": "\\U0001f4e5",
            "gui/main/main_window_components/status_bar.py": "\\u280b",
            "gui/server_browser/server_mods_list_widget/progress_handlers.py": (
                "\\u23f3"
            ),
        }

        for relative_path, escape in expected_escapes.items():
            content = _read_source(PROJECT_ROOT / relative_path)
            assert (
                escape in content
            ), f"{relative_path} must write {escape!r} as an escape sequence"

    def test_scan_covers_the_project_sources(self) -> None:
        """Test that the scan reaches the sources and skips vendor code."""
        scanned = {path.relative_to(PROJECT_ROOT).as_posix() for path in ICON_SOURCES}
        excluded = EXCLUDED_DIR_NAMES | {"User_Source_Code"}

        assert {"main.py", "tests/conftest.py"} <= scanned
        assert "core/services/mods/local_mod_services.py" in scanned
        assert "gui/main/main_window.py" in scanned
        assert not [path for path in scanned if excluded.intersection(path.split("/"))]
        # Tripwire: the project holds hundreds of sources, never a handful.
        assert len(scanned) > 400


if __name__ == "__main__":
    pytest.main([__file__])
