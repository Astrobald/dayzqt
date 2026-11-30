"""Architecture guards.

These tests enforce layering rules that a reviewer cannot check by reading a
diff, and that therefore rot silently once nobody is looking.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

CORE_ROOT = Path(__file__).resolve().parent.parent / "core"

#: Modules allowed to know about the theme, each with the reason. Empty: the
#: palette lives under ``gui/theme/`` and ``core/`` no longer references it.
ALLOWED_THEME_CONSUMERS: dict[str, str] = {}


def _theme_references(path: Path) -> list[int]:
    """Return the lines of ``path`` that reference the theme palette."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    targets = {"ThemeColors", "ThemePalette", "current_palette", "build_palette"}

    def is_theme_module(dotted: str) -> bool:
        return dotted == "gui.theme" or dotted.startswith("gui.theme.")

    found: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            found.extend(
                node.lineno
                for alias in node.names
                if alias.name in targets or is_theme_module(f"{module}.{alias.name}")
            )
        elif isinstance(node, ast.Import):
            found.extend(
                node.lineno
                for alias in node.names
                if alias.name.split(".")[-1] in targets or is_theme_module(alias.name)
            )
        elif isinstance(node, (ast.Name, ast.Attribute)):
            name = node.id if isinstance(node, ast.Name) else node.attr
            if name in targets:
                found.append(node.lineno)
    return sorted(set(found))


def _core_modules() -> list[Path]:
    return sorted(p for p in CORE_ROOT.rglob("*.py") if "__pycache__" not in p.parts)


@pytest.mark.parametrize(
    "module", _core_modules(), ids=lambda p: str(p.relative_to(CORE_ROOT))
)
def test_core_does_not_know_the_theme(module: Path) -> None:
    """`core/` must not reach into the theme.

    The domain layer (services, cache, interfaces, types) carries no colour at
    all, which keeps it testable without a QApplication. Theming belongs to
    the presentation layer, under ``gui/``.
    """
    relative = str(module.relative_to(CORE_ROOT))
    if relative in ALLOWED_THEME_CONSUMERS:
        pytest.skip(f"{relative} is a declared consumer")
    references = _theme_references(module)
    assert not references, (
        f"{relative} references the theme palette at line(s) "
        f"{references}; theming belongs to gui/ — move the module instead "
        "of importing it from core/."
    )
