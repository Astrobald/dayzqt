#!/usr/bin/env bash
# Install the system dependencies needed to build the AppImage inside an
# Ubuntu 22.04 container (glibc 2.35 floor — see release-packages.yml).
#
# Used by:
#   - .github/workflows/release-packages.yml (appimage job)
#   - local reproduction: podman run --rm -v "$PWD":/src -w /src \
#       ubuntu:22.04 bash packaging/appimage/container-setup.sh
#
# Requires root (apt-get). Idempotent: safe to re-run.
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get install -y --no-install-recommends software-properties-common gnupg gpg-agent dirmngr

# Some runtime libraries (e.g. libxcb-cursor0) live in universe.
add-apt-repository -y universe

apt-get install -y --no-install-recommends \
    curl ca-certificates make \
    binutils file squashfs-tools \
    libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1 \
    fonts-liberation fonts-noto-color-emoji \
    libgtk-3-0 libatk1.0-0 libatk-bridge2.0-0 libatspi2.0-0 \
    libgdk-pixbuf-2.0-0 libcairo2 libpango-1.0-0 libpangocairo-1.0-0 \
    libpangoft2-1.0-0 libpixman-1-0 libdatrie1 libfribidi0 \
    libgraphite2-3 libharfbuzz0b libthai0 libepoxy0 \
    libjson-glib-1.0-0 libcloudproviders0 libbrotli1 libncursesw6 \
    libxml2 libseccomp2 \
    libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 \
    libxcb-keysyms1 libxcb-randr0 libxcb-render0 libxcb-render-util0 \
    libxcb-shape0 libxcb-shm0 libxcb-sync1 libxcb-util1 \
    libxcb-xfixes0 libxcb-xkb1 \
    libx11-6 libx11-xcb1 libxcb1 libxcomposite1 libxcursor1 \
    libxdamage1 libxext6 libxfixes3 libxinerama1 libxi6 \
    libxrandr2 libxrender1 libxss1

# deadsnakes provides python3.12 on Ubuntu 22.04 (stock is 3.10).
add-apt-repository -y ppa:deadsnakes/ppa
apt-get install -y --no-install-recommends \
    python3.12 python3.12-venv python3.12-dev

python3.12 --version
