---
name: architecture-audit
description: Systematic architecture review of the whole application and of individual directories. Verifies that the layering (gui → controllers → services → data), dependency direction, module boundaries, contracts between layers, and SOLID/clean-code principles match the project's stated architecture, and that business flows stay coherent across layers. Produces a report with concrete suggestions — it does NOT refactor code. Use for periodic or on-demand architecture audits.
---

# Architecture Audit Protocol

Audit the scopes given in the user's prompt, **in order**. Unlike the
other audit skills, this one is **report-only**: it never modifies
source code. Architecture findings are structural by nature — changing
them is a product/architecture decision reserved for the user. The
output is a precise report of confirmed mismatches plus concrete
suggestions.

A scope is one of:

- a **global scope** (prefixed `architecture:`), covering the whole
  application cross-sectionally:
  - `architecture:layers` — dependency direction and layer purity,
  - `architecture:entrypoints` — wiring: `main.py`,
    `gui/composition_root.py`, `core/application_context.py`,
    `core/global_services.py`,
  - `architecture:flows` — hand-off contracts of the critical business
    flows across layers,
  - `architecture:duplication` — duplicated logic spread across modules,
  - `architecture:dead-code` — unreachable modules, unused public APIs,
    orphaned services.
- a **file** or a **directory** — same semantics as logic-audit: a
  directory covers the files **directly inside** it; subdirectories are
  distinct scopes audited later in the list, so coverage is exhaustive
  and non-overlapping.

## Continuous execution

Work autonomously through the whole list — do NOT stop after a finding
or ask for confirmation between scopes:

- Global scopes are audited once; directory scopes each get a pass.
- Only pause for the user when the architecture intent itself is
  ambiguous (docs, code and tests disagree on the intended layering).
- Track progress in `logs/architecture_audit_progress.md` (append one
  line per completed scope: date, scope, findings count). Read it at the
  start and resume after the last completed scope if the list was
  interrupted.
- Context is finite: if you sense the session approaching its limit,
  finish the current scope cleanly, update the progress file, and
  report — the next run resumes from there.

## Reference architecture

DayZQt's intended layering (from `AGENTS.md` and the codebase layout):

- `gui/` — presentation only: widgets, dialogs, controllers. No direct
  filesystem/network/domain persistence logic.
- `core/controllers` — orchestration between UI and services.
- `core/services` — domain/business logic (mods, servers, steam,
  config, cache).
- `core/data`, `core/types`, `core/interfaces`, `core/config`,
  `core/constants`, `core/decorators` — supporting layers.
- `core/utils`, `core/i18n` — cross-cutting helpers.
- `main.py`, `gui/composition_root.py`, `core/application_context.py`,
  `core/global_services.py` — composition root / DI wiring: the ONLY
  place where concrete services are instantiated and injected.
- `tests/` — mirrors the structure; tests are not production code.

Dependency rule: dependencies point **inward/downward** (gui → core,
controllers → services → data/utils). `core/` must never import from
`gui/`. Services must not reach into Qt widgets. The composition root
is the only layer allowed to know all concretes.

## Phase 0 — Inventory (no changes)

Before analyzing, build the structural map:

1. **Import graph**: for each module in scope, list its intra-project
   imports (`rg "^(from|import) (core|gui|main)"`). Note direction,
   depth (direct vs transitive), and any cycle.
2. **Layer assignment**: classify each module into the reference
   architecture layers above.
