---
name: performance-audit
description: Systematic performance review of a single file, directory, or global scope. Measures before optimizing — SQLite query times, startup cost, blocking calls, repeated work, memory usage — then applies only low-risk fixes that keep the test suite green, and reports concrete optimization proposals for anything structural. Use for periodic or on-demand performance audits.
---

# Performance Audit Protocol

Audit the scopes given in the user's prompt, **in order**. Each scope is
either a single file, a single directory (same non-recursive semantics
as the other audit skills), or a global scope:

- `perf:startup` — application startup path: `main.py`,
  `core/application_context.py`, `core/async_runtime.py`,
  `gui/composition_root.py`, imports and module-level work
- `perf:cache` — the unified SQLite cache under
  `core/services/cache/`: query latency, indexes, N+1 patterns
- `perf:servers` — server list/browser data path:
  `core/services/servers/`, `gui/server_browser/`

## Continuous execution

Work autonomously through the whole list — do NOT stop after a fix or ask
for confirmation between scopes:

- After each verified change, immediately continue to the next scope.
- Only pause for the user when: tests cannot be made green, a fix
  requires an architectural decision, a benchmark needs data/environment
  you don't have, or the requirement is ambiguous.
- Track progress in `logs/performance_audit_progress.md` (append one
  line per completed scope: date, scope, findings/fixes). Read it at the
  start and resume after the last completed scope if interrupted.
- Context is finite: if you sense the session approaching its limit,
  finish the current scope cleanly (tests green), update the progress
  file, and report — the next run resumes from there.

## Phase 1 — Reconnaissance (no changes)

For each scope:

1. Read the file(s) completely. Map the hot paths: what runs per server
   row, per UI refresh, per widget creation, per application start.
2. Identify the performance contracts from AGENTS.md: SQLite queries
   **<100ms**, startup **<3s**, lazy loading (load only what is
   necessary), metrics logged for critical operations.
3. Look for existing instrumentation: timing logs, `ProgressManager`,
   cache services, `tests/performance/`.
4. Establish a baseline BEFORE changing anything: run the relevant
   tests, and where feasible measure the suspect path (e.g. time a
   cache query against a realistic DB, count rows scanned). If no
   benchmark exists and the path cannot be measured cheaply, say so —
   do not guess.

## Phase 2 — Analysis

Look for **measured or structurally certain** performance problems:

- **SQLite**: queries without indexes on filtered/sorted columns,
  `SELECT *` fetching unused columns at scale (15k+ servers), per-row
  queries inside loops (N+1), missing `LIMIT`, full-table scans on
  refresh, unbounded result sets loaded into memory
- **Startup**: heavy imports at module level, eager loading of data not
  needed at boot, synchronous network/disk work before the window
  appears, duplicated service construction
- **UI thread**: synchronous network/disk/subprocess calls on the GUI
  thread, `time.sleep`, repeated widget rebuilds, layout thrashing,
  per-keystroke full-list filtering without debounce
- **Repeated work**: recomputation inside loops, re-parsing JSON/CSV per
  call, regex compiled per call, string building in tight loops
- **Memory**: unbounded caches, large structures retained after use,
  signals/slots keeping dead objects alive
- **Async**: blocking the event loop, `asyncio` calls without
  cancellation, sequential awaits that could batch

Do NOT report micro-optimizations without evidence ("this could be
faster"), style issues, or hypothetical scale ("what if there were a
million servers"). A finding must name the path, the cost driver, and
the expected magnitude. Unmeasurable suspicions go to Suggestions.

## Phase 3 — Fix (low-risk only)

Apply a fix ONLY when it is small, local, and provably safe:

1. State the measured/structural problem and the expected gain.
2. Smallest correct change: add a missing index, push a filter into
   SQL, hoist an invariant out of a loop, make a load lazy, add a
   `LIMIT`, reuse a compiled pattern.
3. NEVER change query semantics, cache freshness rules, or data
   ordering for performance — correctness and data freshness win over
   speed (AGENTS.md rule hierarchy).
4. Immediately after EACH modification, run the focused tests covering
   the changed code, e.g.:
   `.venv/bin/python -m pytest tests/core/services/cache tests/performance -x -q`
   For index changes also verify the schema/migration path stays
   compatible with existing user databases.
5. If a fix requires restructuring (new caching layer, async rewrite,
  service split) — do NOT implement it. Put it in Suggestions with the
  measured evidence.

## Phase 4 — Verification

Before finishing:

1. Run the full suite: `make test` — it must be green.
2. Re-measure what you changed and report before/after numbers where a
   measurement existed.
3. Re-check that no unrelated code was modified.

## Display style

Show your work to the user in a GitHub-commit-like style:

- One progress line per completed scope, formatted as a conventional
  commit subject: `audit(<scope>): <n> issue(s) found, <m> fixed`
- Findings inside the report use the same convention:
  `fix(<scope>): <short description of the perf problem>` followed by an
  indented body (file:line, cost driver, measurement, fix applied).
- Improvement proposals use `suggest(<scope>): <idea>` with the expected
  gain and the evidence.
- Keep it ASCII, monospace-friendly, no emojis.

## Report

Write the report in French, as a benevolent teacher addressing the user.
Report at the end of the session (or when stopping early), in this shape:

```
audit(<run>): <scopes completed> / <scopes remaining>
──────────────────────────────────────────────
fix(<scope>): <perf issue summary>
  <file:line> — <path and cost driver>
  measured: <baseline → result, or "structural">
  fix: <what was changed>
  tests: <focused tests run, result>

suggest(<scope>): <optimization proposal>
  <expected gain> — <evidence> — <why deferred>

notes: <paths not measurable, cache DB state, tests result>
```

- Scopes completed and scopes remaining
- Issues found: for each — file:line, cost driver, measurement,
  fix applied
- Suggestions: optimizations NOT applied (structural changes, new
  caching layers, async rewrites) with evidence, for the user to decide
- Measurements taken (before/after) and their method
- Tests run and their result
- Anything suspicious observed but NOT confirmed (with reason)
