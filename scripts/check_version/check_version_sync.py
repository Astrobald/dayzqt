#!/usr/bin/env python3
"""Verify that the project version is consistent across packaging files.

Source of truth: pyproject.toml [project.version]. Compared against:
- packaging/arch/PKGBUILD (pkgver=)
- packaging/fedora/dayzqt.spec (Version:)
- packaging/debian/changelog (first entry, version part before the Debian revision)
- packaging/appimage/io.github.astrobald.dayzqt.appdata.xml (release version)

Exit status 0 when all agree, 1 otherwise. Used by CI and runnable locally
via `python scripts/check_version/check_version_sync.py`.
"""

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent


def pyproject_version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version: str = data["project"]["version"]
    return version


def pkgbuild_version() -> str:
    match = re.search(
        r"^pkgver\s*=\s*([\w.]+)",
        (ROOT / "packaging" / "arch" / "PKGBUILD").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    return match.group(1) if match else ""


def spec_version() -> str:
    match = re.search(
        r"^Version:\s*(\S+)",
        (ROOT / "packaging" / "fedora" / "dayzqt.spec").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    return match.group(1) if match else ""


def changelog_version() -> str:
    first = (
        (ROOT / "packaging" / "debian" / "changelog")
        .read_text(encoding="utf-8")
        .splitlines()[0]
    )
    match = re.match(r"^\S+\s*\(([^)]+)\)", first)
    if not match:
        return ""
    # Strip the Debian revision: 0.1.0b1-1 -> 0.1.0b1
    return match.group(1).rsplit("-", 1)[0]


def appdata_version() -> str:
    match = re.search(
        r'<release version="([^"]+)"',
        (
            ROOT / "packaging" / "appimage" / "io.github.astrobald.dayzqt.appdata.xml"
        ).read_text(encoding="utf-8"),
    )
    return match.group(1) if match else ""


def main() -> int:
    expected = pyproject_version()
    found = {
        "packaging/arch/PKGBUILD": pkgbuild_version(),
        "packaging/fedora/dayzqt.spec": spec_version(),
        "packaging/debian/changelog": changelog_version(),
        "packaging/appimage/io.github.astrobald.dayzqt.appdata.xml": appdata_version(),
    }

    ok = True
    print(f"pyproject.toml: {expected}")
    for name, version in found.items():
        status = "OK " if version == expected else "MISMATCH"
        if version != expected:
            ok = False
        print(f"{status} {name}: {version or '(not found)'}")

    if not ok:
        print(
            "\nVersion drift detected. Run `make update-version` "
            "(or .tools/make-release.sh for a full release).",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
