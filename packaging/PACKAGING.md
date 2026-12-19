# Packaging Guide

This document explains how DayZQt packages (.deb, .rpm, Arch, AppImage)
are built, both locally and through the GitHub Actions release workflow.
Packaging files live under `packaging/`:

- `packaging/arch/` — `PKGBUILD`, `PKGBUILD.template`, `.SRCINFO`
- `packaging/fedora/` — `dayzqt.spec`
- `packaging/debian/` — Debian metadata (`control`, `rules`, `changelog`, …)
- `packaging/appimage/` — PyInstaller spec, build script, AppStream metainfo

---

## Table of Contents

1. [CI Release Packages (GitHub Actions)](#ci-release-packages-github-actions)
2. [Prerequisites](#prerequisites)
3. [Debian Package (.deb)](#debian-package-deb)
4. [RPM Package (.rpm)](#rpm-package-rpm)
5. [Version Synchronization](#version-synchronization)
6. [AppImage](#appimage)

---

## CI Release Packages (GitHub Actions)

`.github/workflows/release-packages.yml` builds all four package formats
in clean containers (Arch `base-devel`, Ubuntu + debhelper, Fedora 45,
Ubuntu 22.04 for the AppImage)
whenever a GitHub Release is published, or on manual `workflow_dispatch`.

- The workflow rewrites `pyproject.toml` to the release tag version,
  then runs `scripts/update_version/update_version.py` to sync
  `packaging/arch/PKGBUILD`, `packaging/debian/changelog`, and
  `packaging/fedora/dayzqt.spec`.
- For release builds the PKGBUILD `pkgname` is switched from
  `dayzqt-git` to `dayzqt`.
- Built artifacts are uploaded as workflow artifacts
  (`arch-package`, `debian-package`, `fedora-packages`) and, when
  triggered by a published release (or `publish: true`), attached to
  the GitHub Release via `gh release upload`.
- `workflow_dispatch` accepts `tag`, `publish`, and `jobs`
  (`all` or a comma-separated subset: `arch,debian,fedora,appimage`).

The Makefile targets below (`make deb`, `make rpm`, `make pkg-local`,
`make appimage`) are the same commands the workflow runs inside each
container.

---

## Prerequisites

Before building packages, ensure you have the correct version synchronized across all packaging files:

`make requirements` additionally needs [uv](https://docs.astral.sh/uv/)
to regenerate the pinned `requirements*.txt` files.

```bash
# Verify version consistency
echo "pyproject.toml: $(grep '^version' pyproject.toml)"
echo "PKGBUILD:       $(grep '^pkgver' packaging/arch/PKGBUILD)"
echo "debian/changelog: $(head -1 packaging/debian/changelog)"
```

---

## Debian Package (.deb)

To build a Debian package under Arch Linux, you need to create an isolated Debian environment using `sbuild` or `pbuilder`.

### Option 1: Using sbuild (Recommended)

```bash
# 1. Install dependencies
sudo pacman -S sbuild debootstrap schroot

# 2. Create development chroot
sudo sbuild-createchroot --include=eatmydata,ccache unstable /tmp/chroot-unstable http://deb.debian.org/debian

# 3. Build the package
make deb
```

### Option 2: Using Docker/Podman

```bash
# 1. Create a Debian container and mount the project
podman run -it --rm -v $(pwd):/src debian:bookworm bash

# 2. Inside the container
cd /src
apt update && apt install -y python3 python3-pip rsync \
    devscripts debhelper dpkg-dev
make deb ENV_PYTHON=python3

# 3. The .deb file will be returned in the mounted volume
```

### Option 3: Manual chroot setup

```bash
# 1. Create minimal Debian environment
sudo debootstrap --arch=amd64 bookworm /var/lib/schroot/chroots/bookworm http://deb.debian.org/debian

# 2. Configure schroot
sudo sh -c 'echo "[bookworm]
type=directory
directory=/var/lib/schroot/chroots/bookworm
root=/var/lib/schroot/chroots/bookworm
personality=linux
" > /etc/schroot/chroot.d/bookworm.conf'

# 3. Build (make deb stages packaging/debian/ into the build tree)
schroot -c bookworm -u root -- apt update
schroot -c bookworm -u root -- mk-build-deps --install --remove packaging/debian/control
schroot -c bookworm -c /src make deb ENV_PYTHON=python3
```

### Verification

```bash
# Check the built package
ls -la ../dayzqt_*.deb
dpkg-deb -c ../dayzqt_*.deb
```

---

## RPM Package (.rpm)

To build an RPM package under Arch Linux, use `mock` to create a clean Fedora/CentOS build environment.

### Setup

```bash
# 1. Install dependencies
sudo pacman -S mock rpkg

# 2. Add user to mock group
sudo usermod -a -G mock $USER

# 3. Refresh group membership
newgrp mock
```

### Building

```bash
# Option 1: Using rpkg (Recommended)
rpkg build --nowait

# Option 2: Using mock directly
rpmbuild -ba packaging/fedora/dayzqt.spec --define "_topdir $(pwd)"

# Option 3: Via Makefile
make rpm
```

### Troubleshooting

```bash
# Check mock configurations
sudo ls -la /etc/mock/

# Clean mock cache
mock -r fedora-rawhide-x86_64 --scrub-all

# Check disk space
df -h /var/cache/mock
```

### Expected RPM location

After successful build, the RPM will be available in:
- `~/rpmbuild/RPMS/noarch/` (direct build)
- Current directory (Makefile build)

---

## Version Synchronization

Automatically synchronize version numbers across all packaging files:

```bash
# Run version update script
python scripts/update_version/update_version.py

# Or via Makefile
make update-version
```

This script reads the version from `pyproject.toml` and updates:
- `packaging/arch/PKGBUILD` → `pkgver=X.Y.Z`
- `packaging/debian/changelog` → `dayzqt (X.Y.Z-1) unstable`
- `packaging/fedora/dayzqt.spec` → `Version: X.Y.Z`
- `gui/main/about_dialog.py` → version is read dynamically from `pyproject.toml` (no manual edit required)

## AppImage

`make appimage` builds a portable AppImage via
`packaging/appimage/build_appimage.sh` (PyInstaller onedir bundle +
linuxdeploy). It requires FUSE or falls back to extract-and-run inside
containers. The GitHub workflow builds it in an `ubuntu:22.04`
container, which sets the glibc floor (Ubuntu 22.04+, Debian 12+,
Fedora 36+).

The container's system dependencies are installed by
`packaging/appimage/container-setup.sh`, shared between CI and local
reproduction — run the exact CI environment before pushing workflow
changes:

```bash
podman run --rm -v "$PWD":/src -w /src ubuntu:22.04 \
    bash packaging/appimage/container-setup.sh
# then, inside the same container style:
podman run --rm -v "$PWD":/src -w /src ubuntu:22.04 \
    bash -c "bash packaging/appimage/container-setup.sh && \
             make appimage PYTHON=python3.12 ENV_PYTHON=python3.12"
```