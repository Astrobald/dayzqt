"""Guard the tests/ taxonomy so it stays aligned with the architecture.

Rules enforced here:
- ``tests/core`` and ``tests/gui`` mirror the production packages; core tests
  must not import the presentation layer (``gui.*``).
- Production ``core/`` must not import the presentation layer either:
  no ``gui.*`` imports and no Qt framework imports (PyQt6/PySide6) — the
  dependency direction is gui -> core only.
- Legacy parallel taxonomies are gone: tests live in the layer mirror or in
  the allowed top-level business/cross-layer categories
  (``config``, ``external``, ``security``, ``flows``, ``integration``,
  ``performance``, ``scripts``).
"""

import re
from pathlib import Path

TESTS_ROOT = Path(__file__).resolve().parent

FORBIDDEN_DIRS = [
    "services",
    "utils",
    "gui/settings",
    "core/servers",
    "core/cache",
    "core/mods",
    "core/network",
    "core/security",
]

ALLOWED_DIRS = {
    "config",
    "core",
    "external",
    "flows",
    "gui",
    "integration",
    "performance",
    "scripts",
    "security",
}

GUI_IMPORT = re.compile(r"^\s*(?:from|import)\s+gui\b", re.MULTILINE)
PRESENTATION_IMPORT = re.compile(
    r"^\s*(?:from|import)\s+(?:gui\b|PyQt6\b|PySide6\b)", re.MULTILINE
)


def test_no_legacy_test_directories() -> None:
    """Legacy parallel taxonomies must not reappear under tests/."""
    offenders = [rel for rel in FORBIDDEN_DIRS if (TESTS_ROOT / rel).exists()]
    assert not offenders, f"legacy test directories present: {offenders}"


def test_only_allowed_top_level_directories() -> None:
    """New top-level test categories must be whitelisted here first."""
    offenders = sorted(
        path.name
        for path in TESTS_ROOT.iterdir()
        if path.is_dir() and path.name not in ALLOWED_DIRS | {"__pycache__"}
    )
    assert not offenders, f"unlisted test directories: {offenders}"


def test_core_package_does_not_import_presentation_layer() -> None:
    """Production ``core/`` stays independent of ``gui.*`` and Qt."""
    core_root = TESTS_ROOT.parent / "core"
    offenders: list[str] = []
    for path in sorted(core_root.rglob("*.py")):
        for lineno, line in enumerate(path.read_text().splitlines(), 1):
            if PRESENTATION_IMPORT.match(line):
                offenders.append(
                    f"core/{path.relative_to(core_root)}:{lineno}: {line.strip()}"
                )
    assert not offenders, "presentation imports under core:\n" + "\n".join(offenders)


def test_core_tests_do_not_import_gui() -> None:
    """tests/core mirrors core/ and must stay free of the presentation layer."""
    offenders: list[str] = []
    for path in sorted((TESTS_ROOT / "core").rglob("*.py")):
        for lineno, line in enumerate(path.read_text().splitlines(), 1):
            if GUI_IMPORT.match(line):
                offenders.append(
                    f"{path.relative_to(TESTS_ROOT)}:{lineno}: {line.strip()}"
                )
    assert not offenders, "gui imports under tests/core:\n" + "\n".join(offenders)
