# qasync Packaging Notes

This document records the dependency problems encountered with **qasync**
while setting up the release-package verification pipeline
(`.github/workflows/release-packages.yml`), the upstream status of the
project, and the decisions taken.

## Role in the project

`qasync` provides the `PEP 3156` event-loop implementation that lets
`asyncio` coroutines run inside the Qt event loop. It is used in exactly
one place — `gui/__init__.py` (`qasync.QEventLoop(app)` +
`run_forever()`) — but everything async in the application depends on it.
It is a hard runtime dependency, not an optional extra.

## Upstream status

- Lineage: `quamash` → `asyncqt` → `qasync` (fork of asyncqt after it was
  abandoned). It is the only maintained asyncio↔Qt bridge compatible with
  **PyQt6**.
- `PySide6.QtAsyncio` is the official Qt alternative but does not support
  PyQt6; `asyncqt`/`quamash` are dead; writing a custom
  `QAbstractEventDispatcher` bridge was rejected as too risky for no gain.
- Maintenance is thin: essentially 1–2 maintainers (bus factor). Latest
  release v0.28.0 (August 2025), ~190k PyPI downloads/month. The README
  states the project "will continue to be maintained".
- Declared support is `Python >=3.8, <3.14`. This project runs on
  Python 3.14 in `.venv` and the floor is `>=3.12`; qasync works in
  practice but 3.14+ support is not guaranteed upstream. Watch for
  breakage on future Python releases.

## Fedora: package missing → bundled in the RPM

`python3-qasync` **does not exist in Fedora 45 repositories**.

- It was packaged historically: signed Fedora buildinfo files show
  `python-qasync-0.27.1-1.fc41` through `fc44` (last build February 2026).
- The source project was then **removed from dist-git entirely**
  (`src.fedoraproject.org/rpms/python-qasync` returns 404 /
  `ENOPROJECT`). This is Fedora's standard retirement of orphaned
  packages: qasync has no reverse dependencies inside Fedora itself, so
  it was an easy cleanup candidate.
- Qubes OS maintains its own fork (`QubesOS/qubes-python-qasync`) for its
  templates — further evidence the upstream package is gone for good.

### Solution implemented in `packaging/fedora/dayzqt.spec`

- Removed `Requires: python3-qasync`.
- `%install` now runs:
  `python3 -m pip install --target=%{buildroot}%{python3_sitelib}
  --no-deps --no-compile "qasync==0.28.0"`.
- `%files` ships `%{python3_sitelib}/qasync/` and `qasync-*.dist-info/`.
- The bundled wheel's `dist-info` generates a
  `python3.15dist(qasync)` **Provide**, which satisfies the
  `Requires-Dist: qasync>=0.27` auto-generated from `pyproject.toml`.
- `%description` documents the bundling (BSD-2-Clause licence).

Verified by the CI check `dnf install ./dayzqt-*.rpm` inside the Fedora
container: all `Requires:` resolve and the `import main` smoke test
passes.

## Debian / Ubuntu: package exists

`python3-qasync` is available in Debian and Ubuntu **universe**:

- Ubuntu resolute (26.04): `0.28.0-2`
- Ubuntu noble (24.04 LTS): `0.24.0-2`
- Debian stable: `0.27.1-4`, testing/unstable: `0.28.0-3`

`packaging/debian/control` keeps `python3-qasync (>= 0.27.0)` — satisfiable on
current releases. On older releases (e.g. Ubuntu 22.04 has no package)
the `.deb` simply cannot be installed there; that is accepted since the
package targets current distro releases.

## Related packaging findings (same audit)

Found while making the `.deb` installable — recorded here because they
concern the same dependency surface:

- **`python3-pyqt6-sip` does not exist**: the correct distro package name
  is `python3-pyqt6.sip` (dot, not dash). It provides the compiled
  `PyQt6.sip` module required by `from PyQt6 import sip`
  (`gui/common/gui_thread_safe.py`). Debian's `python3-pyqt6` ships only
  the `sip.pyi` stub.
- **`python3-cryptography` floor**: `pyproject.toml` requires `>=48.0.0`
  but Ubuntu resolute ships `46.0.5`. The code only uses long-stable APIs
  (`Fernet`, `PBKDF2HMAC`, `hashes`), so `packaging/debian/control` was relaxed to
  `>= 41.0.0`. The pyproject floor remains for pip installs.

## Verification

`.github/workflows/release-packages.yml` gates each package before
publish:

- **arch**: `pacman -Qip` + `namcap` (fails on `E:` tags)
- **debian**: `lintian --no-tag-display-limit` (fails on `^E:`) +
  `apt-get install ./dayzqt_*.deb` + `QT_QPA_PLATFORM=offscreen
  python3 -c "import main"` from `/tmp`
- **fedora**: `rpm -qpR` + `dnf install ./dayzqt-*.rpm` + same import
  smoke test

These checks caught every issue above; a green run means the packages
are installable on current distro releases, not merely buildable.

## If qasync ever becomes a problem

Options, in increasing order of effort:

1. Keep bundling the pinned wheel in RPM/DEB (current approach for
   Fedora; portable to Debian `packaging/debian/rules` if ever needed).
2. Contribute `python-qasync` back to Fedora (proper long-term fix,
   requires a Fedora packager).
3. Migrate to PySide6 + `PySide6.QtAsyncio` — removes qasync entirely
   but touches ~124 files importing `PyQt6` plus the async-signal glue
   in `gui/`; deferred as not worth the churn while qasync is alive.
