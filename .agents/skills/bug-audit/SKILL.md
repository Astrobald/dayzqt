---
name: bug-audit
description: Systematic bug hunt over a single file or directory. Audits code for real defects, analyzes cross-module impact before changing anything, and keeps the test suite green after every modification. Use for periodic or on-demand code audits.
---

# Bug Audit Protocol

Audit the scopes given in the user's prompt, **in order**. Each scope is
either a single file or a single directory (non-recursive into other
top-level areas).

## Continuous execution

Work autonomously through the whole list — do NOT stop after a fix or ask
for confirmation between files:

- After each fix is verified by tests, immediately continue to the next
  file in the current scope, then to the next scope.
- Only pause for the user when: tests cannot be made green, a fix requires
  an architectural decision, or the requirement is ambiguous.
- Track progress in `logs/bug_audit_progress.md` (append one line per
  completed scope: date, scope, bugs found/fixed). Read it at the start and
  resume after the last completed scope if the list was interrupted.
- Context is finite: if you sense the session approaching its limit,
  finish the current file cleanly (tests green), update the progress file,
  and report — the next run resumes from there.

## Phase 1 — Reconnaissance (no changes)

For each file in scope:

1. Read the file completely.
2. Map its public surface: functions/classes other modules import.
3. Find callers and callees (`grep`/`rg` across `core/`, `gui/`, `main.py`,
   `tests/`). Understand how the code is actually used before judging it.
4. Note async patterns (`asyncio`), Qt signals/slots, threading, subprocess,
   file system paths, external network calls, SQLite cache access, and Qt
   object lifetime (widgets destroyed while coroutines are pending) — these
   are the highest-risk areas in this project.

   To pick high-value targets inside a large scope, prefer recent churn
   and complexity hotspots over a hardcoded list (file paths go stale):

   ```bash
   git log --since="6 months ago" --format= --name-only -- core/ gui/ \
     | sort | uniq -c | sort -rn | head -20
   ```

   Files with heavy `try/except`, `global`, `threading`, `subprocess`,
   or `asyncio` usage (`grep -c` per file) are also good candidates.

## Phase 2 — Analysis

Look for **confirmed** defects only:

- Logic errors (wrong conditions, off-by-one, inverted booleans)
- Async race conditions, missing `await`, unhandled task exceptions
- Resource leaks (unclosed files, DB connections, QThreads, timers)
- Missing or wrong error handling on external input (network, user, files)
- Qt lifecycle bugs (dangling signals, wrong thread affinity, leaks)
- Edge cases: empty/None inputs, encoding issues, boundary values
- Subprocess execution without return-code verification or timeout
  (pgrep, pkill, pw-metadata, Steam -applaunch); zombie or orphaned
  processes after launch failure.
- Daemon threads with unbounded wait (PipeWire restore, mods file
  cleanup, crash monitor) that can block process exit.
- SQLite locking or connection leaks under concurrent service access
  (cache queries must stay <100ms per AGENTS.md).
- Config type mismatches (None where int/bool expected) from
  preferences.get() without validation.
- Password or secrets leaking into logs (server password in launch
  command output).
- Path traversal via server-provided mod IDs used to build filesystem
  paths.
- i18n defects that cause wrong behavior (e.g. `_()` at module level
  evaluated before the catalog loads, `{}` placeholders that no longer
  match their arguments). Systematic string/catalog coverage belongs to
  the `i18n-audit` skill — do not duplicate that work here.
- Dead code that is genuinely unreachable — for each finding, propose a
  concrete solution: **repair** it (if it expresses intended behavior that
  is currently bypassed) or **delete** it (if truly obsolete). Give the
  justification and the risk of each option. Do not remove shims documented
  in AGENTS.md without explicit justification.

Do NOT report style issues, hypothetical improvements, or "could be cleaner"
refactors. A finding must describe a concrete failure scenario.

## Phase 3 — Fix (minimal diffs)

For each confirmed bug:

1. State the failure scenario and the fix in one or two lines.
2. Apply the smallest correct change. Follow AGENTS.md conventions
   (type hints, Black formatting, English identifiers, ASCII-only sources).
3. Immediately after EACH modification, run the focused tests covering the
   changed code, e.g.:
   `.venv/bin/python -m pytest tests/<area> -x -q`
   Fix regressions before moving on.

## Phase 4 — Verification

Before finishing:

1. Run the full suite: `make test`
   It must be green. If it is not, fix the cause — never leave failing tests.
2. Run `make quality` if the changes touched type annotations or imports.
3. Re-check that no unrelated code was modified.

## Display style

Show your work to the user in a GitHub-commit-like style:

- One progress line per completed scope, formatted as a conventional
  commit subject: `audit(<scope>): <n> bug(s) found, <m> fixed`
  e.g. `audit(core/services): 2 bugs found, 2 fixed`
- Findings inside the report use the same convention:
  `fix(<scope>): <short description of the defect>` followed by an
  indented body (file:line, failure scenario, fix applied).
- Suggestions use `suggest(<scope>): <idea>`.
- Keep it ASCII, monospace-friendly, no emojis.

## Report

Write the report in French, as a benevolent teacher addressing the user:
explain findings clearly, explain *why* a bug happens and *why* the fix
works, and celebrate what is done well. Report at the end of the session
(or when stopping early), in this shape:

```
audit(<run>): <scopes completed> / <scopes remaining>
──────────────────────────────────────────────
fix(<scope>): <defect summary>
  <file:line> — <failure scenario>
  fix: <what was changed>
  tests: <focused tests run, result>

suggest(<scope>): <better code or logic proposal>
  <why it is better>

notes: <suspicious but unconfirmed, dead code proposals, tests result>
```

- Scopes completed and scopes remaining
- Bugs found: for each — file:line, failure scenario, fix applied
- Dead code found: for each — file:line, proposed solution (repair vs
  delete) with justification; applied only if it was part of a confirmed
  bug fix
- Suggestions: concrete proposals for better code or better logic spotted
  along the way (refactors, clearer algorithms, missing validations). These
  are NOT applied — list them so the user can decide
- Tests run and their result
- Anything suspicious observed but NOT confirmed (with reason)