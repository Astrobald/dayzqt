---
name: i18n-audit
description: Systematic internationalization audit. Verifies catalog consistency (pot/po/mo), translation coverage and quality across all locales, and that every user-facing string in the code goes through _()/ngettext() with intact placeholders and correct plural handling. Applies minimal fixes and regenerates catalogs with make i18n. Use for periodic or on-demand i18n audits.
---

# i18n Audit Protocol

Audit the scopes given in the user's prompt, **in order**. Each scope is
either a single file, a single directory, or one of the special global
scopes:

- `i18n:catalogs` — consistency of `core/i18n/dayzqt.pot`,
  `core/i18n/locales/*/LC_MESSAGES/dayzqt.{po,mo}`, and `i18n-work/*.json`
- `i18n:code` — every user-facing string in `core/`, `gui/`, `main.py`
  wrapped in `_()`/`ngettext()` and called at runtime only
- `i18n:coverage` — translation coverage per locale via `make i18n-status`

Code scopes follow the same semantics as the other audit skills: a
directory covers the files **directly inside** it.

## Continuous execution

Work autonomously through the whole list — do NOT stop after a fix or ask
for confirmation between scopes:

- After each fix is verified by tests, immediately continue to the next
  file/scope.
- Only pause for the user when: a translation needs a wording decision,
  tests cannot be made green, or the requirement is ambiguous. NEVER
  invent translations — untranslated msgids stay untranslated; report
  them instead.
- Track progress in `logs/i18n_audit_progress.md` (append one line per
  completed scope: date, scope, issues found/fixed). Read it at the start
  and resume after the last completed scope if the list was interrupted.
- Context is finite: if you sense the session approaching its limit,
  finish the current scope cleanly (tests green), update the progress
  file, and report — the next run resumes from there.

## Phase 1 — Reconnaissance (no changes)

For each scope:

1. Read `core/i18n/README.md` and the relevant scripts in
   `scripts/i18n/` (`i18n_status.py`, `i18n_exchange.py`) to learn the
   project's catalog workflow.
2. For `i18n:catalogs`: run `make i18n-status`, inspect the `.pot`
   header (charset, plural forms), and diff `.po` files against the
   `.pot` for stale/fuzzy entries.
3. For `i18n:code`: read each file completely and inventory every
   user-facing string: labels, buttons, dialog text, tooltips, status
   messages, error messages shown to the user.
4. Note the project rules (AGENTS.md): English is the source language,
   `_()` for singular, `ngettext(singular, plural, n)` for plurals,
   never at module/class level or in default args, `{}` placeholders and
   HTML markup must stay intact, logs/exceptions/config keys/docstrings
   are NOT translated, `_` must not be reused as a variable name.

## Phase 2 — Analysis

Look for **confirmed** i18n defects only:

- **Unwrapped strings**: user-facing text not passed through `_()` /
  `ngettext()` — literal strings in `setText`, `QMessageBox`, window
  titles, `tr()`-less Qt widgets, f-strings built for display
- **Wrong call site**: `_()`/`ngettext()` at module level, class level,
  or in default arguments (the catalog loads at startup — calls must
  happen at runtime)
- **Broken placeholders**: `{}` or HTML tags present in the English
  msgid but missing/altered in a `.po` msgstr, or Python `.format()`
  arguments that no longer match the translated template
- **Plural misuse**: `ngettext` with mismatched singular/plural msgids,
  or count-dependent strings wrapped in plain `_()`
- **Catalog drift**: `.pot` out of sync with the code (run `make i18n`
  mentally or on a copy — stale msgids, missing new strings), `.mo`
  older than its `.po`, `#~` obsolete entries piling up
- **Fuzzy/untranslated entries**: msgstr empty or marked `#, fuzzy`
  for a shipped locale (report only — do not translate)
- **`_` shadowing**: `_` reused as a throwaway variable in functions
  that also call `_()`
- **Over-translation**: log messages, exception text, config keys,
  technical values wrapped in `_()`

Do NOT report style preferences or propose new languages. A finding must
name a concrete string, its location, and the user-visible consequence.

## Phase 3 — Fix (minimal diffs)

For each confirmed defect:

1. State the problem and the fix in one or two lines.
2. Apply the smallest correct change: wrap the string in `_()` /
   `ngettext()`, move the call to runtime, restore placeholder
   consistency, fix the shadowed `_`.
3. After ALL code fixes in a run of consecutive scopes (or when the
   scope touches user-facing strings), run `make i18n` to re-extract and
   recompile catalogs. Check `git diff core/i18n/` for unexpected churn
   (msgid rewrites merge or split entries).
4. Immediately after EACH modification, run the focused tests covering
   the changed code, e.g.:
   `.venv/bin/python -m pytest tests/gui/<area> tests/core/i18n -x -q`
   Fix regressions before moving on.
5. For `.po`/`.mo` inconsistencies: fix with `pybabel`/`msgfmt` via the
   Makefile targets only — never hand-edit `.mo` files, and never edit
   `msgstr` content (that is a translation decision for the user).

## Phase 4 — Verification

Before finishing:

1. Run the full suite: `make test` — it must be green.
2. Run `make i18n-status` and report per-locale coverage numbers.
3. Re-check that no unrelated code was modified.

## Display style

Show your work to the user in a GitHub-commit-like style:

- One progress line per completed scope, formatted as a conventional
  commit subject: `audit(<scope>): <n> issue(s) found, <m> fixed`
- Findings inside the report use the same convention:
  `fix(<scope>): <short description of the i18n defect>` followed by an
  indented body (file:line, msgid, fix applied).
- Improvement proposals use `suggest(<scope>): <idea>`.
- Keep it ASCII, monospace-friendly, no emojis.

## Report

Write the report in French, as a benevolent teacher addressing the user.
Report at the end of the session (or when stopping early), in this shape:

```
audit(<run>): <scopes completed> / <scopes remaining>
──────────────────────────────────────────────
fix(<scope>): <i18n issue summary>
  <file:line> — <msgid or catalog entry>
  fix: <what was changed>
  tests: <focused tests run, result>

suggest(<scope>): <i18n improvement proposal>
  <why it improves localization>

notes: <untranslated/fuzzy counts per locale, catalog status, tests result>
```

- Scopes completed and scopes remaining
- Issues found: for each — file:line or catalog entry, fix applied
- Untranslated/fuzzy counts per locale (from `make i18n-status`)
- Suggestions: concrete i18n improvements NOT applied (new languages,
  translation workflow changes) for the user to decide
- Tests run and their result
- Anything suspicious observed but NOT confirmed (with reason)
