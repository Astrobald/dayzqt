# AGENTS.md — DayZQt Project Guidelines

## Overview

DayZQt is a Python project hosted on GitHub (`Astrobald/dayzqt`). It is a modern
launcher for DayZ with server browser and mod management, built on PyQt6 + asyncio.

## Essential Rules

### Communication
- **Language**: French for discussion, English for code
- **Action**: Analyze quickly, implement directly
- **Clarity**: Ask questions only when requirements are ambiguous or conflicting.
  Major changes = architecture modifications, API changes, or breaking changes affecting >1 file
- **Python environment**: Use the project's virtual environment (`.venv/bin/python`) when possible

### Code Quality
- **Strict PEP 8**: 4 spaces, max 88 characters (Black formatter)
- **Type hints**: Mandatory for all public functions (mypy configured in pyproject.toml)
- **Clean Code**: Functions concise, extract complex logic into helpers; classes single-responsibility
- **SOLID**: Single Responsibility, Open/Closed, Liskov Substitution, Interface Segregation, Dependency Inversion
- **Naming**: snake_case for functions/variables, PascalCase for classes, UPPER_CASE for constants
- **Imports**: stdlib → third-party → local (alphabetically within groups)
- **flake8**: Ignores E203, W503, E501 (line length for logs/docstrings)
- **Type hint example**: `def calculate_hash(path: Path) -> Optional[str]:`
- **Icons**: Icon glyphs are written as Unicode escapes (`"\u2705"`, `"\U0001f4e5"`) so the sources stay ASCII-only; guarded by `tests/test_no_literal_icon_glyphs.py`.
- **Docstrings**: Describe current behavior only. No historical context, no `(compatibility)`, no `for API compatibility`, no references to internal audit documents by path/date, issue numbers, or audit identifiers (P1/P2/P3...). This applies to inline comments too. Kept shims must have factual docstrings; internal aliases get a neutral one-line description.
- **Comments**: Describe current behavior only. Do not reference audit items, issue numbers, or refactoring history — the history is not kept, so such references are orphaned and must not be added.

### Performance
- **SQLite**: Unified cache, queries <100ms, data freshness prioritized
- **Lazy loading**: Load only what is necessary
- **Metrics**: Log execution time and memory usage for critical operations
- **Profiling**: Use tools (cProfile, snakeviz) to identify bottlenecks

### Robustness
- **Error handling**: Specific try/except with logging, custom exceptions for domain errors
- **Validation**: External parameters from user input or network only
- **Security**: No hardcoded secrets, user data validated
- **Python 3.12+**: Compatibility guaranteed (minimum 3.12)
- **Code Review**: All changes require peer review; verify tests, types, and security

### Commits
- **Ask first**: Always ask the user before creating a commit; the user
  handles pushing themselves.
- **No attribution**: Do NOT add "Generated with ..." lines or
  `Co-Authored-By` trailers to commit messages.
- **Format**: `type(scope): subject` (conventional commits)
- **Types**: feat, fix, refactor, docs, test, chore
- **Subject**: ≤50 chars, imperative mood
- **Body**: Wrap at 72 chars, explain what and why (when needed)
- **Footer**: `BREAKING CHANGE:` for API changes, `Closes #123` for issues

### Documentation
- **When**: Update docs for public API changes, new modules, or breaking changes
- **Format**: Google-style docstrings, README.md for project overview
- **Docstrings**: Describe the current behavior only. No historical context, no `(compatibility)`, no `for API compatibility`, no references to internal audit documents by path/date, issue numbers, or audit identifiers (P1/P2/P3...). This applies to inline comments too. Kept shims must have factual docstrings; internal aliases get a neutral one-line description.
- **Comments**: Describe current behavior only. Do not reference audit items, issue numbers, or refactoring history — the history is not kept, so such references are orphaned and must not be added.

### Tests
- **Coverage**: >90% of code, prioritize critical paths
- **Types**: Unit, integration, end-to-end (pytest)
- **Regression**: Fix immediately if tests fail after changes
- **pytest**: All tests must pass before commit
- **Run**: `make test` or `.venv/bin/python -m pytest -v --tb=short -n auto`
- **Coverage**: `make coverage`
- **Taxonomy**: `tests/core` and `tests/gui` mirror the production packages.
  Top-level business/cross-layer categories are allowed: `config`, `external`,
  `security`, `flows`, `integration`, `performance`, `scripts`. Do not add
  parallel taxonomies (`tests/services`, `tests/utils`, `tests/gui/settings`,
  `tests/core/{servers,cache,mods,network,security}`).
- **Guard**: `tests/test_architecture_taxonomy.py` enforces the taxonomy.

