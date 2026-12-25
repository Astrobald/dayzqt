#!/usr/bin/env python3
"""
Update version across PKGBUILD, .SRCINFO, Debian, and RPM packaging files.

This script reads the version from pyproject.toml and updates:
- packaging/arch/PKGBUILD (pkgver=)
- packaging/arch/.SRCINFO (regenerated via makepkg --printsrcinfo)
- packaging/debian/changelog (via dch)
- packaging/fedora/dayzqt.spec (Version: and %changelog)
- packaging/appimage/io.github.astrobald.dayzqt.appdata.xml (release version)
"""

import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent.parent


def get_version_from_pyproject() -> str:
    """Extract version from pyproject.toml."""
    pyproject_path = REPO_ROOT / "pyproject.toml"

    if not pyproject_path.exists():
        raise FileNotFoundError("pyproject.toml not found")

    content = pyproject_path.read_text(encoding="utf-8")

    # Match version = "X.Y.Z"
    match = re.search(r'^version\s*=\s*"([^"]+)"', content, re.MULTILINE)
    if not match:
        raise ValueError("Could not find version in pyproject.toml")

    return match.group(1)


def update_pkgbuild(new_version: str) -> None:
    """Update pkgver in PKGBUILD."""
    pkgbuild_path = REPO_ROOT / "packaging" / "arch" / "PKGBUILD"

    if not pkgbuild_path.exists():
        print("\u26a0\ufe0f  PKGBUILD not found, skipping")
        return

    content = pkgbuild_path.read_text(encoding="utf-8")

    # Update pkgver=VERSION
    new_content = re.sub(
        r"^pkgver\s*=\s*[\w.]+", f"pkgver={new_version}", content, flags=re.MULTILINE
    )

    if new_content != content:
        pkgbuild_path.write_text(new_content, encoding="utf-8")
        print(f"\u2705 Updated PKGBUILD to pkgver={new_version}")
    else:
        print("[i]  PKGBUILD already up to date")


