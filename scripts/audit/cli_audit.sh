#!/usr/bin/env bash
# cli_audit.sh — Launch a visible CLI agent audit session.
#
# Usage:
#   ./scripts/audit/cli_audit.sh                              # default skill: bug-audit
#   CLI_SKILL=security-audit ./scripts/audit/cli_audit.sh   # pick a skill
#   CLI_SKILL=ux-audit ./scripts/audit/cli_audit.sh gui/theme   # skill + scopes
#   CLI_SKILL=i18n-audit ./scripts/audit/cli_audit.sh   # via environment
#
# The session runs in a new terminal window so you can watch the agent work
# and approve its actions. Falls back to tmux, then to the current terminal.
#
# Flags:
#   --auto-scopes       Auto-discover scopes via find (architecture/logic style)
#   --state FILE        Rotation state file (default: logs/.<skill>_state)
#
# Env overrides:
#   CLI_SKILL     Skill to run (default: bug-audit)
#   CLI_STATE     Rotation state file (overridden by --state)
#   CLI_SCOPES    Space-separated scope list (no rotation)
#   CLI_TERMINAL  Force a terminal emulator
#   CLI_TOOL            CLI to use: kilo, cline, devin, or full path
#   CLI_AGENT           Kilo agent (default: skill name; fallback: debug)
#   CLI_MODEL           LLM override
#   CLI_REASONING       Reasoning effort (minimal, high, max)
#   CLI_AUTO            Set to 1 to auto-approve actions
#   CLI_LOG             Set to 1 (or DEBUG, INFO, WARN, ERROR) to print Kilo logs

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$PROJECT_ROOT"

# ---- Parse flags -----------------------------------------------------------
SKILL_NAME="${CLI_SKILL:-bug-audit}"
AUTO_SCOPES=0
STATE_FILE=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --auto-scopes)
            AUTO_SCOPES=1
            shift
            ;;
        --state)
            if [[ $# -lt 2 ]]; then
                echo "error: --state requires an argument" >&2
                exit 1
            fi
            STATE_FILE="$2"
            shift 2
            ;;
        --*)
            echo "error: unknown flag '$1'" >&2
            exit 1
            ;;
        *)
            break
            ;;
    esac
done

# Remaining arguments are explicit scopes.
EXPLICIT_SCOPES=("$@")

# ---- Resolve CLI -----------------------------------------------------------
resolve_cli_path() {
    local target="$1"

    # 1. Explicit path provided (e.g., /usr/local/bin/cline)
    if [[ "$target" == */* ]]; then
        [[ -x "$target" ]] && echo "$target" && return 0
        return 1
    fi

    # 2. Search in the current PATH
    if command -v "$target" >/dev/null 2>&1; then
        command -v "$target"
        return 0
    fi

    # 3. Search in standard Linux installation directories
    local search_dirs=(
        "$HOME/.kilo/bin"
        "$HOME/.cline/bin"
        "$HOME/.devin/bin"
        "$HOME/.local/bin"
        "$HOME/.npm-global/bin"
        "$HOME/.cargo/bin"
        "$HOME/.bun/bin"
        "$HOME/.local/share/pnpm"
        "/usr/local/bin"
        "/usr/bin"
        "/home/linuxbrew/.linuxbrew/bin"
    )

    for dir in "${search_dirs[@]}"; do
        if [[ -x "$dir/$target" ]]; then
            echo "$dir/$target"
            return 0
        fi
    done

    # 4. Check Node versions managed by NVM if installed
    if [[ -d "$HOME/.nvm/versions/node" ]]; then
        local nvm_bin
        nvm_bin=$(find "$HOME/.nvm/versions/node" -maxdepth 3 -path "*/bin/$target" -executable 2>/dev/null | sort -V | tail -n 1)
        if [[ -n "$nvm_bin" ]]; then
            echo "$nvm_bin"
            return 0
        fi
    fi

    return 1
}

CLI_PATH=""
CLI_TYPE=""

if [[ -n "${CLI_TOOL:-}" ]]; then
    if ! CLI_PATH="$(resolve_cli_path "$CLI_TOOL")"; then
        echo "error: requested CLI '$CLI_TOOL' not found on system." >&2
        exit 1
    fi
    CLI_TYPE="$(basename "$CLI_PATH")"
    case "$CLI_TYPE" in
        kilo|cline|devin) ;;
        *)
            echo "error: unsupported CLI '$CLI_TYPE' (expected kilo, cline, or devin)." >&2
            exit 1
            ;;
    esac
