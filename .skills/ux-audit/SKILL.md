---
name: ux-audit
description: Systematic UX/ergonomics review of a single file or directory. Audits GUI code for usability defects (missing feedback, untranslated strings, inconsistent widgets, blocking UI, confusing flows), applies minimal fixes that keep the test suite green, and reports concrete improvement proposals. Use for periodic or on-demand UX audits.
---

# UX Audit Protocol

Audit the scopes given in the user's prompt, **in order**. Each scope is
either a single file or a single directory (non-recursive into other
top-level areas). This is a PyQt6 desktop application — scopes are
expected to live mostly under `gui/`, but `core/` code that surfaces in
the UI (controllers, user-facing messages, progress reporting) is also
in scope when the prompt says so.

## Continuous execution

Work autonomously through the whole list — do NOT stop after a fix or ask
for confirmation between files:

- After each fix is verified by tests, immediately continue to the next
  file in the current scope, then to the next scope.
- Only pause for the user when: tests cannot be made green, a fix requires
  an architectural decision or a visual/design choice, a string needs a
  wording decision, or the requirement is ambiguous.
- Track progress in `logs/ux_audit_progress.md` (append one line per
  completed scope: date, scope, issues found/fixed). Read it at the start
  and resume after the last completed scope if the list was interrupted.
- Context is finite: if you sense the session approaching its limit,
  finish the current file cleanly (tests green), update the progress file,
  and report — the next run resumes from there.

## Phase 1 — Reconnaissance (no changes)

For each file in scope:

1. Read the file completely.
2. Identify what the user sees and does: widgets created, signals/slots
   wired, dialogs shown, strings displayed, states the widget can be in
   (loading, empty, error, disabled, busy).
3. Trace the user flow: which action triggers this code, what feedback the
   user gets, what happens on failure.
4. Note project conventions that constrain fixes: i18n via `_()` /
   `ngettext()`, theme system (`gui/theme`, `gui/resources/themes`),
   `gui_thread_safe` decorator for UI updates, `ProgressManager`,
   existing widget factories in `gui/common/`.

## Phase 2 — Analysis

Look for **confirmed** UX defects only — problems a user would actually
hit:

- **Missing feedback**: long operations with no progress indication,
  silent failures (exception swallowed with no user-visible message),
  buttons that stay enabled during an operation, no busy/disabled state
- **Untranslated strings**: user-facing text not wrapped in `_()` /
  `ngettext()` when it blocks or confuses a UX flow (systematic
  catalog-wide string coverage belongs to the `i18n-audit` skill — fix
  here only what the audited UI actually shows), `_()` called at
  module/class level or in default args (catalog loads at startup —
  must be called at runtime only)
- **Blocking UI**: synchronous network/disk/subprocess calls on the GUI
  thread, `time.sleep`, `.result()` without timeout on the UI thread
- **Confusing flows**: actions with no confirmation where data loss is
  possible, missing cancel/abort paths, dead-end error dialogs
- **Inconsistent widgets**: hand-rolled buttons/inputs where a project
  factory exists, hardcoded colors/fonts bypassing the theme, mixed
  icon styles (glyphs must be Unicode escapes, see
  `tests/test_no_literal_icon_glyphs.py`)
- **Accessibility basics**: missing tooltips on icon-only buttons,
  keyboard-unreachable actions, tiny hit targets
- **Edge cases visible to users**: empty lists with no message, very long
  names truncating without elision, error messages exposing raw
  exceptions/tracebacks to the user
- **State leaks**: widgets not reset between uses, stale data shown after
  refresh, progress indicators stuck on error paths

Do NOT report pure code-style issues, hypothetical redesigns, or personal
taste ("this color is ugly"). A finding must describe a concrete user
scenario and its consequence. Design-level proposals go to Suggestions.

## Phase 3 — Fix (minimal diffs)

For each confirmed UX defect:

1. State the user-facing problem and the fix in one or two lines.
2. Apply the smallest correct change. Follow AGENTS.md conventions:
   i18n for every new/changed user-facing string, existing factories and
   theme helpers over new widgets, UI updates on the GUI thread
   (`gui_thread_safe` / signals), Black formatting, English identifiers,
   ASCII-only sources with `\uXXXX` escapes for icon glyphs.
3. If new or changed user-facing strings were added, run `make i18n` to
   re-extract and recompile catalogs.
4. Immediately after EACH modification, run the focused tests covering
   the changed code, e.g.:
   `.venv/bin/python -m pytest tests/gui/<area> -x -q`
   Fix regressions before moving on.
5. Never fake success: do not silence an error to make the UI "look"
   better — fix the feedback, not the symptom.

## Phase 4 — Verification

Before finishing:

1. Run the full suite: `make test` — it must be green.
2. Run `make quality` if the changes touched type annotations or imports.
3. Re-check that no unrelated code was modified and that every user-facing
   string added/changed went through `_()`/`ngettext()`.

## Display style

Show your work to the user in a GitHub-commit-like style:

- One progress line per completed scope, formatted as a conventional
  commit subject: `audit(<scope>): <n> issue(s) found, <m> fixed`
  e.g. `audit(gui/server_browser): 3 issues found, 3 fixed`
- Findings inside the report use the same convention:
  `fix(<scope>): <short description of the UX defect>` followed by an
  indented body (file:line, user scenario, fix applied).
- Improvement proposals use `suggest(<scope>): <idea>`.
- Keep it ASCII, monospace-friendly, no emojis.

## Report

Write the report in French, as a benevolent teacher addressing the user:
explain each finding in terms of what the user experiences, why it
happens, and why the fix improves it. Report at the end of the session
(or when stopping early), in this shape:

```
audit(<run>): <scopes completed> / <scopes remaining>
──────────────────────────────────────────────
fix(<scope>): <UX issue summary>
  <file:line> — <user scenario>
  fix: <what was changed>
  tests: <focused tests run, result>

suggest(<scope>): <UX improvement proposal>
  <why it improves the experience>

notes: <suspicious but unconfirmed, i18n status, tests result>
```

- Scopes completed and scopes remaining
- Issues found: for each — file:line, user scenario, fix applied
- Suggestions: concrete UX improvements NOT applied (layout changes,
  new features, workflow redesigns) for the user to decide
- i18n status: strings added, `make i18n` run or not
- Tests run and their result
- Anything suspicious observed but NOT confirmed (with reason)
