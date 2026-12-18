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
apt-get install -y --no-install-recommends \
    software-properties-common gnupg gpg-agent dirmngr \
    curl ca-certificates make \
    binutils file squashfs-tools \
    libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1 \
    fonts-liberation fonts-noto-color-emoji

# deadsnakes provides python3.12 on Ubuntu 22.04 (stock is 3.10).
add-apt-repository -y ppa:deadsnakes/ppa
apt-get install -y --no-install-recommends \
    python3.12 python3.12-venv python3.12-dev

python3.12 --version
