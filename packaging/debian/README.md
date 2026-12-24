# Debian packaging

Files:

- `control` — binary package metadata, dependencies and build dependencies.
- `rules` — debhelper rules: `dh $@ --with python3 --buildsystem=pybuild`, plus
  overrides (`--no-guessing-deps`, skip the upstream test suite in headless
  builds, install the hicolor icon theme and a desktop entry).
- `changelog` — Debian changelog; the first entry is the version checked by
  `check_version_sync`.
- `copyright` — licensing.
- `dayzqt.lintian-overrides` — lintian exceptions.

## Build

An isolated Debian environment is required (sbuild, container, or manual chroot):

- `make deb` — stages `packaging/debian/` into the build tree and runs the
  build; or use sbuild / Docker / manual chroot as described in the root
  [`../README.md`](../README.md) (Debian section).

Produces a `dayzqt_*.deb`; verify with `dpkg-deb -c` (see the root README).

See [`../README.md`](../README.md) for the full sbuild/Docker/chroot options and prerequisites.