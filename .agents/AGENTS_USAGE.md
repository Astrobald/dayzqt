# Using agents, skills and workflows from `.agents/`

This document explains how to use the agent system, **skills** (execution protocols) and **workflows** (slash commands) defined in the `.agents/` directory of the DayZQt project. Project conventions (language, quality gates, commit format) are defined in `AGENTS.md`.

---

## 1. General presentation

The `.agents/` directory is the "source of truth" for agent tooling in the project. It is organized into three layers:

```
.agents/
├── agents/           # sub-agent definitions (delegation via the skills tool)
│   ├── architecture-audit.md
│   ├── bug-audit.md
│   ├── i18n-audit.md
│   ├── logic-audit.md
│   ├── packaging-audit.md
│   ├── performance-audit.md
│   ├── security-audit.md
│   ├── test-audit.md
│   ├── theme-audit.md
│   └── ux-audit.md
├── skills/           # protocols (SKILL.md) — behavior to follow, source of truth
│   ├── <name>/SKILL.md  (10 folders, one per competency)
│   ...
└── workflows/        # slash-command orchestrators (/<name>)
    ├── audit-all.md          # executes the full suite of 10 audits
    ├── architecture-audit.md
    ├── bug-audit.md
    ├── i18n-audit.md
    ├── logic-audit.md
    ├── packaging-audit.md
    ├── performance-audit.md
    ├── security-audit.md
    ├── test-audit.md
    ├── theme-audit.md
    └── ux-audit.md
```

| Layer | Role | Typical file | How to invoke |
|-------|------|--------------|---------------|
| **Skill** | Execution protocol (phases, scopes, correction policy, report format) | `skills/<name>/SKILL.md` | Invoke the skill `<name>` with scope arguments — in-session execution |
| **Agent** | Definition of the sub-agent in charge of applying a skill's protocol | `agents/<name>.md` | Delegate to the sub-agent (task dispatch or `@<name>`, depending on the tool) |
| **Workflow** | Slash-command orchestrator calling one or more agents with scopes | `workflows/<name>.md` | Invoked by its slash-command name, e.g. `/audit-all` |

Key rule: an **agent** only executes the corresponding **skill**. The `SKILL.md` file is the normative reference; `agents/<name>.md` is only a thin delegation layer.

## 2. The 10 available competencies

Each competency has a name, a description, a protocol, and an application domain.

| Competency | Purpose | Can modify code? | Typical scopes |
|------------|---------|------------------|----------------|
| `architecture-audit` | Structural review (layers, DI, contracts, SOLID) | No (report-only) | file, directory, global |
| `bug-audit` | Hunt for real defects: crashes, races, leaks, error handling | Yes (minimal diffs) | file, directory |
| `logic-audit` | Intent mismatch and end-to-end flow coherence | Yes (minimal) | file, directory, flow |
| `security-audit` | Defensive vulnerability hunt (injection, path traversal, deserialization, secrets, SSRF, crypto…) | Yes (minimal) | file, directory |
| `ux-audit` | GUI usability defects (feedback, translations, widgets, blocking flows) | Yes (minimal corrections) | file, directory GUI |
| `i18n-audit` | pot/po/mo catalogs, `_()`/`ngettext()` coverage, placeholders, plurals | Yes (corrections + `make i18n`) | file, directory, global |
| `performance-audit` | Measure first (SQLite <100ms, startup <3s), low-risk fixes only | Yes (low-risk) | file, directory, global |
| `test-audit` | >90% coverage, test quality, taxonomy guard, adds tests without weakening them | Yes (test additions only) | `tests/`, `coverage:<path>`, `tests:taxonomy`, `tests:critical` |
| `packaging-audit` | Version/spec/debian/Makefile/requirements consistency, static checks only | No (static checks only) | global |
| `theme-audit` | Theme JSON validation, schema, palette, wiring, theme leaks into `core/` | Yes (minimal corrections) | `theme:json`, `theme:registry`, `theme:rendering`, file |

