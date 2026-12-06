"""Guard: no module-level Qt imports outside the ``gui/`` package.

The application must be runnable without Qt. Only ``gui/`` (and the tests)
may import PyQt6/qasync at module level; the core and entry points must not.
Lazy imports inside functions are allowed.

"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_QT_MODULES = {"PyQt6", "qasync"}


def _module_level_qt_imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in _QT_MODULES:
                    found.append(alias.name)
        elif (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.split(".")[0] in _QT_MODULES
        ):
            found.append(node.module)
    return found


def _iter_sources() -> list[Path]:
    sources: list[Path] = []
    for base in (ROOT / "core", ROOT / "main.py", ROOT / "main_cli.py"):
        if base.is_dir():
            sources.extend(base.rglob("*.py"))
        elif base.exists():
            sources.append(base)
    return sources


def test_no_module_level_qt_import_outside_gui() -> None:
    offenders: list[str] = []
    for path in _iter_sources():
        for module in _module_level_qt_imports(path):
            offenders.append(f"{path.relative_to(ROOT)}: {module}")
    assert not offenders, f"Module-level Qt imports outside gui/: {offenders}"
