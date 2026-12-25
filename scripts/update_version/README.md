# Version update / synchronization

`update_version.py` writes the version declared in `pyproject.toml`
(`[project.version]`) into the packaging files. It modifies files — run it
intentionally, not as a no-op check.

Source: `pyproject.toml` → `[project.version]`, read with a regex on the
`version = "..."` line.

## Updated files

| File | Action |
|------|--------|
| `packaging/arch/PKGBUILD` | set `pkgver=` |
| `packaging/arch/.SRCINFO` | regenerate via `makepkg --printsrcinfo` in `packaging/arch/`; skipped silently when `makepkg` is unavailable (Arch-only) |
| `packaging/debian/changelog` | prepend an entry via `dch -v <version>-1 "New upstream release"` in `packaging/`; if `dch` is missing/errors, prepend the entry manually, reusing the latest maintainer trailer and the current timestamp |
| `packaging/fedora/dayzqt.spec` | set `Version:` and prepend a `%changelog` entry `<version>-1` (skipped when the entry already exists, so re-running on a release tag is a no-op) |
| `packaging/appimage/io.github.astrobald.dayzqt.appdata.xml` | set `<release version>` and `<release date>` to today |

It does not update `gui/main/about_dialog.py` (the version is read dynamically
from `pyproject.toml`), and it does not touch version strings outside the files
listed above.

## Usage

Via the Makefile:

```bash
make update-version
```

Directly, from the repository root:

```bash
.venv/bin/python scripts/update_version/update_version.py
```

The release workflow rewrites `pyproject.toml` to the tag version and then calls
this script (`.github/workflows/release-packages.yml`), and `ci-local`'s
`sync_tag_version` calls it as well.

## Caveats

The script is not idempotent: it rewrites the AppStream `date` and can add a
changelog entry (through `dch`, or the fallback) even when the version already
matches. Prefer running it when actually bumping/releasing, and follow up with
`check_version/` to confirm consistency.

It exits `0` on success and `1` if an unexpected error occurs.