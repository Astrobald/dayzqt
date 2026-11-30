---
name: packaging-audit
description: Systematic packaging/release consistency review. Verifies that version numbers, changelogs, and metadata stay in sync across pyproject.toml, PKGBUILD, debian/, dayzqt.spec and requirements files, that packaging scripts in the Makefile are coherent, and that release artifacts would contain everything they need. Applies minimal metadata fixes but never runs full package builds unless asked. Use for periodic or on-demand packaging audits.
---

# Packaging Audit Protocol

Audit the scopes given in the user's prompt, **in order**. Each scope is
either:

- a single file (`pyproject.toml`, `PKGBUILD`, `dayzqt.spec`,
  `requirements.txt`, `requirements-dev.txt`, `requirements.lock`,
  `PACKAGING.md`, `LINUX.md`, `WINDOWS.md`, `MACOS.md`,
  `debian/changelog`, `debian/control`, `debian/rules`,
  `debian/copyright`, `debian/compat`),
- a single directory (`debian/`, `scripts/compatibility/`,
  `scripts/update_version/`),
- or a global scope:
  - `packaging:version-sync` — cross-file version consistency,
  - `packaging:makefile` — Makefile packaging targets
    (`pkgbuild`, `pkg`, `pkg-local`, `deb`, `rpm`, `update-version`,
    `icons-update`, `lock`),
  - `packaging:spec` — PyInstaller spec completeness,
  - `packaging:debian` — Debian metadata quality.

## Continuous execution

Work autonomously through the whole list — do NOT stop after a fix or
ask for confirmation between scopes:

- After each verified change, immediately continue to the next scope.
- Only pause for the user when: a version bump is a release decision,
  a changelog entry needs release notes you don't have, a fix requires
  an architectural decision, or the requirement is ambiguous.
- NEVER run `make pkg`, `make deb`, or `make rpm` — they build real
  artifacts and may need sudo/devtools. Static verification only unless
  the user explicitly asks for a build.
- Track progress in `logs/packaging_audit_progress.md` (append one line
  per completed scope: date, scope, issues found/fixed). Read it at the
  start and resume after the last completed scope if interrupted.
- Context is finite: if you sense the session approaching its limit,
  finish the current scope cleanly, update the progress file, and
  report — the next run resumes from there.

## Phase 1 — Reconnaissance (no changes)

For each scope:

1. Read `pyproject.toml` fully — it is the source of truth for the
   project version, dependencies, entry points, and build config.
2. Read `PACKAGING.md` and the relevant Makefile targets to learn the
   intended packaging flow for each format.
3. For `packaging:version-sync`: collect the version declared in
   `pyproject.toml`, `PKGBUILD` (`pkgver`), `debian/changelog` (first
   line), `dayzqt.spec` (if it embeds a version), and any version
   constants in `core/` or `gui/` (search for hardcoded version
   strings). They must agree — `scripts/update_version/update_version.py`
   exists to synchronize them; check what it covers.
4. For `packaging:makefile`: read the full target definitions, note
   which files each target consumes/produces, and whether referenced
   files actually exist.
5. For `packaging:spec`: read `dayzqt.spec` — datas, hiddenimports,
   excludes, icon, UPX, onefile vs onedir — and cross-check against
   `gui/resources/` and dynamic imports in the code.
6. For `packaging:debian`: read all of `debian/` and compare with
   `pyproject.toml` metadata (name, description, license, dependencies).

## Phase 2 — Analysis

Look for **confirmed** packaging defects:

- **Version drift**: `pkgver`, debian changelog version, spec version,
  or in-code version strings disagreeing with `pyproject.toml`
- **Missing files in artifacts**: theme JSONs, `.mo` catalogs,
  `country_coordinates.json`, icons, or resources not included in spec
  `datas`/PKGBUILD/debian install rules — the packaged app would ship
  broken
- **Broken metadata**: debian `control` fields inconsistent with
  pyproject (Depends missing PyQt6/PyQt6-WebEngine, wrong license,
  wrong Section/Priority), PKGBUILD `depends` incomplete
- **Stale docs**: `PACKAGING.md`, `LINUX.md`, `WINDOWS.md`, `MACOS.md`
  describing commands or file paths that no longer exist
- **Makefile defects**: targets referencing deleted scripts, wrong
  variable expansion, cleanup that deletes user files (`rm -rf`
  outside temp dirs), targets that cannot succeed in the documented
  environment
- **requirements drift**: `requirements.txt` vs `pyproject.toml`
  dependencies vs `requirements.lock` pins disagreeing; unpinned or
  `latest`-style entries in lock
- **License/attribution gaps**: `debian/copyright` missing bundled
  components, LICENSE file mismatch with declared license
- **Changelog gaps**: `debian/changelog` missing entries for released
  versions, wrong Debian revision format

Do NOT report cosmetic issues, upstream packaging best-practice
suggestions unrelated to correctness, or hypothetical distro-specific
concerns. A finding must name the file, the inconsistency, and the
concrete failure it would cause (build error, broken package, wrong
version shown to users).

## Phase 3 — Fix (metadata only)

Apply a fix ONLY to metadata/config — never to release logic:

1. State the inconsistency and the correct value (from
   `pyproject.toml` or the Makefile target that owns the field).
2. Smallest correct change: sync a version string, add a missing
   `datas` entry, fix a `depends` line, correct a doc path.
3. For version changes, prefer running
   `make update-version` over hand-editing if the script covers the
   file.
4. NEVER bump versions, write changelog entries for unreleased
   changes, or edit `requirements.lock` by hand — those are release
   decisions for the user. Report them as suggestions.
5. Immediately after EACH modification, sanity-check the file parses
   (TOML/JSON/spec syntax) and run any focused tests that cover it.

## Phase 4 — Verification

Before finishing:

1. Re-run the version-sync check across all files — everything must
   agree.
2. Run `.venv/bin/python -c "import tomllib; tomllib.load(open('pyproject.toml','rb'))"`
   and equivalent parse checks for edited files.
3. Run `make test` if any code-adjacent file was touched; otherwise
   note that packaging-only changes don't affect the suite.
4. Re-check that no unrelated file was modified.

## Display style

Show your work to the user in a GitHub-commit-like style:

- One progress line per completed scope, formatted as a conventional
  commit subject: `audit(<scope>): <n> issue(s) found, <m> fixed`
- Findings inside the report use the same convention:
  `fix(<scope>): <short description of the packaging defect>` followed
  by an indented body (file:line, inconsistency, fix applied).
- Release decisions use `suggest(<scope>): <idea>`.
- Keep it ASCII, monospace-friendly, no emojis.

## Report

Write the report in French, as a benevolent teacher addressing the user.
Report at the end of the session (or when stopping early), in this shape:

```
audit(<run>): <scopes completed> / <scopes remaining>
──────────────────────────────────────────────
fix(<scope>): <packaging issue summary>
  <file:line> — <inconsistency>
  fix: <what was changed>
  check: <parse/test verification>

suggest(<scope>): <release proposal>
  <why the user should decide>

notes: <version matrix, files verified, builds NOT run>
```

- Scopes completed and scopes remaining
- Issues found: for each — file:line, inconsistency, fix applied
- Version matrix: every version string found and its source file
- Suggestions: release actions NOT taken (version bump, changelog,
  requirements.lock regen, real package build) for the user to decide
- Verification performed (parse checks, tests)
- Anything suspicious observed but NOT confirmed (with reason)
