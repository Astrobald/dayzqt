---
name: logic-audit
description: Systematic intent/logic audit over a single file, directory, or end-to-end user flow. Verifies that each function actually accomplishes what its contract (name, docstring, interface, callers, tests) promises, and that whole business processes stay coherent from the initial user interaction (button click, menu action, shortcut) to the final expected result. Finds plausible-but-wrong outcomes, semantic mismatches, broken workflows, and lost data across layers. Use for periodic or on-demand logic audits.
---

# Logic Audit Protocol

Audit the scopes given in the user's prompt, **in order**. A scope is one of:

- a single file,
- a single directory — covers the files **directly inside** it; each
  subdirectory is a distinct scope audited later in the list, so a
  directory scope never recurses into its own subdirectories. This
  keeps coverage exhaustive and non-overlapping when the orchestrator
  enumerates every directory. Exception: asset-only directories without
  Python files (e.g. `gui/resources`) are audited as a single scope
  covering their whole subtree — check the data files (theme JSON,
  stylesheets) against the code that consumes them,
- an **end-to-end flow** described by its entry point (e.g. "Play DayZ button",
  "install mod from server browser", "refresh server list") — trace it from
  the user-facing trigger to the terminal outcome.

This audit is NOT a bug hunt. A function can be bug-free (no crash, no
exception, tests green) and still be logically wrong: it computes a
plausible result that does not match its purpose, skips a required step,
uses the wrong variable, returns a value callers misinterpret, or
implements a workflow in an order that produces a subtly wrong outcome.
The question for every function is: **does it do what it is supposed to
do, for its callers, in every reachable scenario?** The question for every
flow is: **does the user's action reach the expected final state, with
consistent data, in every reachable scenario — including partial failure,
retry, and cancellation?**

## Out of scope (non-objectifs)

This skill does not cover:

- pure security defects (injection, path traversal, hardcoded secrets) → `security-audit` ;
- performance issues (SQLite queries > 100 ms, startup > 3 s) → `performance-audit` ;
- pure style or formatting issues → Black / flake8 ;
- i18n catalog coverage → `i18n-audit` ;
- cosmetic refactors or hypothetical redesigns.

A logic-audit finding must name a concrete scenario where the outcome differs from the declared intent.

## Continuous execution

Work autonomously through the whole list — do NOT stop after a finding or
ask for confirmation between files:

