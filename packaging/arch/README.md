# Arch Linux packaging

Files:

- `PKGBUILD` — Arch build file (`pkgname=dayzqt-git`, `pkgver` kept in sync with
  the project, `depends`/`makedepends`, git source, `sha256sums=('SKIP')`,
  `conflicts`/`provides` for `dayzqt`).
- `PKGBUILD.template` — template with a `__PKGVER__` placeholder, used by
  `make pkgbuild` to create `PKGBUILD` when it does not exist yet.
- `.SRCINFO` — generated metadata for AUR; regenerate with `make srcinfo`
  (`makepkg --printsrcinfo`), do not edit by hand.

## Build

- `make pkgbuild` — create `PKGBUILD` from the template if missing (otherwise
  edit it manually).
- `make pkg` — build in a devtools chroot (`extra-x86_64-build`); requires the
  chroot to be prepared.
- `make pkg-local` — build on the host with `makepkg` (faster, no chroot).
- Manual: `makepkg -si` in this directory.

Output: `dayzqt-<pkgver>.pkg.tar.zst` in the project root. Validate metadata
and dependencies with `namcap`.

See the root [`../README.md`](../README.md) for prerequisites and version synchronization.