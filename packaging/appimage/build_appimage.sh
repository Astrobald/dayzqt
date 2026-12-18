#!/usr/bin/env bash
# build_appimage.sh — Build a DayZQt AppImage from source.
#
# Usage: ./packaging/appimage/build_appimage.sh [VERSION]
#
# VERSION defaults to the version read from pyproject.toml.
#
# Steps:
#   1. Fresh venv + install editable package with [qt] extra
#   2. Install PyInstaller
#   3. PyInstaller onedir bundle of main.py (+ datas: i18n locales, resources)
#   4. Download linuxdeploy
#   5. Assemble AppDir (bin, desktop, icons)
#   6. linuxdeploy -> AppImage
#
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$PROJECT_DIR"

ENV_PYTHON="${ENV_PYTHON:-python3}"
VERSION="${1:-$($ENV_PYTHON -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])")}"
APPIMAGE_NAME="DayZQt-${VERSION}-x86_64.AppImage"
SPEC_FILE="packaging/appimage/dayzqt_pyinstaller.spec"
DIST_DIR="dist/dayzqt"
BUILD_DIR="build"

echo "==> DayZQt AppImage builder (v${VERSION})"

# ---- 0. Prerequisites -------------------------------------------------------
command -v "$ENV_PYTHON" >/dev/null 2>&1 || {
    echo "Error: $ENV_PYTHON not found" >&2
    exit 1
}

# ---- 1. Fresh venv + editable install ---------------------------------------
echo "==> Creating virtual environment and installing package..."
"$ENV_PYTHON" -m venv .venv-appimage
# shellcheck disable=SC1091
source .venv-appimage/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[qt]"
# Pin the runtime dependencies to the same versions shipped by the
# deb/rpm packages (requirements.txt is generated from pyproject.toml).
python -m pip install -r requirements.txt
python -m pip install pyinstaller
# Some wheels (e.g. PyQt6 .abi3.so) install without execute bits, which
# makes PyInstaller's ldd-based binary detection emit warnings. Fix the
# permissions for the next analysis run.
find .venv-appimage/lib -name "*.so" -exec chmod +x {} \;

# ---- 2. PyInstaller onedir bundle ------------------------------------------
echo "==> Running PyInstaller ($SPEC_FILE)..."
# Known-benign PyInstaller warnings on this step:
#   - "Ignoring icon; supported only on Windows and macOS": the icon is
#     deployed later by linuxdeploy (--icon-file below).
#   - ldd warnings for host system libraries (e.g. /usr/lib/libgcc_s.so.1):
#     the host may not grant execute permission on system files; analysis
#     still succeeds because PyInstaller reads (not executes) the binaries.
#   - "Unrecognised line of output ... from ldconfig": host ldconfig prints
#     a localized banner line PyInstaller does not parse.
rm -rf build dist AppDir
python -m PyInstaller "$SPEC_FILE" --distpath dist --workpath build

if [ ! -x "$DIST_DIR/dayzqt" ]; then
    echo "Error: PyInstaller bundle missing $DIST_DIR/dayzqt" >&2
    exit 1
fi

# ---- 3. Download linuxdeploy ------------------------------------
echo "==> Downloading linuxdeploy..."
mkdir -p .linuxdeploy-tools
cd .linuxdeploy-tools

# Tracks the moving 'continuous' release of linuxdeploy; bump by
# replacing the URL with a pinned release tag if reproducibility
# ever matters here.
LINUXDEPLOY_URL="https://github.com/linuxdeploy/linuxdeploy/releases/download/continuous/linuxdeploy-x86_64.AppImage"

if [ ! -x linuxdeploy-x86_64.AppImage ]; then
    curl -L --fail --retry 3 --connect-timeout 30 -o linuxdeploy-x86_64.AppImage "$LINUXDEPLOY_URL"
    chmod +x linuxdeploy-x86_64.AppImage
fi

cd "$PROJECT_DIR"

export APPDIR="$PROJECT_DIR/AppDir"

# ---- 4. Assemble AppDir ----------------------------------------------------
echo "==> Assembling AppDir..."
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" \
         "$APPDIR/usr/share/applications" \
         "$APPDIR/usr/share/icons/hicolor" \
         "$APPDIR/usr/share/metainfo" \
         "$APPDIR/usr/share/dayzqt"

