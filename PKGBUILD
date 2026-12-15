# Auto-generated PKGBUILD template for dayzqt
# This file was created by 'make pkgbuild'
# Edit manually as needed for your Arch Linux packaging needs

# Maintainer: DayZQt Team
_pkgname=dayzqt
pkgname=dayzqt-git
pkgver=0.1.0b10
pkgrel=1
pkgdesc='An open-source launcher for DayZ with server browser and mod management'
arch=('any')
url='https://github.com/Astrobald/dayzqt'
license=('GPL-3.0-or-later')
conflicts=('dayzqt')
provides=('dayzqt')
depends=(
    'python>=3.12'
    'hicolor-icon-theme'
    'python-aiofiles'
    'python-aiohttp'
    'python-cryptography'
    'python-keyring'
    'python-maxminddb'
    'python-psutil'
    'python-pyqt6'
    'python-pyqt6-sip'
    'python-qasync'
    'python-requests'
    'python-vdf'
)
optdepends=(
    'steam: required for mod downloads, installed mod detection, and game launch (Flatpak users: com.valvesoftware.Steam)'
)
makedepends=(
    'python-setuptools'
    'python-pip'
    'python-wheel'
)
source=("${_pkgname}::git+https://github.com/Astrobald/dayzqt.git")
sha256sums=('SKIP')

pkgver() {
    cd "${srcdir}/${_pkgname}-${pkgver}" 2>/dev/null \
        || cd "${srcdir}/${_pkgname}" 2>/dev/null || return 1
    local v
    v=$(git describe --tags --always 2>/dev/null \
        | sed 's/^v//;s/\([^-]*-g\)/r\1/;s/-/./g')
    echo "${v:-$pkgver}"
}

package() {
    cd "${srcdir}/${_pkgname}-${pkgver}" 2>/dev/null \
        || cd "${srcdir}/${_pkgname}" || return 1

    # Install Python package with --no-deps.
    # Use the absolute system interpreter so a dev venv on PATH cannot
    # leak its path into the generated console-script shebang.
    /usr/bin/python3 -m pip install --root="${pkgdir}" --prefix=/usr --no-deps --ignore-installed --no-warn-script-location .

    # Remove __pycache__ directories from the package
    find "${pkgdir}" -type d -name "__pycache__" -exec rm -rf {} +

    # Remove direct_url.json to avoid $srcdir reference
    find "${pkgdir}" -type f -name "direct_url.json" -delete

    # The setuptools entry point already provides /usr/bin/dayzqt.
    # Install desktop file
    install -d "${pkgdir}/usr/share/applications"
    cat > "${pkgdir}/usr/share/applications/dayzqt.desktop" <<EOF
[Desktop Entry]
Name=DayZQt
Comment=An open-source launcher for DayZ with server browser and mod management
Exec=dayzqt
Icon=dayzqt
Terminal=false
Type=Application
Categories=Game;
EOF

    # Install application icons (multi-resolution)
    if [ -d "gui/resources/icons/hicolor" ]; then
        install -d "${pkgdir}/usr/share/icons"
        cp -r gui/resources/icons/hicolor "${pkgdir}/usr/share/icons/"
    else
        # Fallback: install the source image as a single icon
        install -Dm644 gui/resources/images/dayzqt_512.png \
            "${pkgdir}/usr/share/icons/hicolor/512x512/apps/dayzqt.png"
    fi


    # Install license file
    install -Dm644 LICENSE "${pkgdir}/usr/share/licenses/${pkgname}/LICENSE"
}