## 3. Scope notion

A **scope** is, depending on the competency, either:

- a **single file**, or
- a **single directory** — the files directly inside it; each subdirectory is a separate scope to be listed explicitly (non-recursive semantics defined by each SKILL.md).

Several competencies also accept **global scopes**:

| Competency | Global scopes | Meaning |
|------------|---------------|---------|
| `architecture-audit` | `architecture:layers`, `architecture:flows`, `architecture:entrypoints`, `architecture:duplication`, `architecture:dead-code` | Cross-cutting structural reviews |
| `logic-audit` | `flow:<name>` | End-to-end user flow (e.g. `flow:install-mod`) |
| `i18n-audit` | `i18n:catalogs`, `i18n:code`, `i18n:coverage` | Catalog consistency, `_()` coverage, translation coverage |
| `performance-audit` | `perf:startup`, `perf:cache`, `perf:servers` | Startup path, SQLite cache, server query path |
| `test-audit` | `coverage:<path>`, `tests:taxonomy`, `tests:critical` | Production coverage, taxonomy guard, critical paths |
| `packaging-audit` | `packaging:version-sync`, `packaging:spec`, `packaging:debian`, `packaging:makefile` | Release-metadata consistency areas |
| `theme-audit` | `theme:json`, `theme:registry`, `theme:rendering` | Theme files, registry, palette→stylesheet path |

## 4. How to invoke a competency (skill)

Invoke the skill by name and pass the scope(s) as arguments — the exact mechanism depends on the agent tool (skill invocation, slash command, or plain-language request). Example request:

```text
Run the bug-audit skill on core/services/cache.py
```

- skill: competency name (e.g. `bug-audit`, `i18n-audit`, `test-audit`, `theme-audit`…).
- arguments: one or more scopes separated by spaces (files, directories, or global scopes depending on the competency).

**Execution flow of a skill:**

1. The agent reads `skills/<name>/SKILL.md` in full and follows its protocol exactly.
2. It proceeds **scope by scope, in order**.
3. For each scope, it applies the four phases:
   - **Phase 1 — Reconnaissance (no changes)**: full read, public surface mapping, callers/callees, asyncio/Qt/DB/i18n patterns.
   - **Phase 2 — Analysis**: search for **confirmed** defects only (no hypotheses, no "could be cleaner").
   - **Phase 3 — Fix**: smallest correct diff; after **each** modification, run the targeted tests.
   - **Phase 4 — Verification**: full suite `make test` (green), `make quality` if annotations/imports were touched.
4. Final report in English, GitHub-commit style, with markers `fix(<scope>):`, `suggest(<scope>):`, `notes:` and a summary block `audit(<run>): ...`.

## 5. How to invoke an agent (sub-agent)

An agent is defined in `agents/<name>.md`. Its sole mission is to execute the protocol of `skills/<name>/SKILL.md`.