# Copy the PyInstaller bundle into /usr/share/dayzqt
cp -r "$DIST_DIR/." "$APPDIR/usr/share/dayzqt/"
chmod -R u+w "$APPDIR/usr/share/dayzqt"
chmod +x "$APPDIR/usr/share/dayzqt/dayzqt"

# Wrapper script in /usr/bin -> resolves APPDIR, launches the bundle binary
cat > "$APPDIR/usr/bin/dayzqt" <<'EOF'
#!/bin/sh
# DayZQt AppImage wrapper: resolves the bundle directory relative to APPDIR.
# Wrapper lives in <AppDir>/usr/bin/, the bundle lives in <AppDir>/usr/share/dayzqt/
APPDIR="$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)"
exec "$APPDIR/usr/share/dayzqt/dayzqt" "$@"
EOF
chmod +x "$APPDIR/usr/bin/dayzqt"

# Desktop entry — named after the AppStream component id so that
# appimagetool's metainfo lookup (derived from the desktop-file
# basename) and appstreamcli's filename/id checks both pass.
cat > "$APPDIR/io.github.astrobald.dayzqt.desktop" <<'EOF'
[Desktop Entry]
Name=DayZQt
Comment=An open-source launcher for DayZ with server browser and mod management
Exec=dayzqt
Icon=dayzqt
Terminal=false
Type=Application
Categories=Game;
EOF

# AppStream metainfo (software-center integration, appimagetool validation)
cp packaging/appimage/io.github.astrobald.dayzqt.appdata.xml "$APPDIR/usr/share/metainfo/"

# Icons (hicolor layout)
if [ -d gui/resources/icons/hicolor ]; then
    cp -r gui/resources/icons/hicolor "$APPDIR/usr/share/icons/"
fi

# Also place a top-level icon for linuxdeploy to pick up:
if [ -f gui/resources/images/dayzqt_512.png ]; then
    cp gui/resources/images/dayzqt_512.png "$APPDIR/dayzqt.png"
fi

cd "$PROJECT_DIR"

# ---- 5. Build AppImage ------------------------------------------------------
echo "==> Building AppImage with linuxdeploy..."
# Note: the PyInstaller onedir bundle already contains the Qt plugins,
# system libraries and Qt runtime dependencies (via its hooks), so the
# linuxdeploy-qt plugin is not needed. linuxdeploy only embeds the AppRun
# runtime; the application itself runs from /usr/share/dayzqt.
# In containers without FUSE, linuxdeploy AppImages require extract-and-run.
export APPIMAGE_EXTRACT_AND_RUN=1
# NO_STRIP=1 prevents linuxdeploy from stripping binaries; needed because
# the bundle already embeds Qt/system libs and stripping can break them.
export NO_STRIP=1
# Known-benign linuxdeploy/appimagetool warnings on this step:
#   - "$NO_STRIP environment variable detected": expected, see above.
#   - "Could not find copyright files ... using dpkg-query": cosmetic,
#     no copyright metadata is shipped for the icon file.
# Remove any stale AppImage from a previous build so an old file does not
# mask a build failure. VERSION is exported so appimagetool names the output
# directly <Name>-<Version>-<arch>.AppImage.
rm -f DayZQt-*-x86_64.AppImage
export VERSION
.linuxdeploy-tools/linuxdeploy-x86_64.AppImage \
  --appdir "$APPDIR" \
  --desktop-file "$APPDIR/io.github.astrobald.dayzqt.desktop" \
  --icon-file gui/resources/images/dayzqt_512.png \
  --output appimage

if [ -f "$APPIMAGE_NAME" ]; then
    echo "==> AppImage built: $PWD/$APPIMAGE_NAME"
    ls -lh "$APPIMAGE_NAME"
else
    # linuxdeploy generates the AppImage named <Name>-x86_64.AppImage;
    # fall back to that name when VERSION does not embed in the filename.
    ACTUAL="$PWD/DayZQt-x86_64.AppImage"
    if [ -f "$ACTUAL" ]; then
        mv "$ACTUAL" "$APPIMAGE_NAME"
        echo "==> Renamed AppImage to $APPIMAGE_NAME"
        ls -lh "$APPIMAGE_NAME"
    else
        echo "Error: AppImage file not found ($APPIMAGE_NAME)" >&2
        exit 1
    fi
fi

echo "==> Done."