else
    for _candidate in kilo cline devin; do
        if CLI_PATH="$(resolve_cli_path "$_candidate")"; then
            CLI_TYPE="$_candidate"
            break
        fi
    done
fi

if [[ -z "$CLI_PATH" ]]; then
    echo "error: no supported CLI found (tried: kilo, cline, devin). Set CLI_TOOL." >&2
    exit 1
fi

if [[ "$CLI_TYPE" == "devin" && "${CLI_AUTO:-0}" == "1" ]]; then
    echo "warn: --permission-mode dangerous is active (CLI_AUTO=1 with devin)" >&2
fi

CLI_AGENT="${CLI_AGENT:-$SKILL_NAME}"
STATE_FILE="${STATE_FILE:-${CLI_STATE:-$PROJECT_ROOT/logs/.${SKILL_NAME}_state}}"
mkdir -p "$(dirname "$STATE_FILE")"

# ---- Verify CLI can discover the skill -------------------------------------
case "$CLI_TYPE" in
    kilo)
        if [[ "$CLI_AGENT" == "$SKILL_NAME" && ! -e "$PROJECT_ROOT/.kilo/agents/$CLI_AGENT.md" ]]; then
            echo "warn: .kilo/agents/$CLI_AGENT.md not found; falling back to 'debug' agent" >&2
            CLI_AGENT="debug"
        fi
        ;;
    cline|devin)
        skills_dir="$PROJECT_ROOT/.$CLI_TYPE/skills"
        if [[ ! -e "$skills_dir/$SKILL_NAME" && ! -f "$skills_dir/$SKILL_NAME.md" ]]; then
            echo "hint: link the project skills so $CLI_TYPE can discover '$SKILL_NAME':" >&2
            echo "  mkdir -p $PROJECT_ROOT/.$CLI_TYPE/skills" >&2
            echo "  ln -s ../.agents/skills/$SKILL_NAME $skills_dir/$SKILL_NAME" >&2
            echo "  (or add $PROJECT_ROOT/.agents/skills to your $CLI_TYPE skill path)" >&2
        fi
        ;;
esac

# ---- Scope selection -------------------------------------------------------
DEFAULT_SCOPES=(
    "main.py"
    "main_cli.py"
    "core/application_context.py"
    "core/async_runtime.py"
    "core/composition_root.py"
    "core/__init__.py"
    "core/cli"
    "core/config"
    "core/constants"
    "core/controllers"
    "core/data"
    "core/i18n"
    "core/interfaces"
    "core/services"
    "core/types"
    "core/utils"
    "gui/common"
    "gui/main"
    "gui/resources"
    "gui/server_browser"
    "gui/theme"
    "gui/vendor"
    "gui/composition_root.py"
    "gui/colored_logging.py"
    "gui/__init__.py"
    "packaging/appimage"
    "packaging/arch"
    "packaging/debian"
    "packaging/fedora"
    "scripts"
)

