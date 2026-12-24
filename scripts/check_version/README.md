# Version consistency check

`check_version_sync.py` verifies that the version declared in `pyproject.toml`
(`[project.version]`) matches the version baked into the packaging files. It is
read-only: it never modifies files.

Source of truth: `pyproject.toml` → `[project.version]`, parsed with `tomllib`.

## Compared files

| File | Field checked |
|------|---------------|
| `packaging/arch/PKGBUILD` | `pkgver=` |
| `packaging/fedora/dayzqt.spec` | `Version:` |
| `packaging/debian/changelog` | first entry, version before the Debian revision (`0.1.0b17-1` → `0.1.0b17`) |
| `packaging/appimage/io.github.astrobald.dayzqt.appdata.xml` | `<release version="...">` (the `date` is not checked) |

A missing value is reported as `(not found)`.

## Output and exit status

It prints the expected version and one `OK`/`MISMATCH` line per file. If any
file differs, it prints a drift hint and exits `1`; otherwise it exits `0`.

## Usage

The CI runs it as the "Version sync" step
(`.github/workflows/ci.yml`):

```yaml
run: python scripts/check_version/check_version_sync.py
```

Locally, from the repository root (there is no dedicated Makefile target):

```bash
.venv/bin/python scripts/check_version/check_version_sync.py
```

## Scope

It checks version consistency only. It does not check the AppStream release
date, `gui/main/about_dialog.py` (the version is read dynamically from
`pyproject.toml`), or version strings outside the files listed above.

Use it after `update_version/` (or a manual bump) to confirm there is no drift.