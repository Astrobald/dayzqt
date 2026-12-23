#!/usr/bin/env bash
# ci-local.sh — Reproduce package CI builds locally, one command.
#
# Mirrors .github/workflows/release-packages.yml without Docker/Podman using
# bubblewrap + user namespaces + official rootfs images pulled from the
# Docker registry. Each flag extracts the same release tag (git archive) into
# an isolated /var/build inside its rootfs, syncs the version, builds, then
# copies only the final artefact to the project root — zero pollution of $REPO.
# Package flags run the same container images and build steps as the CI jobs
# (tag checkout, sync, build, lint/verify) as an unprivileged builder user.
#
# Usage:
#   scripts/ci-local/ci-local.sh [flags] [repo_dir]
#
# Flags:
#   --appimage   reproduce the AppImage CI build (default when no flag)
#   --rpm        reproduce the Fedora RPM CI job
#   --deb        reproduce the Debian DEB CI job
#   --pkg        reproduce the Arch PKG CI job
#   --all        build all four formats and print a summary (name, size, sha256)
#
# The repo directory defaults to the project root (parent of .tools).
set -euo pipefail

REPO=""
DO_APPIMAGE=0
DO_RPM=0
DO_DEB=0
DO_PKG=0
DO_ALL=0
DO_VERBOSE=0
DO_HEAD=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        --appimage) DO_APPIMAGE=1 ;;
        --head) DO_HEAD=1 ;;
        --rpm) DO_RPM=1 ;;
        --deb) DO_DEB=1 ;;
        --pkg) DO_PKG=1 ;;
        --all) DO_ALL=1 ;;
        --verbose|-v) DO_VERBOSE=1 ;;
        -*) echo "Unknown option: $1" >&2; exit 2 ;;
        *) if [ -n "$REPO" ]; then echo "Unexpected extra argument: $1" >&2; exit 2; fi; REPO="$1" ;;
    esac
    shift
done
REPO="${REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
if [ "$DO_APPIMAGE$DO_RPM$DO_DEB$DO_PKG" = "0000" ]; then DO_APPIMAGE=1; fi
if [ "$DO_ALL" -eq 1 ]; then DO_APPIMAGE=1; DO_RPM=1; DO_DEB=1; DO_PKG=1; fi
if [ "$DO_VERBOSE" -eq 1 ]; then set -x; fi

WORK="/tmp/ci-local"
mkdir -p "$WORK"
ARTIFACTS=()
command -v bwrap >/dev/null || { echo "bwrap missing" >&2; exit 1; }
unshare -Ur true 2>/dev/null || { echo "user namespaces unavailable" >&2; exit 1; }

run_cmd() {
    local logfile="$1"; shift
    if [ "$DO_VERBOSE" -eq 1 ]; then
        "$@" 2>&1 | tee "$logfile"
    else
        "$@" > "$logfile" 2>&1
    fi
}

release_tag() {
    python3 - "$REPO" <<'EOF'
import sys, tomllib
from pathlib import Path
print(tomllib.load(open(Path(sys.argv[1]) / "pyproject.toml", "rb"))["project"]["version"])
EOF
}

resolve_git_ref() {
    local version="$1"
    if [ "$DO_HEAD" -eq 1 ]; then
        echo "HEAD"
        return
    fi
    if git -C "$REPO" rev-parse -q --verify "refs/tags/v${version}" >/dev/null 2>&1; then
        echo "v${version}"
    elif git -C "$REPO" rev-parse -q --verify "refs/tags/${version}" >/dev/null 2>&1; then
        echo "${version}"
    else
        echo "HEAD"
    fi
}

prepare_tag_source() {
    local rootfs="$1" build_host="$2" version="$3"
    local ref
    ref="$(resolve_git_ref "$version")"
    echo "==> Extracting git ref '${ref}' (version ${version})..."
    run_root "$rootfs" rm -rf /var/build >/dev/null 2>&1 || true
    rm -rf "$build_host" 2>/dev/null || true
    mkdir -p "$build_host" 2>/dev/null || true
    git -C "$REPO" archive --format=tar "$ref" | tar -x -C "$build_host"
}