if [[ ${#EXPLICIT_SCOPES[@]} -gt 0 ]]; then
    if [[ "$AUTO_SCOPES" -eq 1 ]]; then
        echo "warn: explicit scopes override --auto-scopes" >&2
    fi
    SCOPES=("${EXPLICIT_SCOPES[@]}")
elif [[ -n "${CLI_SCOPES:-}" ]]; then
    if [[ "$AUTO_SCOPES" -eq 1 ]]; then
        echo "warn: explicit scopes override --auto-scopes" >&2
    fi
    read -ra SCOPES <<< "$CLI_SCOPES"
elif [[ "$AUTO_SCOPES" -eq 1 ]]; then
    mapfile -t SCOPES < <(
        {
            case "$SKILL_NAME" in
                architecture-audit)
                    printf '%s\n' \
                        architecture:layers \
                        architecture:entrypoints \
                        architecture:flows \
                        architecture:duplication \
                        architecture:dead-code
                    ;;
            esac
            find core gui -type f -name '*.py' -printf '%h\n'
            [[ "$SKILL_NAME" == "logic-audit" && -d gui/resources ]] && echo gui/resources
        } | awk '!seen[$0]++' | sort
    )
else
    # Rotation over the default scope list.
    count=${#DEFAULT_SCOPES[@]}
    idx=0
    [[ -f "$STATE_FILE" ]] && idx=$(cat "$STATE_FILE")
    idx=$((idx % count))
    SCOPES=()
    for ((i = 0; i < count; i++)); do
        SCOPES+=("${DEFAULT_SCOPES[(idx + i) % count]}")
    done
    echo $(( (idx + 1) % count )) > "$STATE_FILE"
fi

PROMPT="Use the $SKILL_NAME skill. Audit these scopes in order, continuing autonomously through the whole list: ${SCOPES[*]}."

# ---- Build CLI command -----------------------------------------------------
build_cmd() {
    local cmd=("$CLI_PATH")

    case "$CLI_TYPE" in
        kilo)
            cmd+=(run --interactive)
            [[ -n "${CLI_AGENT:-}" ]]     && cmd+=(--agent "$CLI_AGENT")
            [[ -n "${CLI_MODEL:-}" ]]     && cmd+=(-m "$CLI_MODEL")
            [[ -n "${CLI_REASONING:-}" ]] && cmd+=(--variant "$CLI_REASONING")
            [[ "${CLI_AUTO:-0}" == "1" ]]  && cmd+=(--auto)
            if [[ -n "${CLI_LOG:-}" && "${CLI_LOG}" != "0" ]]; then
                local log_lvl="DEBUG"
                [[ "$CLI_LOG" != "1" ]] && log_lvl="${CLI_LOG^^}"
                cmd+=(--print-logs --log-level "$log_lvl")
            fi
            cmd+=("$PROMPT")
            ;;

        cline)
            cmd+=(-i)
            [[ -n "${CLI_MODEL:-}" ]]     && cmd+=(-m "$CLI_MODEL")
            [[ -n "${CLI_REASONING:-}" ]] && cmd+=(--thinking "$CLI_REASONING")
            if [[ "${CLI_AUTO:-0}" == "1" ]]; then
                cmd+=(--auto-approve true)
            else
                cmd+=(--auto-approve false)
            fi
            cmd+=("$PROMPT")
            ;;

        devin)
            [[ -n "${CLI_MODEL:-}" ]] && cmd+=(--model "$CLI_MODEL")
            if [[ "${CLI_AUTO:-0}" == "1" ]]; then
                cmd+=(--permission-mode dangerous)
            fi
            cmd+=(-- "$PROMPT")
            ;;

        *)
            echo "error: unsupported CLI '$CLI_TYPE' (expected kilo, cline, or devin)" >&2
            exit 1
            ;;
    esac

    printf '%q ' "${cmd[@]}"
}

CMD="$(build_cmd)"

# ---- Runnable script -------------------------------------------------------
RUN_SCRIPT="$(mktemp /tmp/dayzqt-audit-XXXXXX.sh)"
printf '#!/usr/bin/env bash\nrm -f -- "$0"\ncd %q\nexec %s\n' "$PROJECT_ROOT" "$CMD" > "$RUN_SCRIPT"
chmod +x "$RUN_SCRIPT"

echo "CLI: $CLI_TYPE ($CLI_PATH) | Skill: $SKILL_NAME | Scopes (${#SCOPES[@]}): ${SCOPES[*]:0:3} … ${SCOPES[-1]}"
echo "Command: $CMD"

# ---- Terminal spawn --------------------------------------------------------
spawn_terminal() {
    local term="${CLI_TERMINAL:-}"
    if [[ -z "$term" ]]; then
        for t in gnome-terminal konsole kitty alacritty xfce4-terminal xterm tmux; do
            if command -v "$t" >/dev/null 2>&1; then
                term="$t"
                break
            fi
        done
    fi
    case "$term" in
        gnome-terminal) gnome-terminal -- bash "$RUN_SCRIPT" ;;
        konsole)        konsole -e bash "$RUN_SCRIPT" ;;
        kitty)          kitty bash "$RUN_SCRIPT" ;;
        alacritty)      alacritty -e bash "$RUN_SCRIPT" ;;
        xfce4-terminal) xfce4-terminal -e "bash $RUN_SCRIPT" ;;
        xterm)          xterm -e bash "$RUN_SCRIPT" ;;
        tmux)
            if tmux has-session -t dayzqt-audit 2>/dev/null; then
                rm -f -- "$RUN_SCRIPT"
                echo "tmux session 'dayzqt-audit' already exists." >&2
                echo "Attach with: tmux attach -t dayzqt-audit" >&2
            else
                tmux new-session -d -s "dayzqt-audit" -c "$PROJECT_ROOT" \
                    "bash $RUN_SCRIPT"
                echo "Detached tmux session started." >&2
                echo "Watch it with: tmux attach -t dayzqt-audit" >&2
            fi
            ;;
        "")
            echo "No terminal emulator found; running in current terminal." >&2
            bash "$RUN_SCRIPT"
            ;;
        *)
            rm -f -- "$RUN_SCRIPT"
            echo "error: unknown terminal '$term' (CLI_TERMINAL)" >&2
            exit 1
            ;;
    esac
}

spawn_terminal