def update_srcinfo() -> None:
    """Regenerate .SRCINFO from PKGBUILD when makepkg is available."""
    arch_dir = REPO_ROOT / "packaging" / "arch"
    srcinfo_path = arch_dir / ".SRCINFO"

    if not (arch_dir / "PKGBUILD").exists() or not srcinfo_path.exists():
        return

    try:
        result = subprocess.run(
            ["makepkg", "--printsrcinfo"],
            cwd=arch_dir,
            capture_output=True,
            text=True,
            check=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        # makepkg is Arch-only; skip silently on other platforms.
        print(f"[i]  .SRCINFO not regenerated (makepkg unavailable: {e})")
        return

    srcinfo_path.write_text(result.stdout, encoding="utf-8")
    print("\u2705 Regenerated .SRCINFO")


def update_debian_changelog(new_version: str) -> None:
    """Update packaging/debian/changelog using dch command."""
    changelog_path = REPO_ROOT / "packaging" / "debian" / "changelog"

    if not changelog_path.exists():
        print("\u26a0\ufe0f  debian/changelog not found, skipping")
        return

    content = changelog_path.read_text(encoding="utf-8")

    name_match = re.match(r"^(\S+)\s*\(", content)
    name = name_match.group(1) if name_match else "dayzqt"
    versioned = f"{name} ({new_version}-1)"
    if content.startswith(versioned):
        print("[i]  debian/changelog already up to date")
        return

    try:
        # dch locates debian/changelog relative to the working directory;
        # packaging/ is the directory that contains debian/.
        subprocess.run(
            ["dch", "-v", f"{new_version}-1", "New upstream release"],
            cwd=REPO_ROOT / "packaging",
            capture_output=True,
            text=True,
            check=True,
        )
        print("\u2705 Updated debian/changelog via dch")
    except (subprocess.CalledProcessError, FileNotFoundError):
        # Fallback: prepend a new entry manually (dch is Debian-only).
        # Reuse the maintainer identity from the latest entry's trailer.
        trailer = re.search(r"^ -- (.+ <[^>]+>)\s+.+$", content, re.MULTILINE)
        maintainer = (
            trailer.group(1)
            if trailer
            else "DayZQt Team <Astrobald@users.noreply.github.com>"
        )
        date = datetime.now().astimezone().strftime("%a, %d %b %Y %H:%M:%S %z")
        entry = (
            f"{versioned} unstable; urgency=medium\n"
            "\n"
            "  * New upstream release\n"
            "\n"
            f" -- {maintainer}  {date}\n"
            "\n"
        )

        changelog_path.write_text(entry + content, encoding="utf-8")
        print(f"\u2705 Updated debian/changelog to version {new_version}")


def _prepend_rpm_changelog_entry(content: str, new_version: str) -> str:
    """Prepend a ``%changelog`` entry for ``new_version`` when missing."""
    changelog_match = re.search(r"^%changelog\s*$", content, re.MULTILINE)
    if changelog_match is None:
        return content

    section = content[changelog_match.end() :]
    entry_version = f"{new_version}-1"
    if re.search(rf"^.* - {re.escape(entry_version)}\s*$", section, re.MULTILINE):
        return content

    author_match = re.search(
        r"^\* \S+ \S+ +\d{1,2} \d{4} (.+?) - \S+\s*$",
        section,
        re.MULTILINE,
    )
    author = (
        author_match.group(1)
        if author_match
        else "Astrobald <Astrobald@users.noreply.github.com>"
    )
    date = datetime.now().strftime("%a %b %d %Y")
    entry = f"* {date} {author} - {entry_version}\n- New upstream release\n\n"

    insert_at = changelog_match.end()
    if content[insert_at : insert_at + 1] == "\n":
        insert_at += 1
    return content[:insert_at] + entry + content[insert_at:]


def update_rpm_spec(new_version: str) -> None:
    """Update Version and %changelog in dayzqt.spec."""
    spec_path = REPO_ROOT / "packaging" / "fedora" / "dayzqt.spec"

    if not spec_path.exists():
        print("\u26a0\ufe0f  dayzqt.spec not found, skipping")
        return

    content = spec_path.read_text(encoding="utf-8")

    # Update Version: X.Y.Z (RPM spec format)
    versioned = re.sub(
        r"^Version:\s*[\w.]+",
        f"Version:        {new_version}",
        content,
        flags=re.MULTILINE,
    )
    new_content = _prepend_rpm_changelog_entry(versioned, new_version)

    if new_content != content:
        spec_path.write_text(new_content, encoding="utf-8")
        print(f"\u2705 Updated dayzqt.spec to version {new_version}")
    else:
        print("[i]  dayzqt.spec already up to date")


def update_appstream_metainfo(new_version: str) -> None:
    """Update the release version and date in the AppImage AppStream metainfo."""
    metainfo_path = (
        REPO_ROOT / "packaging" / "appimage" / "io.github.astrobald.dayzqt.appdata.xml"
    )

    if not metainfo_path.exists():
        print("\u26a0\ufe0f  appdata.xml not found, skipping")
        return

    content = metainfo_path.read_text(encoding="utf-8")
    today = datetime.now().strftime("%Y-%m-%d")
    new_content = re.sub(
        r'(<release version=")[^"]+(")',
        f"\\g<1>{new_version}\\g<2>",
        content,
        count=1,
    )
    new_content = re.sub(
        r'(<release version="[^"]+" date=")[^"]+(")',
        f"\\g<1>{today}\\g<2>",
        new_content,
        count=1,
    )

    if new_content != content:
        metainfo_path.write_text(new_content, encoding="utf-8")
        print(f"\u2705 Updated appdata.xml release version to {new_version}")
    else:
        print("[i]  appdata.xml already up to date")


def main() -> int:
    """Main entry point."""
    try:
        version = get_version_from_pyproject()
        print(f"\U0001f4cb Version from pyproject.toml: {version}")

        update_pkgbuild(version)
        update_srcinfo()
        update_debian_changelog(version)
        update_rpm_spec(version)
        update_appstream_metainfo(version)

        print("\n\u2705 Version synchronization complete!")
        return 0
    except Exception as e:
        print(f"\u274c Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
