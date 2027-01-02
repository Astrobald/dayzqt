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
2. [CI-Local Package Builds (bubblewrap, no Docker)](#ci-local-package-builds-bubblewrap-no-docker)
3. [Prerequisites](#prerequisites)
4. [Arch Linux Package (.pkg.tar.zst)](#arch-linux-package-pkgtarzst)
5. [Debian Package (.deb)](#debian-package-deb)
6. [RPM Package (.rpm)](#rpm-package-rpm)
7. [Version Synchronization](#version-synchronization)
8. [AppImage](#appimage)

---

## CI Release Packages (GitHub Actions)

`.github/workflows/release-packages.yml` builds all four package formats
in clean containers (Arch `base-devel`, Ubuntu + debhelper, Fedora 45,
Ubuntu 22.04 for the AppImage)
whenever a GitHub Release is published, or on manual `workflow_dispatch`.

- The workflow rewrites `pyproject.toml` to the release tag version,
  then runs `scripts/update_version/update_version.py` to sync
  `packaging/arch/PKGBUILD`, `packaging/arch/.SRCINFO` (when `makepkg` is
  available), `packaging/debian/changelog`, `packaging/fedora/dayzqt.spec`,
  and `packaging/appimage/io.github.astrobald.dayzqt.appdata.xml`.
- For release builds the PKGBUILD `pkgname` is switched from
  `dayzqt-git` to `dayzqt`.
- Built artifacts are uploaded as workflow artifacts
  (`arch-package`, `debian-package`, `fedora-packages`, `appimage`) and,
  when triggered by a published release (or `publish: true`), attached to
  the GitHub Release via `gh release upload`.
- `workflow_dispatch` accepts `tag`, `publish`, and `jobs`
  (`all` or a comma-separated subset: `arch,debian,fedora,appimage`).

The Makefile targets below (`make deb`, `make rpm`, `make pkg-local`,
`make appimage`) are the same commands the workflow runs inside each
container.

---

## CI-Local Package Builds (bubblewrap, no Docker)

`scripts/ci-local/ci-local.sh` reproduces the CI package jobs locally
without Docker or Podman, using bubblewrap + user namespaces + official
rootfs images pulled from the Docker registry. Each flag extracts the same
release tag (`git archive`) into an isolated `/var/build` inside its
rootfs, syncs the version (`sync_tag_version`), builds the package, then
copies only the final artefact to the project root — zero pollution of
the working directory.

Intermediate files (`.venv-appimage`, `AppDir/`, `build/`,
`.linuxdeploy-tools/`, `dist/`, `*.egg-info`, `__pycache__`) stay confined
to the rootfs or a tmpfs.

### Usage

```bash
# Build the AppImage (default flag)
./scripts/ci-local/ci-local.sh --appimage

# Build everything and print a recap (name, size, SHA256)
./scripts/ci-local/ci-local.sh --all

# Build only one format
./scripts/ci-local/ci-local.sh --rpm
./scripts/ci-local/ci-local.sh --deb
./scripts/ci-local/ci-local.sh --pkg
```

### Makefile integration

```bash
make ci-local          # AppImage (default flag)
make ci-local-appimage
make ci-local-rpm      # Fedora RPM
make ci-local-deb      # Debian/Ubuntu DEB
make ci-local-pkg      # Arch PKG
make ci-local-all      # All four, with recap
```

### Requirements

- `bwrap`, `unshare` (user namespaces), `curl`, `python3`, `git`
- Network access to download rootfs images from Docker Hub

### Notes

In an unprivileged user namespace (non-root host user), some verification
steps (`dnf install`, `apt install ./deb`) run in "best-effort" mode because
the kernel blocks `chown` on files owned by other UIDs/GIDs (e.g. `cups`,
`man-db`). The package builds themselves work fine.

Resulting artefacts are copied to the project root:
- `DayZQt-*-x86_64.AppImage`
- `dayzqt-*.rpm`
- `dayzqt_*.deb`
- `dayzqt-*.pkg.tar.zst`

---

## Prerequisites

Before building packages, ensure you have the correct version synchronized across all packaging files:

`make requirements` additionally needs [uv](https://astral.sh)
to regenerate the pinned `requirements*.txt` files.

```bash
# Verify version consistency
echo "pyproject.toml:   $(grep '^version' pyproject.toml)"
echo "PKGBUILD:         $(grep '^pkgver' packaging/arch/PKGBUILD)"
echo "debian/changelog: $(head -1 packaging/debian/changelog)"
echo "dayzqt.spec:      $(grep '^Version:' packaging/fedora/dayzqt.spec)"
```

---

## Arch Linux Package (.pkg.tar.zst)

### Local Build

```bash
# 1. Install build dependencies
sudo pacman -S --needed base-devel pacman-contrib namcap \
    python-pip python-setuptools python-wheel

# 2. Build the package from the local working tree
make pkg-local

# 3. Validate package metadata and dependencies
namcap dayzqt-*.pkg.tar.zst
```

### Expected Package Location

The generated `.pkg.tar.zst` archive is placed in the project root directory.

---

## Debian Package (.deb)

To build a Debian package under Arch Linux, you need to create an isolated Debian environment using `sbuild` or a container.

### Option 1: Using sbuild (Recommended)

```bash
# 1. Install dependencies
sudo pacman -S sbuild debootstrap schroot

# 2. Create development chroot
sudo sbuild-createchroot --include=eatmydata,ccache unstable /tmp/chroot-unstable http://debian.org

# 3. Build the package
make deb
```

### Option 2: Using Docker/Podman

```bash
# 1. Create a Debian container and mount the project
podman run -it --rm -v "$(pwd)":/src debian:bookworm bash

# 2. Inside the container
cd /src
apt update && apt install -y python3 python3-pip python3-setuptools \
    python3-wheel pybuild-plugin-pyproject dh-python rsync \
    devscripts debhelper dpkg-dev
make deb ENV_PYTHON=python3

# 3. The .deb file will be returned in the mounted volume
```

### Option 3: Manual chroot setup

```bash
# 1. Create minimal Debian environment
sudo debootstrap --arch=amd64 bookworm /var/lib/schroot/chroots/bookworm http://debian.org

# 2. Configure schroot
sudo sh -c 'echo "[bookworm]
type=directory
directory=/var/lib/schroot/chroots/bookworm
root=/var/lib/schroot/chroots/bookworm
personality=linux
" > /etc/schroot/chroot.d/bookworm.conf'

# 3. Build (make deb stages packaging/debian/ into the build tree)
schroot -c bookworm -u root -- apt update
schroot -c bookworm -u root -d /src -- mk-build-deps --install --remove packaging/debian/control
schroot -c bookworm -d /src -- make deb ENV_PYTHON=python3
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
    bash -c "bash packaging/appimage/container-setup.sh && \
             make appimage PYTHON=python3.12 ENV_PYTHON=python3.12"
```