- If you invoke an agent, it first reads its `SKILL.md`, then applies the protocol on the provided scope(s).
- If no scope is provided, the agent asks which to audit (file, directory, or the competency's standard global scope) rather than guessing.
- It works autonomously through the list of scopes and stops only when blocked: tests cannot be made green, an architectural decision is needed, or the requirement is ambiguous.

Expected result example per completed scope:

```
audit(core/services): 2 bug(s) found, 2 fixed
```

## 6. How to invoke a workflow

A workflow is a slash command defined in `workflows/<name>.md`. It is an orchestrator: it calls one or more agents with the given scopes.

The main workflow is `/audit-all` (`workflows/audit-all.md`). It executes the full suite of 10 audits in this order:

1. `architecture-audit`
2. `bug-audit`
3. `logic-audit`
4. `security-audit`
5. `ux-audit`
6. `i18n-audit`
7. `performance-audit`
8. `test-audit`
9. `packaging-audit`
10. `theme-audit`

Rules of `/audit-all`:

- Each agent reads its `SKILL.md` and follows its protocol exactly.
- `architecture-audit` is **report-only**; the others may apply minimal corrections.
- Agents execute **sequentially** on overlapping scopes (to avoid edit conflicts), or on partitioned scopes so no file is touched by two agents at once.
- All reports are collected and presented as a consolidated summary.

For unit workflows (`/bug-audit`, `/security-audit`, etc.), the same principle applies: they invoke the agent of the corresponding competency on the scope(s) passed as argument.


## 7. Report format

Audit reports are written in English, in the style of a benevolent teacher, with GitHub-compatible style (monospace, no emojis, ASCII).

Typical structure:

```
audit(<run>): <scopes completed> / <scopes remaining>
──────────────────────────────────────────────
fix(<scope>): <summary of defect or gap>
  <file:line> — <failure scenario>
  fix: <what was changed>
  tests: <targeted tests run, result>

suggest(<scope>): <improvement proposal>
  <why it is better>

notes: <unconfirmed suspicions, dead code proposals, test results>
```

Markers used in the report body:

- `fix(<scope>):` — confirmed defect and correction applied (or coverage gap filled by a test).
- `suggest(<scope>):` — improvement proposal **not applied** (user decides).
- `bug(<scope>):` — real bug discovered while writing tests (reported, not fixed by test-audit; belongs to bug-audit).
- `notes:` — observations, coverage before/after, taxonomy status, test results.

## 8. Project rules to respect (AGENTS.md)

Any intervention via `.agents/` must respect the project conventions defined at the root in `AGENTS.md`:

1. **Communication**: English for exchanges, English for code.
2. **Quality**: strict PEP 8, Black (max 88 characters), mypy `--strict`, type hints mandatory on all public functions, flake8 (E203, W503, E501 ignored).
3. **i18n**: UI strings use `gettext` via `core.i18n` (`_()`, `ngettext()`). Never call `_()` at module level or in default arguments — only at runtime. Never translate logs, exceptions, config keys, technical values, or docstrings. After modifying UI strings, run `make i18n`.
4. **Docstrings and comments**: describe current behavior only. No history, no references to audit documents, issue numbers, or P1/P2/P3 identifiers.
5. **Tests**: >90% coverage on critical paths, pytest, test taxonomy respected (no `tests/services`, `tests/utils`, `tests/gui/settings`, `tests/core/{servers,cache,mods,network,security}`).
6. **Commits**: `type(scope): subject` format (conventional commits), subject ≤ 50 characters, imperative mood. Ask before creating a commit.
7. **Security**: no hardcoded secrets, external data validation, specific error handling with logging.

## 9. Usage examples

Audit a single file for bugs:

```text
Run bug-audit on core/services/cache.py
```

Audit an entire directory for security:

```text
Run security-audit on gui/theme
```

Check coverage of a production module:

```text
Run test-audit on coverage:core/services/cache
```

Run the full audit suite on the application core:

```text
/audit-all core/ gui/
```

Audit theme files only:

```text
Run theme-audit on theme:json
```

## 10. Quick recap: skill vs agent vs workflow

| You want to… | Use… | Entry |
|--------------|------|-------|
| Execute a precise audit protocol on files | **Skill** | invoke the skill `<name>` with scope arguments |
| Delegate to an autonomous sub-agent | **Agent** | delegate to the sub-agent (task dispatch or `@<name>`) |
| Launch an orchestrated audit or full suite | **Workflow** | slash command, e.g. `/audit-all` or `/bug-audit <scopes>` |

If unsure which competency to choose, start with `architecture-audit` (report-only, risk-free) to understand the structure, then call targeted competencies (`bug-audit`, `security-audit`, `test-audit`, etc.) as needed.

## 11. Tool compatibility

The protocol, scopes, report markers, and project rules described above are tool-agnostic: any agent capable of reading `.agents/skills/`, dispatching sub-agents, or running slash-command workflows can use this system. The only tool-specific part is how the tool discovers `.agents/` (native support or a symlink from its own configuration directory). No environment-specific adaptation of the files themselves is required.