## Quality Tools
- **Black**: Auto-formatter
- **mypy**: Strict type checking (`--strict` mode)
- **flake8**: Linting with default config
- **pytest**: Testing framework with coverage
- **Run**: `make quality` (format + lint + type-check + pylint)

## DayZQt Specific

### Architecture
- **Decoupled services**: Each class has one responsibility, communicate via interfaces
- **SQLite cache**: 15k+ servers, transparent migration, queries <100ms
- **Performance**: Startup <3s, responsive interface
- **Mods**: Sequential Steam Workshop downloads with monitoring and error recovery

### Internationalization (i18n)
- UI strings use gettext via `core.i18n`: `_("English msgid")` for singular,
  `ngettext(singular, plural, n)` for plurals. English is the source language.
- Catalogs live in `core/i18n/locales/<lang>/LC_MESSAGES/dayzqt.{po,mo}`;
  template at `core/i18n/dayzqt.pot`. Languages: en (source), fr, es, pt, de,
  ru, ja, zh, ar.
- After changing UI strings, run `make i18n` to re-extract and recompile.
- Never call `_()` at module/class level or in default args — the catalog
  loads at startup before widgets are built; call it at runtime only.
- Do not translate logs, exceptions, config keys, technical values, or
  docstrings. Keep `{}` placeholders and HTML markup intact in msgids.
- Beware shadowing: `_` is the gettext function — do not reuse it as a
  throwaway variable name in functions that also call `_()`.

### Theming
- Themes are data-driven: JSON files in `gui/resources/themes/` (bundled) or
  `<user config>/themes/` (user overrides by `name`). Resolved by
  `gui.theme.theme_registry`; built-in `Native`/`Light`/`Dark` stay in code.
- Format and rules for non-programmers: `gui/resources/README.md`.
- `Native` is reserved (OS-following); user-dir JSON may redefine `Light`/`Dark`
  (last entry of `theme_search_dirs` wins, built-ins are the fallback).

### Priorities
1. **Functionality**: Working code
2. **Performance**: Measurements and optimizations
3. **Maintainability**: Clean and documented code
4. **Security**: Validation and error handling

### Rule Hierarchy (when conflicts occur)
1. **Security** > all other rules
2. **Tests green** > code style preferences
3. **Simplicity** > premature optimization
4. **User requirements** > internal architecture preferences

## Audit Skills

Repository skills live in `.agents/skills/<name>/SKILL.md` — they are not
auto-discovered, so read the skill file first, then follow its protocol.
`.agents/` is the single source of truth for agent tooling:

- `.agents/agents/<name>.md` — subagent definitions, one per audit skill.
  Each instructs the agent to read its SKILL.md and execute the protocol
  on the scopes given by the orchestrator.
- `.agents/workflows/<name>.md` — orchestrator prompts (`/<name>`),
  including `audit-all` for the full suite. Each loads the matching
  SKILL.md and passes the requested scopes.
- Tool-specific configuration directories are symlinks to `.agents/` —
  never duplicate content.

- `architecture-audit` — report-only structural review (layers, DI,
  contracts); never modifies code
- `bug-audit` — defects: crashes, races, leaks, error handling
- `logic-audit` — intent mismatches and end-to-end flow coherence
- `security-audit` — defensive vulnerability hunt
- `ux-audit` — GUI usability defects and minimal UX fixes
- `i18n-audit` — catalogs, `_()`/`ngettext()` coverage, placeholders,
  plurals (`make i18n`, `make i18n-status`)
- `performance-audit` — measure-first; low-risk fixes only
  (SQLite <100ms, startup <3s)
- `test-audit` — coverage >90%, test quality, taxonomy guard; adds
  tests, never weakens them
- `packaging-audit` — version/spec/debian/Makefile consistency;
  static checks only, no builds
- `theme-audit` — theme JSON schema vs `theme_registry`, palette
  wiring, theme leaks into `core/`

## Refactoring Rules

### Anti-Patterns to Avoid
- **No over-engineering**: Keep solutions simple and direct
- **No unnecessary fallbacks**: Remove fallback logic when the primary path is stable
- **Legacy compatibility**: Only maintain if users explicitly depend on it
- **Dead code removal**: When improving a function, delete duplicates and dead code
- **Single responsibility**: If a class/function does too many things, split it
- **No premature optimization**: Optimize only when metrics prove it's needed
- **YAGNI**: Don't add functionality for hypothetical future needs

## Pre-Commit Checklist
- [ ] Code formatted (Black)
- [ ] 0 mypy errors (strict options)
- [ ] Tests passing (pytest)
- [ ] Coverage >= 90%
- [ ] Documentation updated
- [ ] No hardcoded secrets or credentials
