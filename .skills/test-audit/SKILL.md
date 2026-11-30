---
name: test-audit
description: Systematic test-suite audit. Verifies that the >90% coverage goal holds on critical paths, that the tests/ taxonomy guard stays green, and that tests actually assert meaningful behavior rather than mocking the subject away. Adds missing tests for confirmed gaps but never weakens or deletes existing tests. Use for periodic or on-demand test audits.
---

# Test Audit Protocol

Audit the scopes given in the user's prompt, **in order**. Each scope is
either:

- a single file or directory under `tests/` (non-recursive into other
  top-level areas — same semantics as the other audit skills),
- a production scope to check test coverage for, written as
  `coverage:<path>` (e.g. `coverage:core/services/cache`,
  `coverage:gui/theme`) — find which production files lack meaningful
  tests,
- `tests:taxonomy` — verify `tests/test_architecture_taxonomy.py`
  constraints still hold and no parallel taxonomy crept in,
- `tests:critical` — the critical paths named in AGENTS.md: cache
  services, server list flows, mod download/monitoring, launch flow,
  config load/save, i18n loading, theme resolution.

## Continuous execution

Work autonomously through the whole list — do NOT stop after adding
tests or ask for confirmation between scopes:

- After each change is verified by tests, immediately continue to the
  next scope.
- Only pause for the user when: a test requires a design decision, a
  behavior is ambiguous (is the code or the test right?), tests cannot
  be made green, or the requirement is ambiguous.
- Track progress in `logs/test_audit_progress.md` (append one line per
  completed scope: date, scope, gaps found/tests added). Read it at the
  start and resume after the last completed scope if interrupted.
- Context is finite: if you sense the session approaching its limit,
  finish the current scope cleanly (tests green), update the progress
  file, and report — the next run resumes from there.

## Phase 1 — Reconnaissance (no changes)

For each scope:

1. Run the baseline: `.venv/bin/python -m pytest -x -q` on the relevant
   test directory — the suite must be green BEFORE you touch anything.
   If it is not green, fix nothing else first: report the pre-existing
   failure and continue with analysis only.
2. For `coverage:` scopes, measure real coverage:
   `.venv/bin/python -m pytest <mapped tests> --cov=<prod path>
   --cov-report=term-missing` (or `make coverage` for the whole suite).
   Focus on the critical paths — a file at 60% coverage that handles
   network input matters more than a leaf utility at 40%.
3. Read the production code AND its tests together. For each test ask:
   does it exercise real behavior, or does it mock the very thing it
   claims to test?
4. Note the conventions: pytest, `tests/core` and `tests/gui` mirror the
   production packages, `tests/conftest.py`, `tests/qt_lifecycle.py`,
   `tests/mock_factories.py`, taxonomy guard
   `tests/test_architecture_taxonomy.py`.

## Phase 2 — Analysis

Look for **confirmed** test-quality gaps:

- **Missing coverage on critical paths**: cache reads/writes, server
  parsing/normalization, mod download state machine, error recovery,
  config migration, launch argument building, theme JSON resolution,
  i18n plural/gender handling — branches with no test at all
- **Shallow tests**: assertions on mock call counts instead of
  observable behavior, tests that would pass if the function returned
  early, `assert True`-style checks, tests duplicating the
  implementation line by line
- **Missing edge cases**: empty inputs, malformed external data
  (corrupt cache DB, bad server JSON, invalid theme file), error paths
  (network failure, permission denied, disk full), boundary values
- **Fragile tests**: sleeps instead of waits, order-dependent tests,
  tests reaching into private attributes where a public seam exists,
  real network/disk access in unit tests
- **Taxonomy violations**: new test files in forbidden directories
  (`tests/services`, `tests/utils`, `tests/gui/settings`,
  `tests/core/{servers,cache,mods,network,security}`), duplicated
  coverage across categories
- **Dead tests**: skipped/xfail without reason, tests for removed
  features, fixtures that no longer match production signatures

Do NOT report style nits, missing tests for trivial getters/setters, or
hypothetical "could be more thorough". A finding must name the
production behavior at risk and the concrete scenario untested.

## Phase 3 — Fix (add tests, never weaken)

For each confirmed gap:

1. State the uncovered behavior and the risk in one or two lines.
2. Write the smallest test that pins the behavior: place it in the
   correct taxonomy location mirroring the production package, reuse
   `conftest.py` fixtures and `mock_factories.py`, follow existing test
   style (Black, type hints where the suite uses them, English
   identifiers).
3. For edge cases, prefer table-driven tests where the suite already
   uses that pattern.
4. NEVER modify production code to make a test pass — if a test reveals
   a real bug, mark it clearly (report it as a finding for bug-audit)
   and either write the test asserting CURRENT behavior with a comment
   or leave it out and report. Do NOT delete, skip, or loosen an
   existing test.
5. Immediately after EACH addition, run the new test plus its neighbors:
   `.venv/bin/python -m pytest <test file> -x -q`

## Phase 4 — Verification

Before finishing:

1. Run the full suite: `make test` — it must be green.
2. For `coverage:` scopes re-measure and report before/after numbers.
3. Re-check that no production code was modified and that new test
   files respect the taxonomy (run
   `.venv/bin/python -m pytest tests/test_architecture_taxonomy.py -q`).

## Display style

Show your work to the user in a GitHub-commit-like style:

- One progress line per completed scope, formatted as a conventional
  commit subject: `audit(<scope>): <n> gap(s) found, <m> test(s) added`
- Findings inside the report use the same convention:
  `fix(<scope>): <short description of the coverage gap>` followed by an
  indented body (prod file:line, uncovered scenario, test added).
- Bugs discovered while writing tests use `bug(<scope>): <description>`
  and are reported, not fixed.
- Improvement proposals use `suggest(<scope>): <idea>`.
- Keep it ASCII, monospace-friendly, no emojis.

## Report

Write the report in French, as a benevolent teacher addressing the user.
Report at the end of the session (or when stopping early), in this shape:

```
audit(<run>): <scopes completed> / <scopes remaining>
──────────────────────────────────────────────
fix(<scope>): <test gap summary>
  <prod file:line> — <uncovered scenario>
  test: <test file added/extended>
  result: <focused tests run, result>

bug(<scope>): <real bug found while testing>
  <file:line> — <observed vs expected> — NOT fixed, needs decision

suggest(<scope>): <test improvement proposal>
  <why it improves confidence>

notes: <coverage before/after, taxonomy status, tests result>
```

- Scopes completed and scopes remaining
- Gaps found: for each — production file:line, uncovered scenario, test
  added
- Bugs discovered but NOT fixed (they belong to bug-audit)
- Coverage before/after for `coverage:` scopes
- Suggestions: test infrastructure improvements NOT applied (new
  fixtures, property-based testing, mutation testing) for the user
- Tests run and their result
- Anything suspicious observed but NOT confirmed (with reason)
