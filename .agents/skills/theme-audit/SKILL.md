---
name: theme-audit
description: Systematic theme-system audit. Validates bundled and user theme JSON files against the schema consumed by gui/theme/theme_registry.py, checks palette field coverage and color formats, reserved/overridable name rules, stylesheet generation, and theme switching behavior. Applies minimal fixes and keeps the test suite green. Use for periodic or on-demand theme audits.
---

# Theme Audit Protocol

Audit the scopes given in the user's prompt, **in order**. Each scope is
either a single file, a single directory (same non-recursive semantics
as the other audit skills), or a global scope:

- `theme:json` — every JSON file in `gui/resources/themes/` plus any
  user theme files found via `theme_search_dirs()`
  (`<user config>/themes/`)
- `theme:registry` — `gui/theme/theme_registry.py` and its resolution
  rules
- `theme:rendering` — palette → stylesheet path:
  `gui/theme/colors.py`, `palette_engine.py`, `palette_factory.py`,
  `stylesheet_builder.py`, `system_theme_detector.py`

Note: `core/` must stay theme-free — `tests/test_core_is_theme_free.py`
enforces it; a theme leak into core is always a finding.

## Continuous execution

Work autonomously through the whole list — do NOT stop after a fix or
ask for confirmation between scopes:

- After each verified change, immediately continue to the next scope.
- Only pause for the user when: a color/design choice is needed, tests
  cannot be made green, a fix requires an architectural decision, or
  the requirement is ambiguous.
- Track progress in `logs/theme_audit_progress.md` (append one line per
  completed scope: date, scope, issues found/fixed). Read it at the
  start and resume after the last completed scope if interrupted.
- Context is finite: if you sense the session approaching its limit,
  finish the current scope cleanly (tests green), update the progress
  file, and report — the next run resumes from there.

## Phase 1 — Reconnaissance (no changes)

For each scope:

1. Read `gui/resources/README.md` — it documents the JSON format and
   rules for non-programmers; it is the contract.
2. Read `gui/theme/theme_registry.py` completely: `ThemeDefinition`,
   `RESERVED_THEME_NAMES`, `USER_OVERRIDABLE_NAMES`, `theme_search_dirs`,
   `build_theme_palette`, `resolve_theme`, `theme_load_errors`.
3. Read `gui/theme/colors.py` for the `ThemePalette` fields — every
   overridable JSON key must map to a real dataclass field.
4. For `theme:json`: load every theme file, note its `name`, `is_dark`,
   `accent_color`, and override keys; check for files in the user
   config dir if accessible.
5. For `theme:rendering`: trace how a `ThemePalette` becomes a
   stylesheet — which palette fields are actually consumed, and which
   widgets read colors directly vs through the theme.
6. Check `tests/gui/theme/` and `tests/gui/test_theme_manager*.py` for
   existing coverage.

## Phase 2 — Analysis

Look for **confirmed** theme-system defects:

- **Invalid JSON**: syntax errors, wrong types (string where a color is
  expected), files the registry silently rejects or partially loads
- **Schema violations**: unknown keys ignored by the loader, missing
  required keys, `accent_color` or overrides not matching
  `^#[0-9a-fA-F]{6}$`, overrides targeting non-overridable fields
  (`is_dark`, `accent_color` handled separately)
- **Name rule violations**: a JSON file named `Native` (reserved),
  bundled files trying to override `Light`/`Dark` (only user dir may),
  duplicate theme names across search dirs where precedence is unclear
- **Dead palette fields**: `ThemePalette` fields never read by
  `stylesheet_builder`/widgets (visual inconsistency between themes),
  or stylesheet rules referencing palette attributes that don't exist
- **Theme leaks**: hardcoded colors/fonts in `gui/` widgets bypassing
  the theme, `gui/theme` imports leaking into `core/`, user overrides
  breaking the Native/OS-following path
- **Switching bugs**: stale stylesheets after theme change, widgets not
  repolished, system theme detection not re-applied on OS change,
  `theme_load_errors` swallowed so a broken user file fails silently
- **Docs drift**: `gui/resources/README.md` documenting keys the
  loader doesn't accept, or missing keys the loader does accept

Do NOT report aesthetic preferences ("this gray is ugly"), propose new
themes, or redesign the palette. A finding must name the file/rule and
the concrete visual or functional consequence.

## Phase 3 — Fix (minimal diffs)

For each confirmed defect:

1. State the problem and the fix in one or two lines.
2. Apply the smallest correct change following the registry's own
   rules: fix JSON keys/types, correct `name`/`is_dark`/`accent_color`,
   wire a dead palette field into the stylesheet builder, route a
   hardcoded color through the theme.
3. NEVER change the meaning of an existing shipped theme's colors —
   that's a design decision. Fix structure, not taste.
4. Immediately after EACH modification, run the focused tests:
   `.venv/bin/python -m pytest tests/gui/theme tests/gui/test_theme_manager.py tests/test_core_is_theme_free.py -x -q`
   For JSON fixes also verify the file still loads via
   `theme_registry.list_theme_definitions()` in a Python one-liner.
5. If new user-facing strings were added (theme names are data, not
   msgids — but dialog text is), run `make i18n`.

## Phase 4 — Verification

Before finishing:

1. Run the full suite: `make test` — it must be green.
2. Load every theme JSON through the registry and confirm zero
   `theme_load_errors()`.
3. Re-check that `core/` remains theme-free and that no unrelated code
   was modified.

## Display style

Show your work to the user in a GitHub-commit-like style:

- One progress line per completed scope, formatted as a conventional
  commit subject: `audit(<scope>): <n> issue(s) found, <m> fixed`
- Findings inside the report use the same convention:
  `fix(<scope>): <short description of the theme defect>` followed by an
  indented body (file:line, problem, fix applied).
- Improvement proposals use `suggest(<scope>): <idea>`.
- Keep it ASCII, monospace-friendly, no emojis.

## Report

Write the report in French, as a benevolent teacher addressing the user.
Report at the end of the session (or when stopping early), in this shape:

```
audit(<run>): <scopes completed> / <scopes remaining>
──────────────────────────────────────────────
fix(<scope>): <theme issue summary>
  <file:line> — <defect>
  fix: <what was changed>
  tests: <focused tests run, result>

suggest(<scope>): <theme improvement proposal>
  <why it improves theming>

notes: <themes loaded, load errors, tests result>
```

- Scopes completed and scopes remaining
- Issues found: for each — file:line, defect, fix applied
- Theme inventory: every theme name found, its source dir, dark/light
- Suggestions: theme improvements NOT applied (new bundled themes,
  palette redesigns, new override keys) for the user to decide
- Tests run and their result
- Anything suspicious observed but NOT confirmed (with reason)
