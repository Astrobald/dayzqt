# ci-local — Local CI package builds

`ci-local` reproduces the CI package jobs from
`.github/workflows/release-packages.yml` locally, without Docker or Podman.
It uses bubblewrap + user namespaces + official rootfs images pulled from the
Docker registry.

Each flag extracts the same release tag (`git archive`) into an isolated
`/var/build` inside its rootfs, syncs the version (`sync_tag_version`),
builds the package, then copies only the final artefact to the project root.
Intermediate files (`.venv-appimage`, `AppDir/`, `build/`, `.linuxdeploy-tools/`,
`dist/`, `*.egg-info`, `__pycache__`) stay confined to the rootfs or a tmpfs
— zero pollution of the working directory.

## Usage

```
./scripts/ci-local/ci-local.sh [--appimage|--rpm|--deb|--pkg|--all] [repo_dir]
```

`repo_dir` defaults to the project root (parent of `scripts/`).

## Flags

| Flag | Description |
|------|-------------|
| `--appimage` | Build the DayZQt AppImage (default when no flag is given) |
| `--rpm` | Build the Fedora RPM package |
| `--deb` | Build the Debian/Ubuntu DEB package |
| `--pkg` | Build the Arch Linux package |
| `--all` | Build all four formats and print a summary (name, size, SHA256) |
| `--verbose` / `-v` | Verbose mode: show command trace and live output instead of writing to log files |

## Examples

```bash
# Build the AppImage (default)
./scripts/ci-local/ci-local.sh --appimage

# Build everything and show a recap
./scripts/ci-local/ci-local.sh --all

# Build only the RPM for a specific checkout
./scripts/ci-local/ci-local.sh --rpm /path/to/dayzqt

# Build with live output (command trace + direct stdout/stderr)
./scripts/ci-local/ci-local.sh --verbose --deb
```

## Requirements

- `bwrap`, `unshare` (user namespaces), `curl`, `python3`, `git`
- Network access to download the rootfs images from Docker Hub

## Notes

In an unprivileged user namespace (non-root host user), some verification
steps (`dnf install`, `apt install ./deb`) run in "best-effort" mode because the
kernel blocks `chown` on files owned by other UIDs/GIDs (e.g. `cups`, `man-db`).
The package builds themselves work fine.

The resulting artefacts are copied to the project root:
- `DayZQt-*-x86_64.AppImage`
- `dayzqt-*.rpm`
- `dayzqt_*.deb`
- `dayzqt-*.pkg.tar.zst`

## Makefile integration

The Makefile exposes the same flags:

```bash
make ci-local          # AppImage (default flag)
make ci-local-appimage
make ci-local-rpm
make ci-local-deb
make ci-local-pkg
make ci-local-all      # All four, with recap
```