3. **Public surface**: for each module/class, list public methods and
   who calls them (entry points of the module's contract).
4. **Composition root reach**: which services are instantiated in
   `composition_root.py`/`application_context.py`/`global_services.py`
   vs. constructed ad-hoc inside other modules (service locator /
   hidden DI anti-pattern).
5. For flow scopes, sketch the data path `gui → controller → service →
   data → external` and mark each layer crossed.

## Phase 1 — Analysis

For each scope, check the following. Report only **confirmed**
mismatches — name the concrete scenario where the structure produces
a wrong or fragile outcome. No style opinions, no "could be nicer"
refactors.

### Global scopes

- **Layer violations**: `core/` importing `gui/`, services importing
  widgets or `QApplication`, controllers bypassed by gui calling
  services directly, persistence logic inside gui modules, Qt types in
  `core/data` or `core/types` signatures.
- **Dependency direction**: upward imports (utils importing services,
  types importing controllers), circular imports between packages,
  sibling-package cycles (`core/services` ↔ `core/data`).
- **Composition root leaks**: concrete instantiation outside the
  composition root, singletons/global mutable state used as a service
  locator, `global_services.py` acting as a grab-bag bypassing DI.
- **Interface integrity**: classes inheriting ABCs/Protocols but
  silently widening/narrowing signatures; interfaces that no longer
  match their single implementation; fat interfaces forcing clients to
  depend on methods they never call (ISP).
- **Contract drift across layers**: DTO/TypedDict/dataclass shapes that
  diverge between producer and consumer (serialization boundaries,
  SQL mapping, Steam/A2S/DZSA response parsing, signal payloads).
- **Duplication**: same logic re-implemented in several modules
  (path resolution, mod-id parsing, retry/backoff, progress reporting)
  instead of shared in one place — report each cluster with its
  locations.
- **Dead code**: modules never imported, public methods with zero
  callers, unreachable branches, abandoned parallel implementations.
- **Flow coherence** (architecture:flows): for the critical flows
  (launch DayZ, install/update mods, refresh server list, connect
  direct), verify each layer hand-off propagates the same value/type
  and that failure/cancellation paths exist at every boundary — but
  report only structural gaps (missing layer, swallowed error,
  fire-and-forget task whose result is needed), not per-function logic
  bugs (those belong to logic-audit).

### Directory/file scopes

- Does the module's internal structure match its responsibility (SRP)?
  A file doing persistence + networking + formatting is a finding.
- Are its imports consistent with its layer? Does it hide Qt or IO
  behind an interface its callers can rely on?
- Are its public methods actually used by the expected callers, with
  the signatures they assume?
- Does it duplicate logic owned by another module (name the owner)?
- Are there dead public APIs kept "just in case" (YAGNI violation)?

## Evaluation criteria

A scope "passes" when, for every checked item, the structure matches
the contract. Candidate findings:

- **Wrong layer**: code lives in a layer that cannot see its
  dependencies or that forces others to depend upward.
- **Broken boundary**: a hand-off between layers loses, renames, or
  re-types data; a required layer is skipped.
- **Hidden dependency**: construction/import-time side effect that
  makes the module unusable without global state.
- **Leaky abstraction**: internal details of a lower layer exposed
  through the upper layer's API.
- **Contract mismatch**: interface/DTO/serialization shape disagrees
  with a real caller or producer.
- **Duplication cluster**: ≥2 implementations of the same rule that
  can drift independently.
- **Dead weight**: code with no reachable caller and no test pinning
  it as intentional.

## Report

No code changes are made. Write the report in French, as a benevolent
teacher: for each finding explain what the structure was *meant* to
guarantee, what it *actually* guarantees, and why it matters.

```
logic(architecture-audit): <scopes completed> / <scopes remaining>
──────────────────────────────────────────────
arch(<scope>): <structural finding summary>
  <file:line or module> — intended: <layering/contract> /
  actual: <observed structure>
  impact: <concrete scenario that goes wrong or becomes fragile>
  suggestion: <minimal refactor proposal, named modules/moves>

q(<scope>): <ambiguous architecture intent needing a decision>
  <why the contract sources disagree>

suggest(<scope>): <proposal for clearer structure>
  <why it improves correctness or maintainability>

notes: <suspicious but unconfirmed, import-graph anomalies>
```

- Scopes completed and scopes remaining
- Findings: for each — location, intended vs actual, concrete impact,
  minimal suggestion
- Ambiguities: layering questions that need a product decision
- Suggestions: structural improvements spotted along the way (these
  are NOT applied — the user decides)
- Import-graph anomalies observed but not confirmed as defects
