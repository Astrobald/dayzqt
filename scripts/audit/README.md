# Usage Guide — `cli_audit.sh` (CLI Agent)

A single script replaces all skill-specific audit wrappers. Select the audit
skill with the `CLI_SKILL` environment variable. Supported CLIs: `kilo`,
`cline`, `devin` (auto-detected in that order, or forced via `CLI_TOOL`).

---

## Quick Usage

```bash
# Default skill (bug-audit), auto-detected CLI
./scripts/audit/cli_audit.sh

# Pick a skill
CLI_SKILL=security-audit ./scripts/audit/cli_audit.sh

# Skill with explicit scopes (no rotation state)
CLI_SKILL=ux-audit ./scripts/audit/cli_audit.sh gui/theme core/controllers

# Auto-discovered scopes (architecture / logic style)
CLI_SKILL=architecture-audit ./scripts/audit/cli_audit.sh --auto-scopes
```

---

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `CLI_TOOL` | auto-detect (`kilo` → `cline` → `devin`) | CLI to use, or a full executable path. |
| `CLI_AGENT` | `bug-audit` | **Kilo only.** Custom agent (`bug-audit`, `debug`, `code`, `ask`, `plan`). |
| `CLI_MODEL` | CLI default | Force a specific LLM (e.g. `anthropic/claude-sonnet-4`). |
| `CLI_REASONING` | none | Reasoning effort (`minimal`, `high`, `max`). Kilo: `--variant`, Cline: `--thinking`. |
| `CLI_AUTO` | `0` | Set to `1` to auto-approve actions. |
| `CLI_LOG` | `0`	| Kilo only. Set to `1` (defaults to `DEBUG`) or a log level (`DEBUG`, `INFO`, `WARN`, `ERROR`) to print logs to stdout. |
| `CLI_SKILL` | `bug-audit` | Audit skill name (also sets rotation state: `logs/.<skill>_state`). |
| `CLI_SCOPES` | none | Space-separated scope list (bypasses rotation). |
| `CLI_STATE` | `logs/.<skill>_state` | Rotation state file path. |
| `CLI_TERMINAL` | auto-detect | Terminal emulator (`gnome-terminal`, `konsole`, `kitty`, `alacritty`, `xfce4-terminal`, `xterm`, `tmux`). |

---

## Skills and Agents

**Available skills** (via `CLI_SKILL`):

| Skill | Description |
| :--- | :--- |
| `architecture-audit` | Architecture structural review (layers, DI, contracts, SOLID). |
| `bug-audit` | Systematic bug hunt over a single file or directory. |
| `i18n-audit` | Internationalization audit (catalogs, `_()`/`ngettext()` coverage). |
| `logic-audit` | Intent/logic audit (workflow coherence, end-to-end flows). |
| `packaging-audit` | Packaging/release consistency review (versions, specs, changelogs). |
| `performance-audit` | Performance review (SQLite, startup, blocking calls, memory). |
| `security-audit` | Defensive security review (injection, path traversal, secrets, etc.). |
| `test-audit` | Test suite audit (coverage, taxonomy, meaningful assertions). |
| `theme-audit` | Theme-system audit (JSON schema, palette, stylesheet generation). |
| `ux-audit` | UX/ergonomics review (usability defects, missing feedback). |

**Kilo agents** (via `CLI_AGENT`, Kilo only):

| Agent | Description |
| :--- | :--- |
| `architecture-audit` | Architecture structural review. |
| `bug-audit` | Systematic bug hunt (default, matches `CLI_SKILL`). |
| `i18n-audit` | Internationalization audit. |
| `logic-audit` | Intent/logic audit. |
| `packaging-audit` | Packaging/release consistency review. |
| `performance-audit` | Performance review. |
| `security-audit` | Defensive security review. |
| `test-audit` | Test suite audit. |
| `theme-audit` | Theme-system audit. |
| `ux-audit` | UX/ergonomics review. |
| `code` | Kilo built-in code agent. |
| `debug` | Kilo built-in fallback agent. |
| `plan` | Kilo built-in plan agent. |

Cline and Devin ignore `CLI_AGENT`; they use their own agents/modes.

---

## Flags

| Flag | Description |
| :--- | :--- |
| `--auto-scopes` | Auto-discover scopes via `find` instead of the default list / rotation. |
| `--state FILE` | Rotation state file (default: `logs/.<skill>_state`). |

---

## Complete Examples (All Variables)

```bash
# Auto-detected CLI, full autonomy
CLI_AUTO=1 CLI_MODEL="openrouter/openrouter/free" CLI_REASONING="high" \
  ./scripts/audit/cli_audit.sh core/async_runtime.py

# Kilo Code with specific model and verbose debug logs
CLI_TOOL=kilo CLI_AUTO=1 CLI_LOG=1 CLI_MODEL="openrouter/openrouter/free" \
  ./scripts/audit/cli_audit.sh core/async_runtime.py

# Kilo Code with specific model
CLI_TOOL=kilo CLI_AUTO=1 CLI_MODEL="openrouter/openrouter/free" \
  ./scripts/audit/cli_audit.sh core/async_runtime.py

# Cline with reasoning effort
CLI_TOOL=cline CLI_AUTO=1 CLI_MODEL="openrouter/openrouter/free" CLI_REASONING="high" \
  ./scripts/audit/cli_audit.sh core/async_runtime.py

# Devin with auto-approve
CLI_TOOL=devin CLI_AUTO=1 CLI_MODEL="openrouter/openrouter/free" \
  ./scripts/audit/cli_audit.sh core/async_runtime.py

# Specific skill, specific state file, tmux terminal
CLI_SKILL=security-audit CLI_STATE=logs/.sec_state CLI_TERMINAL=tmux \
  ./scripts/audit/cli_audit.sh --auto-scopes

# Explicit scopes with custom CLI and agent
CLI_TOOL=kilo CLI_AGENT=debug CLI_SCOPES="core/services gui/theme" \
  ./scripts/audit/cli_audit.sh
```

---

## Setup Notes

**Kilo (`CLI_TOOL=kilo`):** Create symlinks under `.kilo/` so custom agents and
workflows are discoverable:

```bash
mkdir -p .kilo
ln -s ../.agents/agents .kilo/agents
ln -s ../.agents/workflows .kilo/commands
```

**Cline / Devin (`CLI_TOOL=cline` or `devin`):** The script prints a hint if
project skills are missing. Link them manually once:

```bash
mkdir -p .cline/skills
ln -s ../.agents/skills/bug-audit .cline/skills/bug-audit
```

*(Replace `cline` with `devin` as needed.)*

> Tip: Add `.kilo/` and `.cline/` to `.gitignore` to avoid tracking
> local tool symlinks.

---

## Monitoring Subagents (Kilo Code)

When Kilo delegates work to subagents during an audit, their detailed tool calls run in child sessions. To inspect them in real time or after execution:

**1. Stream live logs in a second terminal (recommended):**

```bash
tail -f ~/.local/share/kilo/log/*.log
```
(Run `kilo debug paths` if your log directory differs.)

**2. Enable inline CLI logs via CLI_LOG:**

```bash
CLI_TOOL=kilo CLI_LOG=1 ./scripts/audit/cli_audit.sh
```
(Note: printing raw logs directly to stdout may overlap with the interactive TUI.)

**3. Inspect or export a completed subagent session:**

```bash
kilo session list --all
kilo export <sessionID> > logs/subagent_trace.json
```