- After each confirmed finding is resolved (fixed or explicitly deferred
  with the user's agreement), immediately continue to the next file in
  the current scope, then to the next scope.
- Only pause for the user when: a fix requires an architectural decision,
  the intended behavior is genuinely ambiguous (docstring, tests and
  callers disagree), or the requirement is unclear.
- Track progress in `logs/logic_audit_progress.md` (append one line per
  completed scope: date, scope, findings fixed/deferred). Read it at the
  start and resume after the last completed scope if the list was
  interrupted.
- Context is finite: if you sense the session approaching its limit,
  finish the current file cleanly (tests green), update the progress
  file, and report — the next run resumes from there.

## Phase 0 — Flow inventory (no changes)

Before touching any file, build the map of **business flows** the audit
must cover. This phase is mandatory when the scope is a directory or a
flow; it is a quick pass for a single file.

1. Identify **entry points** — anything a user can trigger:
   - Qt signals/slots wired to widgets (`clicked`, `triggered`,
     `activated`), keyboard shortcuts, context-menu actions, drag-and-drop,
     tray/menu actions, CLI args, scheduled timers.
   - Public service methods invoked by controllers or composition root.
2. For each entry point, identify the **terminal outcome** the user (or
   the system) expects:
   - a persisted state change (DB row, config file, ACF entry, mod on
     disk, registry),
   - a visible UI state (button label/color, list refresh, dialog, toast,
     progress completion),
   - a launched process (game, download, Steam command),
   - an emitted domain event / log line.
3. Sketch the **data path** between them as a chain of
   `input → validation → transformation → persistence → output/notification`,
   noting each layer crossed (gui → controller → service → data/cache →
   external). Mark where the value is transformed, renamed, or re-typed.
4. Identify **business invariants** the flow must preserve (e.g. "a mod
   installed in library A is never removed from library B", "server list
   never shows stale rows after a refresh", "play button reflects process
   state within the grace period") and **state machines** (button labels,
   download status, mod lifecycle).
5. Record the inventory in the progress file before proceeding. A flow with
   no identified terminal outcome is itself a finding (dead intent).

## Phase 1 — Reconnaissance (no changes)

For each file in scope:

1. Read the file completely.
2. For each public function/method, establish its **contract**:
   - name and docstring (what it claims to do),
   - signature and return type (what callers receive),
   - interface it implements (ABC/Protocol it must satisfy),
   - every caller (`grep`/`rg` across `core/`, `gui/`, `main.py`,
     `tests/`) — how the result is actually consumed,
   - its tests — what behavior they pin down.
3. Note side effects: mutations of input arguments, writes to files/DB,
   emitted signals, state stored on `self`, callbacks invoked.
4. Note async patterns, Qt signals/slots, threading — places where
   "what runs when" changes the outcome.
5. For flow scopes, additionally map each function to its position in the
   Phase 0 data path and note the **hand-off contract** between adjacent
   steps (argument types, signal payloads, return values, exceptions).

## Phase 2 — Analysis

For each function, walk its contract against its implementation and look
for **confirmed intent mismatches**:

- **Wrong outcome, no error**: the code runs fine but produces a result
  that contradicts its name/docstring/contract (wrong field used, wrong
  branch taken, inverted comparison that happens to look right).
- **Missing or reordered steps**: a workflow skips a required step or
  performs steps in an order that yields a different result than
  intended (e.g. validate after mutate, notify before persist).
- **Contract lies**: return value doesn't match the declared type or the
  documented semantics; `None`/empty returned where callers expect data;
  exceptions documented but never raised (or raised undocumented).
- **Caller assumption violations**: the function assumes input shape,
  ordering, or state that at least one real caller does not guarantee.
- **Silent semantic drift**: defaults, thresholds, units (bytes vs MB,
  seconds vs ms), or encodings that differ from what callers/tests
  assume.
- **Dead intent**: code paths that can never produce the documented
  outcome (unreachable branches, conditions always true/false given real
  inputs).
- **Side-effect surprises**: mutations or emissions callers do not
  expect and cannot observe, causing wrong downstream behavior.

For **flows**, additionally check these end-to-end failure modes:

- **Broken chain**: a step in the flow is never invoked — a signal not
  connected, a callback never registered, a return value discarded, a
  branch that skips the rest of the pipeline. The user's action dies
  silently.
- **Lost or distorted data**: an intermediate result is not propagated
  (ignored return value, signal payload mismatched with slot signature,
  dict key renamed between layers, type narrowed/widened incorrectly).
  Compare the value at the entry point with the value consumed at the
  terminal step.
- **State desync**: UI state, in-memory model state, and persisted state
  diverge after the flow (e.g. list shows stale rows, button label lags
  behind process state, cache not invalidated). Check every place state
  is mirrored.
- **Missing terminal feedback**: the operation reaches its terminal state
  but the user is never informed (no dialog, no toast, no list refresh,
  no progress completion, no error message on failure). Also the inverse:
  feedback claims success while the terminal state was not reached.
- **Invariant violations**: the flow can produce a state forbidden by a
  business rule (negative counts, duplicate installs, mod moved to the
  wrong library, server entry duplicated, config key corrupted). Trace
  boundary inputs.
- **Idempotency / reentrancy**: triggering the flow twice (double click,
  retry, concurrent invocation, re-entrant signal) produces a different
  or corrupted result instead of being a no-op or a safe repeat. Check
  guards, locks, and "already in progress" states.
- **Partial failure without compensation**: a multi-step flow fails
  midway and leaves the system half-applied (file written but DB not
  updated, mod downloaded but not registered, ACF edited but file not
  moved). Check rollback/compensation or at-least-once semantics.
- **Ordering violations across layers**: persist before validate,
  notify before commit, mutate shared state before acquiring the lock,
  emit a signal before the data it carries is ready.
- **Async/timing drift**: missing `await`, fire-and-forget tasks whose
  result is needed later, Qt signals delivered across threads without
  `Qt.QueuedConnection`, callbacks running after the owning object is
  destroyed, grace-period timers not cancelled. Trace "what runs when".
- **Contract drift across layers**: a DTO/TypedDict/dataclass changes
  shape in one layer but not in the adapter that crosses the boundary
  (serialization, SQL mapping, JSON parsing of Steam/A2S/DZSA responses).
- **Fallback illusion**: a cached/fallback result is presented as if it
  were a fresh successful result, hiding a network failure (see project
  constraint: network failure means DayZ is unplayable — caches must not
  give that illusion).

For each candidate finding, explicitly write down:

1. What the function/flow is **supposed** to do (cite the contract
   source: docstring line, interface, test, caller expectation, or
   functional spec in `docs/`/`README.md`/issue).
2. What it **actually** does in a concrete reachable scenario.
3. Why the gap matters to a real caller or user.

Do NOT report style issues, hypothetical redesigns, performance
concerns, or "could be clearer" refactors. A finding must name a
concrete scenario where the outcome differs from the intent. If the
intent itself is ambiguous, report it as a question for the user rather
than a defect.

## Evaluation criteria (functional intent checklist)

Use this checklist to decide whether a flow/function satisfies its
functional intent. A "no" on any item is a candidate finding until
explained by the contract.

- **Trigger**: every documented user action has a wired handler; no dead
  buttons/menus.
- **Input fidelity**: the value captured at the UI equals the value
  entering the domain layer (no truncation, no default substitution, no
  encoding change).
- **Validation**: all external inputs (user, network, filesystem, config)
  are validated before use; invalid input produces a user-visible error,
  not a crash or a silent skip.
- **Preconditions**: the flow checks required state (logged in, game
  installed, disk space, network) and refuses cleanly when unmet.
- **Core computation**: the domain result matches the documented rule
  (filtering, sorting, matching, dependency resolution, path resolution).
- **Persistence**: every state change the user expects is actually
  written, and only the intended rows/fields change.
- **Propagation**: the result of each step reaches the next step with the
  same value and type.
- **Terminal UI**: the UI ends in the state the user expects (label,
  color, enabled/disabled, list contents, progress 100%).
- **Failure path**: on error, the UI shows a meaningful message, state
  is not left half-applied, and retry is possible.
- **Cancellation**: long operations can be cancelled and leave a
  consistent state.
- **Reentrancy**: repeated/concurrent triggers are safe.
- **Observability**: the operation is logged with enough context to
  diagnose a failure (no secrets logged).

## Phase 3 — Resolve (minimal diffs)

For each confirmed intent mismatch:

1. State the intended vs actual behavior and the chosen resolution in
   one or two lines.
2. Apply the smallest correct change so the code matches its contract —
   or, when the contract itself is wrong, fix the contract (docstring,
   interface, caller) instead of the code. Follow AGENTS.md conventions
   (type hints, Black formatting, English identifiers, ASCII-only
   sources).
3. For flow-level findings, prefer fixing the **hand-off** (the boundary
   where data is lost or distorted) over patching an internal function.
4. Immediately after EACH modification, run the focused tests covering
   the changed code, e.g.:
   `.venv/bin/python -m pytest tests/<area> -x -q`
   Fix regressions before moving on. If existing tests pin down the
   *wrong* behavior, update them and say so explicitly in the report.

## Phase 4 — Verification

Before finishing:

1. Run the full suite: `make test`
   It must be green. If it is not, fix the cause — never leave failing
   tests.
2. Run `make quality` if the changes touched type annotations or
   imports.
3. Re-check that no unrelated code was modified.
4. If any user-facing string was added or changed, confirm it goes
   through `_()`/`ngettext()` at runtime and run `make i18n-status`
   to verify catalog consistency.
5. Confirm new tests follow the project taxonomy (`tests/core`,
   `tests/gui`, or an allowed top-level category) — no parallel
   taxonomies.
6. For every flow touched, re-run the Phase 0 checklist mentally (or via
   an added test) end to end: trigger → terminal state.

## Phase 5 — End-to-end functional verification

For each flow in scope, produce at least one **reproducible scenario**
that exercises the whole chain and confirms the terminal state:

- Describe the setup (preconditions), the action (exact user gesture),
  and the expected terminal state (UI + persisted + process).
- If a test covers it, run it and record the result. If none exists, add
  a focused regression test when feasible (controller/service level,
  mocking external I/O), otherwise record it as a manual verification
  step in the report.
- On failure, the scenario becomes a finding with the failing step
  identified.
- The test must assert real behavior, not mock the subject away;
  external I/O (Steam, network, filesystem) may be mocked, but the
  domain logic under audit must run for real.

## Display style

Show your work to the user in a GitHub-commit-like style:

- One progress line per completed scope, formatted as a conventional
  commit subject: `logic(<scope>): <n> finding(s) fixed, <m> deferred`
  e.g. `logic(core/services): 2 findings fixed, 1 deferred` or
  `logic(flow:play-dayz): 1 finding fixed, 0 deferred`
- Findings inside the report use the same convention:
  `fix(<scope>): <short description of the intent mismatch>` followed by
  an indented body (file:line, intended vs actual, resolution applied).
  Flow findings prefix the scope with `flow:` (e.g. `flow:install-mod`).
- Open questions use `q(<scope>): <ambiguous intent>`.
- Suggestions use `suggest(<scope>): <idea>`.
- Keep it ASCII, monospace-friendly, no emojis.

## Report

Write the report in French, as a benevolent teacher addressing the user:
explain each finding in terms of what the function/flow was *meant* to do,
what it *really* did, and why the gap matters. Report at the end of the
session (or when stopping early), in this shape:

```
logic(<run>): <scopes completed> / <scopes remaining>
──────────────────────────────────────────────
fix(<scope>): <intent mismatch summary>
  <file:line> — intended: <contract> / actual: <behavior>
  fix: <what was changed>
  tests: <focused tests run, result>

flow(<scope>): <end-to-end finding summary>
  entry: <trigger>  terminal: <expected final state>
  broken at: <file:line> — <where the chain stops or distorts data>
  fix: <what was changed>
  scenario: <reproducible check, result>

q(<scope>): <ambiguous intent needing a decision>
  <why the contract sources disagree>

suggest(<scope>): <proposal for clearer logic>
  <why it improves correctness or maintainability>

notes: <suspicious but unconfirmed, tests result>
```

- Scopes completed and scopes remaining
- Findings: for each — file:line, intended vs actual, resolution applied
- Flows: for each — entry trigger, terminal state, broken step, fix
- Ambiguities: intents that could not be resolved without a product
  decision — listed for the user to arbitrate
- Suggestions: concrete proposals spotted along the way (clearer
  algorithms, missing validations, better contracts). These are NOT
  applied — list them so the user can decide
- Evaluation criteria: which checklist items failed and where
- End-to-end scenarios: reproducible checks run and their result
- Tests run and their result
- Anything suspicious observed but NOT confirmed (with reason)
