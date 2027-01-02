# AppImage packaging

Files:

- `build_appimage.sh [VERSION]` — builds a portable AppImage: fresh venv +
  editable install (`[qt]`), PyInstaller onedir bundle (datas: `pyproject.toml`,
  i18n locales, `core/data`, resources, vendor licenses), linuxdeploy,
  AppDir assembly, then appimagetool. Output:
  `DayZQt-<VERSION>-x86_64.AppImage` in the project root. Requires FUSE, or
  `APPIMAGE_EXTRACT_AND_RUN=1` (containers).
- `container-setup.sh` — installs the system dependencies for an Ubuntu 22.04
  build (glibc 2.35 floor); root-required and idempotent. Used by the release
  workflow and by local Podman reproduction.
- `dayzqt_pyinstaller.spec` — PyInstaller onedir bundle configuration.
- `io.github.astrobald.dayzqt.appdata.xml` — AppStream metainfo (release
  version/date) embedded into the AppImage.

## Build

- `make appimage` — runs `build_appimage.sh` (or call the script directly).
- CI builds in an `ubuntu:22.04` container using `container-setup.sh`; see the
  container reproduction in the root [`../README.md`](../README.md) (AppImage section).

Clean build artifacts with `make appimage-clean`.