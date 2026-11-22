---
name: security-audit
description: Defensive security review of a single file or directory. Hunts for exploitable vulnerabilities (injection, path traversal, unsafe deserialization, secret leakage, SSRF, weak crypto, insecure file handling), analyzes impact before changing anything, and keeps the test suite green after every modification. Use for periodic or on-demand security audits.
---

# Security Audit Protocol

Audit the scopes given in the user's prompt, **in order**. Each scope is
either a single file or a single directory (non-recursive into other
top-level areas). This is a **defensive** audit: find and fix
vulnerabilities in DayZQt itself. Do not write exploit code; describe
attack scenarios only to justify fixes.

## Continuous execution

Work autonomously through the whole list — do NOT stop after a fix or ask
for confirmation between files:

- After each fix is verified by tests, immediately continue to the next
  file in the current scope, then to the next scope.
- Only pause for the user when: a fix requires an architectural decision,
  a finding needs credentials/environment you don't have, or the
  requirement is ambiguous.
- Track progress in `logs/security_audit_progress.md` (append one line per
  completed scope: date, scope, findings/fixes). Read it at the start and
  resume after the last completed scope if the list was interrupted.
- Context is finite: if you sense the session approaching its limit,
  finish the current file cleanly (tests green), update the progress file,
  and report — the next run resumes from there.

## Phase 1 — Reconnaissance (no changes)

For each file in scope:

1. Read the file completely.
2. Map its public surface and callers (`grep`/`rg` across `core/`, `gui/`,
   `main.py`, `tests/`).
3. Identify all trust boundaries: user input (UI fields, config files,
   CLI args), network data (Steam API, BattleMetrics, A2S, workshop,
   mod downloads), filesystem paths, deserialized data, subprocess calls.

## Phase 2 — Analysis

Look for **confirmed** vulnerabilities only:

- **Injection**: `shell=True`, string-built commands, SQL/Qt template
  injection, unsafe `eval`/`exec`
- **Path traversal**: user-influenced paths without validation,
  `..` segments, symlink following (`core/config`, file managers,
  mod download/install paths)
- **Unsafe deserialization**: `pickle.loads` on untrusted data,
  `yaml.load` without SafeLoader, `marshal`, `eval` on remote content
- **Secrets**: hardcoded credentials/keys, secrets in logs
  (`core/services/infra/secure_config_storage.py`, `safe_logging`),
  tokens in URLs/query strings that get logged
- **SSRF / network**: unvalidated URLs fetched server-side, missing
  timeouts, missing TLS verification (`verify=False`), cleartext
  sensitive traffic
- **Crypto**: weak algorithms, `random` for security purposes, missing
  auth on local IPC/sockets
- **File permissions**: world-readable/writable sensitive files,
  temp files with predictable names (`tempfile` usage)
- **Subprocess**: argument injection via untrusted values, missing
  timeouts on external commands
- **Qt/web**: HTML injection into `setHtml`/rich text, unsafe
  `QDesktopServices`/URL opening, clipboard leaks
- **DoS**: unbounded decompression, unbounded recursion on remote data,
  zip-slip in archive extraction (mod packs)

A finding must describe a concrete attack or failure scenario with the
attacker-controlled input. Style and hardening suggestions go to the
Suggestions section, not here.

## Phase 3 — Fix (minimal diffs)

For each confirmed vulnerability:

1. State the attack scenario and the fix in one or two lines.
2. Apply the smallest correct change. Follow AGENTS.md conventions
   (type hints, Black formatting, English identifiers, ASCII-only
   sources). Prefer existing project utilities (e.g. path validation,
   `secure_config_storage`, sanitizing log filters) over new code.
3. Immediately after EACH modification, run the focused tests covering
   the changed code, e.g.:
   `.venv/bin/python -m pytest tests/<area> -x -q`
   Fix regressions before moving on.
4. Add or update a regression test when the vulnerability had no
   coverage — a test that would have caught it.

## Phase 4 — Verification

Before finishing:

1. Run the full suite: `make test` — it must be green.
2. Run `make quality` if the changes touched type annotations or imports.
3. Re-check that no unrelated code was modified and that no secret or
   sensitive value is now logged.

## Display style

Show your work to the user in a GitHub-commit-like style:

- One progress line per completed scope, formatted as a conventional
  commit subject: `audit(<scope>): <n> finding(s), <m> fixed`
  e.g. `audit(core/services): 2 findings, 1 fixed`
- Findings inside the report use the same convention:
  `fix(<scope>): <short description of the vulnerability>` followed by an
  indented body (file:line, attack scenario, severity, fix applied).
- Hardening suggestions use `harden(<scope>): <idea>`.
- Keep it ASCII, monospace-friendly, no emojis.

## Report

Write the report in French, as a benevolent teacher addressing the user:
explain each vulnerability clearly (attack scenario → fix), and flag
security-positive patterns worth keeping. Report at the end of the
session (or when stopping early), in this shape:

```
audit(<run>): <scopes completed> / <scopes remaining>
──────────────────────────────────────────────
fix(<scope>): <vulnerability summary>  [severity: low|medium|high]
  <file:line> — <attack scenario>
  fix: <what was changed>
  regression test: <test added/updated>

harden(<scope>): <hardening proposal>
  <why it improves security>

notes: <suspicious but unconfirmed, tests result>
```

- Scopes completed and scopes remaining
- Vulnerabilities found: for each — file:line, attack scenario, severity
  estimate (low/medium/high), fix applied, regression test added
- Hardening suggestions: improvements NOT applied (e.g. adding auth,
  stricter validation) for the user to decide
- Tests run and their result
- Anything suspicious observed but NOT confirmed (with reason)
