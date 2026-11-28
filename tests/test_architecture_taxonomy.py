"""Guard the tests/ taxonomy so it stays aligned with the architecture.

Rules enforced here:
- ``tests/core`` and ``tests/gui`` mirror the production packages; core tests
  must not import the presentation layer (``gui.*``).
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

GUI_IMPORT = re.compile(r"^\s*(?:from|import)\s+gui\b", re.MULTILINE)


def test_no_legacy_test_directories() -> None:
    """Legacy parallel taxonomies must not reappear under tests/."""
    offenders = [rel for rel in FORBIDDEN_DIRS if (TESTS_ROOT / rel).exists()]
    assert not offenders, f"legacy test directories present: {offenders}"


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
