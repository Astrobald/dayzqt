# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for DayZQt AppImage build (onedir mode).

Build with:  pyinstaller packaging/appimage/dayzqt_pyinstaller.spec

Outputs a dist/dayzqt/ directory containing the full bundle:
  dist/dayzqt/dayzqt          (executable)
  dist/dayzqt/_internal/      (Python stdlib + deps + datas)
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path.cwd()

# Datas: (source, destination) — destination is relative to the onedir root
DATAS = [
    # Project metadata: About dialog resolves the version from
    # pyproject.toml relative to the module path inside the bundle.
    (str(ROOT / "pyproject.toml"), "."),
    # i18n locales (.mo catalogs)
    (str(ROOT / "core" / "i18n" / "locales"), "core/i18n/locales"),
    # Geolocation country coordinates data
    (str(ROOT / "core" / "data"), "core/data"),
    # Resources: themes, icons, images, styles
    (str(ROOT / "gui" / "resources"), "gui/resources"),
    # Vendored license files (displayed in About dialog)
    (str(ROOT / "gui" / "vendor" / "licenses"), "gui/vendor/licenses"),
]

# Hidden imports: modules not detected by static analysis but needed at runtime
HIDDEN_IMPORTS = [
    "qasync",
    "PyQt6.sip",
    "maxminddb",
    "vdf",
    "keyring",
    "cryptography",
    "aiohttp",
    "aiofiles",
    "psutil",
    # gui/server_browser/__init__.py resolves re-exports lazily via
    # importlib.import_module() on dict values, which static analysis
    # cannot see; collect the whole package explicitly.
    *collect_submodules("gui.server_browser"),
]

# Excludes: large unnecessary packages
EXCLUDES = [
    "tkinter",
    "matplotlib",
    "numpy",
    "scipy",
    "pandas",
    "pytest",
    "pytest_*",
    "black",
    "ruff",
    "mypy",
    "pylint",
    "pyright",
    "setuptools",
    "wheel",
    "sphinx",
    "docutils",
    "IPython",
    "notebook",
    "jupyter",
    "test",
    "tests",
]

# Entry point
ENTRY_POINT = str(ROOT / "main.py")

# Output directory name inside dist/
OUT_NAME = "dayzqt"

# Icon
ICON = str(ROOT / "gui" / "resources" / "images" / "dayzqt_512.png")


a = Analysis(
    [ENTRY_POINT],
    pathex=[str(ROOT)],
    binaries=[],
    datas=DATAS,
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,  # onedir: modules go into PYZ archive inside _internal
)

pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=OUT_NAME,
    upx=True,
    console=False,
    icon=ICON,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    upx=True,
    name=OUT_NAME,
)