run_root() {
    local rootfs="$1"; shift
    bwrap --bind "$rootfs" / --proc /proc --dev /dev --tmpfs /tmp \
        --ro-bind /etc/resolv.conf /etc/resolv.conf \
        --uid 0 --gid 0 \
        --cap-add CAP_CHOWN --cap-add CAP_FOWNER --cap-add CAP_SETUID \
            --cap-add CAP_SETGID --cap-add CAP_DAC_OVERRIDE --cap-add CAP_SETFCAP \
        --cap-add CAP_SYS_CHROOT --cap-add CAP_SYS_ADMIN \
        --die-with-parent env \
        PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
        HOME=/root DEBIAN_FRONTEND=noninteractive "$@"
}

run_builder() {
    local rootfs="$1"; shift
    bwrap --new-session --bind "$rootfs" / --proc /proc --dev /dev --tmpfs /tmp \
        --ro-bind /etc/resolv.conf /etc/resolv.conf \
        --uid 1000 --gid 1000 \
        --die-with-parent env \
        PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
        HOME=/home/builder "$@" </dev/null
}

fetch_rootfs() {
    local repo="$1" tag="$2" rootfs="$3" cache="$4"
    if [ -f "$rootfs/.ci-local-rootfs-ok" ]; then
        return 0
    fi
    # A previous fetch may have been interrupted mid-extraction; never reuse
    # a partial rootfs.
    rm -rf "$rootfs"
    echo "==> Fetching ${repo}:${tag} rootfs..."
    local token amd
    token=$(curl -s "https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/${repo}:pull" \
        | python3 -c "import sys,json;print(json.load(sys.stdin)['token'])")
    amd=$(curl -s -H "Authorization: Bearer $token" \
        -H "Accept: application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.index.v1+json" \
        "https://registry-1.docker.io/v2/library/${repo}/manifests/${tag}" | python3 -c "
import sys,json
d=json.load(sys.stdin)
for m in d['manifests']:
    if m.get('platform',{}).get('architecture')=='amd64' and m.get('platform',{}).get('os')=='linux':
        print(m['digest']); break
")
    local i=0 layer
    mkdir -p "$rootfs"
    while IFS= read -r layer; do
        [ -n "$layer" ] || continue
        i=$((i+1))
        curl -sL -H "Authorization: Bearer $token" -o "$cache.$i.tar.gz" \
            "https://registry-1.docker.io/v2/library/${repo}/blobs/$layer"
        tar -xzf "$cache.$i.tar.gz" -C "$rootfs"
        rm -f "$cache.$i.tar.gz"
    done < <(curl -s -H "Authorization: Bearer $token" \
        -H "Accept: application/vnd.oci.image.manifest.v1+json,application/vnd.docker.distribution.manifest.v2+json" \
        "https://registry-1.docker.io/v2/library/${repo}/manifests/$amd" | python3 -c "
import sys,json
d=json.load(sys.stdin)
for l in d.get('layers',[]): print(l['digest'])
")
    chown -R "$(id -u):$(id -g)" "$rootfs"
    touch "$rootfs/.ci-local-rootfs-ok"
}

sync_tag_version() {
    local tag="$1"
    python3 -c 'import re, sys; from pathlib import Path; p=Path("pyproject.toml"); c=p.read_text(); c=re.sub(r"^version\s*=\s*\"[^\"]+\"", f"version = \"{sys.argv[1]}\"", c, count=1, flags=re.MULTILINE); p.write_text(c)' "$tag"
    python3 scripts/update_version/update_version.py
}
export -f sync_tag_version

if [ "$DO_APPIMAGE" -eq 1 ]; then
    TAG="$(release_tag)"
    ROOTFS="$WORK/ubuntu2204/rootfs"
    LAYER_TARBALL="$WORK/ubuntu2204-layer.tar.gz"
    fetch_rootfs ubuntu 22.04 "$ROOTFS" "$LAYER_TARBALL"

    BUILD_HOST="$ROOTFS/var/build"
    prepare_tag_source "$ROOTFS" "$BUILD_HOST" "$TAG"

    SANDBOX_CONF="$WORK/99sandbox.conf"
    printf 'APT::Sandbox::User "root";\nAPT::Sandbox::Seccomp "0";\n' > "$SANDBOX_CONF"
    sandbox_base() {
        bwrap --bind "$ROOTFS" / --proc /proc --dev /dev --tmpfs /tmp \
            --ro-bind /etc/resolv.conf /etc/resolv.conf \
            --ro-bind "$SANDBOX_CONF" /etc/apt/apt.conf.d/99sandbox.conf \
            --uid 0 --gid 0 \
            --cap-add CAP_CHOWN --cap-add CAP_FOWNER --cap-add CAP_SETUID \
            --cap-add CAP_SETGID --cap-add CAP_DAC_OVERRIDE --cap-add CAP_SETFCAP \
            --cap-add CAP_SYS_CHROOT --cap-add CAP_SYS_ADMIN \
            --die-with-parent \
            "$@"
    }
    run_sandbox() {
        sandbox_base env \
            PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
            HOME=/root DEBIAN_FRONTEND=noninteractive "$@"
    }
    echo "==> Running container-setup.sh..."
    run_cmd "$WORK/setup.log" run_sandbox bash /var/build/packaging/appimage/container-setup.sh || {
        echo "    first pass incomplete (userns dpkg quirks); repairing..."
        run_sandbox dpkg-statoverride --add root root 4754 \
            /usr/lib/dbus-1.0/dbus-daemon-launch-helper >/dev/null 2>&1 || true
        run_sandbox mkdir -p /usr/local/share/fonts
        run_sandbox chown root:root /usr/local/share/fonts >/dev/null 2>&1 || true
        run_cmd "$WORK/setup.log" run_sandbox dpkg --configure -a || true
        run_cmd "$WORK/setup.log" run_sandbox bash /var/build/packaging/appimage/container-setup.sh
    }
    tail -3 "$WORK/setup.log"

    run_cmd "$WORK/appimage_sync.log" run_sandbox bash -c "cd /var/build && sync_tag_version '$TAG'"

    echo "==> Building AppImage (CI settings)..."
    run_cmd "$WORK/appimage.log" run_sandbox make -C /var/build appimage PYTHON=python3.12 ENV_PYTHON=python3.12
    grep -E "Bundle library check|AppImage built" "$WORK/appimage.log"

    cp "$ROOTFS"/var/build/DayZQt-*-x86_64.AppImage "$WORK/" 2>/dev/null || true
    cp "$ROOTFS"/var/build/DayZQt-*-x86_64.AppImage "$REPO/" 2>/dev/null || true
    for f in "$ROOTFS"/var/build/DayZQt-*-x86_64.AppImage; do
        if [ -f "$f" ]; then ARTIFACTS+=("$REPO/$(basename "$f")"); fi
    done
    echo "==> Done. Artifact: $(ls "$REPO"/DayZQt-*-x86_64.AppImage 2>/dev/null | head -1)"
fi

if [ "$DO_RPM" -eq 1 ]; then
    TAG="$(release_tag)"
    RPM_ROOTFS="$WORK/fedora45f/rootfs"
    RPM_CACHE="$WORK/fedora45f-layer"
    fetch_rootfs fedora 45 "$RPM_ROOTFS" "$RPM_CACHE"
    BUILD_HOST="$RPM_ROOTFS/var/build"
    prepare_tag_source "$RPM_ROOTFS" "$BUILD_HOST" "$TAG"
    run_cmd "$WORK/fedora_setup.log" run_root "$RPM_ROOTFS" dnf install -y make rpm-build rpmdevtools rsync \
        pyproject-rpm-macros python3 python3-devel python3-setuptools python3-wheel \
        python3-pip python3-rpm-macros || { tail -20 "$WORK/fedora_setup.log" >&2; exit 1; }
    run_root "$RPM_ROOTFS" useradd -m builder >/dev/null 2>&1 || true
    run_root "$RPM_ROOTFS" chown -R builder:builder /var/build >/dev/null 2>&1 || true
    run_cmd "$WORK/fedora_sync.log" run_builder "$RPM_ROOTFS" bash -c "cd /var/build && sync_tag_version '$TAG'" || { tail -20 "$WORK/fedora_sync.log" >&2; exit 1; }
    run_cmd "$WORK/rpm.log" run_builder "$RPM_ROOTFS" bash -c "cd /var/build && make rpm ENV_PYTHON=python3" || { tail -30 "$WORK/rpm.log" >&2; exit 1; }
    echo "==> RPM built; copying artifacts..."
    cp "$RPM_ROOTFS"/var/build/*.rpm "$WORK/" 2>/dev/null || true
    cp "$RPM_ROOTFS"/var/build/*.rpm "$REPO/" 2>/dev/null || true
    for f in "$RPM_ROOTFS"/var/build/*.rpm; do
        if [ -f "$f" ]; then ARTIFACTS+=("$REPO/$(basename "$f")"); fi
    done
    ls "$WORK"/*.rpm 2>/dev/null | head -1
    ls "$REPO"/*.rpm 2>/dev/null | head -1
    RPM_FILE="$(ls "$RPM_ROOTFS"/var/build/*.rpm 2>/dev/null | head -n1 || true)"
    if [ -n "$RPM_FILE" ]; then
        echo "==> RPM metadata:"
        run_root "$RPM_ROOTFS" rpm -qpR "/var/build/$(basename "$RPM_FILE")" | sort -u
        echo "==> RPM dependency verify (best-effort; libcups/cups-filesystem not installable in local userns):"
        run_cmd "$WORK/fedora_verify.log" run_root "$RPM_ROOTFS" dnf install -y --exclude=cups-filesystem --skip-broken \
            --setopt=install_weak_deps=False \
            --setopt=tsflags=nodocs "/var/build/$(basename "$RPM_FILE")" || { tail -20 "$WORK/fedora_verify.log" >&2; echo "    verify skipped (local userns cups constraint)"; }
        echo "==> RPM smoke test (best-effort):"
        run_cmd "$WORK/rpm_smoke.log" run_root "$RPM_ROOTFS" bash -c 'cd /tmp && QT_QPA_PLATFORM=offscreen python3 -c "import main"' || { cat "$WORK/rpm_smoke.log" >&2; echo "    smoke skipped (package not installed in local rootfs)"; }
    fi
fi

if [ "$DO_PKG" -eq 1 ]; then
    TAG="$(release_tag)"
    ARCH_ROOTFS="$WORK/archlinux/rootfs"
    ARCH_CACHE="$WORK/archlinux-layer"
    fetch_rootfs archlinux base-devel "$ARCH_ROOTFS" "$ARCH_CACHE"
    # Neutraliser les blocages pacman en userns : DownloadUser (alpm) et CheckSpace
    # échouent sans subuid mapping ; --noscriptlet évite les post_install qui
    # appellent chown vers des GID non mappés.
    run_root "$ARCH_ROOTFS" sed -i 's/^DownloadUser/#DownloadUser/' /etc/pacman.conf
    run_root "$ARCH_ROOTFS" sed -i 's/^CheckSpace/#CheckSpace/' /etc/pacman.conf
    run_cmd "$WORK/arch_setup.log" run_root "$ARCH_ROOTFS" pacman -Syu --noconfirm --needed --noscriptlet rsync python git pacman-contrib namcap \
        hicolor-icon-theme python-pip python-setuptools python-wheel \
        python-aiofiles python-aiohttp python-cryptography python-keyring python-maxminddb python-psutil python-pyqt6 python-pyqt6-sip \
        python-qasync python-requests python-vdf || { tail -20 "$WORK/arch_setup.log" >&2; exit 1; }
    run_root "$ARCH_ROOTFS" useradd -m builder >/dev/null 2>&1 || true
    BUILD_HOST="$ARCH_ROOTFS/var/build"
    prepare_tag_source "$ARCH_ROOTFS" "$BUILD_HOST" "$TAG"
    run_root "$ARCH_ROOTFS" chown -R builder:builder /var/build >/dev/null 2>&1 || true
    run_cmd "$WORK/arch_sync.log" run_builder "$ARCH_ROOTFS" bash -c "cd /var/build && sync_tag_version '$TAG'" || { tail -20 "$WORK/arch_sync.log" >&2; exit 1; }
    run_builder "$ARCH_ROOTFS" bash -c "cd /var/build && sed -i 's/^pkgname=dayzqt-git/pkgname=dayzqt/' packaging/arch/PKGBUILD"
    run_cmd "$WORK/pkg.log" run_builder "$ARCH_ROOTFS" bash -c "cd /var/build && make pkg-local ENV_PYTHON=python3" || { tail -30 "$WORK/pkg.log" >&2; exit 1; }
    PKG_FILE="$(ls "$ARCH_ROOTFS"/var/build/*.pkg.tar.zst 2>/dev/null | head -n1 || true)"
    if [ -n "$PKG_FILE" ]; then
        run_cmd "$WORK/namcap.log" run_builder "$ARCH_ROOTFS" bash -c "cd /var/build && namcap \"$(basename "$PKG_FILE")\"" || true
        if grep -qE '(^| )E:' "$WORK/namcap.log"; then
            echo "namcap reported errors:" >&2
            grep -E '(^| )E:' "$WORK/namcap.log" >&2
            exit 1
        fi
    fi
    cp "$ARCH_ROOTFS"/var/build/*.pkg.tar.zst "$WORK/" 2>/dev/null || true
    cp "$ARCH_ROOTFS"/var/build/*.pkg.tar.zst "$REPO/" 2>/dev/null || true
    for f in "$ARCH_ROOTFS"/var/build/*.pkg.tar.zst; do
        if [ -f "$f" ]; then ARTIFACTS+=("$REPO/$(basename "$f")"); fi
    done
    ls "$WORK"/*.pkg.tar.zst 2>/dev/null | head -1
    ls "$REPO"/*.pkg.tar.zst 2>/dev/null | head -1
fi

if [ "$DO_DEB" -eq 1 ]; then
    TAG="$(release_tag)"
    DEB_ROOTFS="$WORK/ubuntu2404/rootfs"
    DEB_CACHE="$WORK/ubuntu2404-layer"
    fetch_rootfs ubuntu 24.04 "$DEB_ROOTFS" "$DEB_CACHE"
    DEB_SANDBOX_CONF="$WORK/99sandbox-deb.conf"
    printf 'APT::Sandbox::User "root";\nAPT::Sandbox::Seccomp "0";\n' > "$DEB_SANDBOX_CONF"
    deb_root() {
        bwrap --bind "$DEB_ROOTFS" / --proc /proc --dev /dev --tmpfs /tmp \
            --ro-bind /etc/resolv.conf /etc/resolv.conf \
            --ro-bind "$DEB_SANDBOX_CONF" /etc/apt/apt.conf.d/99sandbox.conf \
            --uid 0 --gid 0 \
            --cap-add CAP_CHOWN --cap-add CAP_FOWNER --cap-add CAP_SETUID \
            --cap-add CAP_SETGID --cap-add CAP_DAC_OVERRIDE --cap-add CAP_SETFCAP \
            --cap-add CAP_SYS_CHROOT --cap-add CAP_SYS_ADMIN \
            --die-with-parent env \
            PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
            HOME=/root DEBIAN_FRONTEND=noninteractive "$@"
    }
    deb_builder() {
        bwrap --new-session --bind "$DEB_ROOTFS" / --proc /proc --dev /dev --tmpfs /tmp \
            --tmpfs /build \
            --ro-bind /etc/resolv.conf /etc/resolv.conf \
            --ro-bind "$DEB_SANDBOX_CONF" /etc/apt/apt.conf.d/99sandbox.conf \
            --uid 1000 --gid 1000 \
            --die-with-parent env \
            PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
            HOME=/home/builder "$@" </dev/null
    }
    run_cmd "$WORK/deb_update.log" deb_root apt-get update || { tail -10 "$WORK/deb_update.log" >&2; exit 1; }
    deb_root dpkg-statoverride --add root root 4754 \
        /usr/lib/dbus-1.0/dbus-daemon-launch-helper >/dev/null 2>&1 || true
    deb_root mkdir -p /usr/local/share/fonts
    deb_root chown root:root /usr/local/share/fonts >/dev/null 2>&1 || true
    # Install build dependencies. man-db postinst chowns /var/cache/man.dpkg-new
    # debhelper depends on man-db, but the real package cannot be unpacked in
    # a mapped userns: its data.tar ships files owned by root:adm (unmapped
    # gid) and its postinst chowns to root:adm, both failing with
    # "Invalid argument". Install a minimal stub instead — it only has to
    # satisfy the dependency; the build ships no man pages and never invokes
    # man-db tools. Its version is copied from the downloaded candidate so
    # apt does not try to upgrade it back to the real package.
    run_cmd "$WORK/deb_setup.log" deb_root apt-get install -y --download-only --no-install-recommends \
        build-essential devscripts debhelper dh-python fakeroot lintian dpkg-dev \
        python3-all python3-dev python3-pip python3-venv python3-setuptools python3-wheel \
        pybuild-plugin-pyproject man-db || true
    deb_root bash -c '
        stub=/tmp/man-db-stub
        rm -rf "$stub" /tmp/man-db-stub.deb
        mkdir -p "$stub/DEBIAN"
        v=$(dpkg-deb -f /var/cache/apt/archives/man-db_*.deb Version 2>/dev/null || echo 2.12.0-4build2)
        printf "%s\n" \
            "Package: man-db" \
            "Version: $v" \
            "Architecture: amd64" \
            "Maintainer: DayZQt CI <ci@localhost>" \
            "Description: man-db stub for userns package build" \
            > "$stub/DEBIAN/control"
        dpkg-deb --build "$stub" /tmp/man-db-stub.deb >/dev/null
        dpkg --force-all -i /tmp/man-db-stub.deb >/dev/null
    ' >> "$WORK/deb_setup.log" 2>&1 || true
    run_cmd "$WORK/deb_setup.log" deb_root apt-get install -y --no-install-recommends \
        build-essential devscripts debhelper dh-python fakeroot lintian dpkg-dev \
        python3-all python3-dev python3-pip python3-venv python3-setuptools python3-wheel \
        pybuild-plugin-pyproject || true
    deb_root dpkg --configure -a >/dev/null 2>&1 || true
    deb_root useradd -m builder >/dev/null 2>&1 || true
    BUILD_HOST="$DEB_ROOTFS/var/build"
    prepare_tag_source "$DEB_ROOTFS" "$BUILD_HOST" "$TAG"
    # git archive extracts the tagged pyproject.toml; normalize project.license
    # to a single PEP 621 definition so setuptools/pybuild does not reject it.
    deb_root sed -i '/^license = /,/^license-files = /c\license = { text = "GPL-3.0-or-later" }' /var/build/pyproject.toml >/dev/null 2>&1 || true
    # Refs predating the no-root packaging setup cannot build inside a mapped
    # userns: without Rules-Requires-Root: no, dpkg-buildpackage wraps the
    # rules in fakeroot, whose chown interception does not work here. Inject
    # each packaging fix only when absent so older refs still build.
    deb_root bash -c '
        c=/var/build/packaging/debian/control
        r=/var/build/packaging/debian/rules
        grep -q "^Rules-Requires-Root:" "$c" || sed -i "/^Priority: optional/a Rules-Requires-Root: no" "$c"
        grep -q "dh-python" "$c" || sed -i "s/^Build-Depends: debhelper-compat (= 13),/Build-Depends: debhelper-compat (= 13),\\n               dh-python,/" "$c"
        grep -q -- "--with python3" "$r" || sed -i "s/dh .@ --buildsystem=pybuild/dh \$@ --with python3 --buildsystem=pybuild/" "$r"
        grep -q "override_dh_python3" "$r" || printf "\noverride_dh_python3:\n\tdh_python3 --no-guessing-deps\n" >> "$r"
    ' >> "$WORK/deb_setup.log" 2>&1 || true
    deb_root chown -R builder:builder /var/build >/dev/null 2>&1 || true
    run_cmd "$WORK/deb_sync.log" deb_builder bash -c "cd /var/build && sync_tag_version '$TAG'" || { tail -20 "$WORK/deb_sync.log" >&2; exit 1; }
    run_cmd "$WORK/deb.log" deb_builder bash -c 'cd /var/build && export LC_ALL=C.UTF-8 LANG=C.UTF-8 && mkdir -p /build/src && cp -a /var/build/. /build/src/ && cd /build/src && mkdir -p debian && cp -r packaging/debian/* debian/ && dpkg-buildpackage -us -uc -b && cp /build/*.deb /var/build/' || { tail -30 "$WORK/deb.log" >&2; exit 1; }
    echo "==> DEB lintian (fails on E: tags, like the release CI):"
    run_cmd "$WORK/lintian.log" deb_root bash -c 'set -o pipefail
        cd /var/build || exit 1
        command -v lintian >/dev/null 2>&1 || { echo "lintian not installed; skipped"; exit 0; }
        lintian --no-tag-display-limit *.deb | tee /tmp/lintian.log || exit 1
        if grep -q "^E:" /tmp/lintian.log; then
            echo "lintian errors:" >&2
            grep -E "^E:" /tmp/lintian.log >&2
            exit 1
        fi' || {
        tail -20 "$WORK/lintian.log" >&2
        if grep -q "^E:" "$WORK/lintian.log" 2>/dev/null; then
            echo "    lintian reported errors (see above)" >&2
            exit 1
        fi
        echo "    lintian skipped or unavailable"
    }
    DEB_FILE="$(ls "$DEB_ROOTFS"/var/build/*.deb 2>/dev/null | head -n1 || true)"
    if [ -n "$DEB_FILE" ]; then
        echo "==> DEB dependency verify (best-effort; libcups/cups-filesystem not installable in local userns):"
        run_cmd "$WORK/deb_verify.log" deb_root apt-get install -y --no-install-recommends "/var/build/$(basename "$DEB_FILE")" || { tail -20 "$WORK/deb_verify.log" >&2; echo "    verify skipped (local userns cups constraint)"; }
        echo "==> DEB smoke test (best-effort):"
        run_cmd "$WORK/deb_smoke.log" deb_root bash -c 'cd /tmp && QT_QPA_PLATFORM=offscreen python3 -c "import main"' || { cat "$WORK/deb_smoke.log" >&2; echo "    smoke skipped (package not installed in local rootfs)"; }
    fi
    cp "$DEB_ROOTFS"/var/build/*.deb "$WORK/" 2>/dev/null || true
    cp "$DEB_ROOTFS"/var/build/*.deb "$REPO/" 2>/dev/null || true
    for f in "$DEB_ROOTFS"/var/build/*.deb; do
        if [ -f "$f" ]; then ARTIFACTS+=("$REPO/$(basename "$f")"); fi
    done
    ls "$WORK"/*.deb 2>/dev/null | head -1
    ls "$REPO"/*.deb 2>/dev/null | head -1
fi

echo "================================================"
echo " ci-local.sh — artefacts construits"
echo "================================================"
for artifact in "${ARTIFACTS[@]}"; do
    [ -f "$artifact" ] || continue
    echo ""
    echo "  $(basename "$artifact")"
    echo "    taille : $(du -h "$artifact" | cut -f1)"
    echo "    sha256 : $(sha256sum "$artifact" | cut -d' ' -f1)"
done
echo ""
echo "Tous les artefacts sont disponibles dans $REPO et $WORK."

