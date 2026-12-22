"""``completion`` command: generate shell completion scripts."""

from __future__ import annotations

import argparse
import sys
from typing import Any

from core.i18n import _


def _bash_script() -> str:
    return """# DayZQt CLI shell completion (bash)
# Source this file in your .bashrc or run:
#   eval "$(dayzqt-cli completion bash)"

_dayzqt_cli_complete() {
    local cur prev words cword
    _init_completion || return

    local commands="cache completion config doctor favorites launch mods servers services steam"
    local global_flags="--json --verbose --version --help"

    if [ "$cword" -eq 1 ]; then
        COMPREPLY=( $(compgen -W "${commands}" -- "${cur}") )
        return 0
    fi

    local prev="${words[cword-1]}"
    local prevprev="${words[cword-2]:-}"

    case "${prev}" in
        dayzqt-cli|dayzqt)
            COMPREPLY=( $(compgen -W "${commands} ${global_flags}" -- "${cur}") )
            ;;
        servers)
            local subcmds="list info a2s stats connect"
            COMPREPLY=( $(compgen -W "${subcmds}" -- "${cur}") )
            ;;
        list)
            if [ "${prevprev}" = "servers" ]; then
                local opts="--limit --page --refresh --filter --sort-by --sort-order --columns --map --country --min-players --max-players --search --favorites-only --modded --vanilla --online-only --empty --format --output --no-header"
                COMPREPLY=( $(compgen -W "${opts}" -- "${cur}") )
            elif [ "${prevprev}" = "config" ]; then
                COMPREPLY=( $(compgen -W "--filter --user-only --format" -- "${cur}") )
            else
                COMPREPLY=()
            fi
            ;;
        connect)
            COMPREPLY=( $(compgen -W "--force-mod-validation --add-favorite -y --yes" -- "${cur}") )
            ;;
        launch)
            COMPREPLY=( $(compgen -W "--force-mod-validation --add-favorite -y --yes" -- "${cur}") )
            ;;
        doctor)
            COMPREPLY=( $(compgen -W "--format" -- "${cur}") )
            ;;
        mods)
            local subcmds="list info subscribe unsubscribe update clean deps"
            COMPREPLY=( $(compgen -W "${subcmds}" -- "${cur}") )
            ;;
        subscribe|unsubscribe|deps|info)
            COMPREPLY=()
            ;;
        update|clean)
            COMPREPLY=()
            ;;
        config)
            local subcmds="list get set unset"
            COMPREPLY=( $(compgen -W "${subcmds}" -- "${cur}") )
            ;;
        set)
            if [ "${prevprev}" = "config" ]; then
                COMPREPLY=( $(compgen -W "--type" -- "${cur}") )
            else
                COMPREPLY=()
            fi
            ;;
        favorites)
            local subcmds="list add remove"
            COMPREPLY=( $(compgen -W "${subcmds}" -- "${cur}") )
            ;;
        add)
            COMPREPLY=( $(compgen -W "--name" -- "${cur}") )
            ;;
        steam)
            local subcmds="status verify-ownership launch-options"
            COMPREPLY=( $(compgen -W "${subcmds}" -- "${cur}") )
            ;;
        launch-options)
            local subcmds="get set"
            COMPREPLY=( $(compgen -W "${subcmds}" -- "${cur}") )
            ;;
        services)
            COMPREPLY=( $(compgen -W "--initialized" -- "${cur}") )
            ;;
        cache)
            local subcmds="clear"
            COMPREPLY=( $(compgen -W "${subcmds}" -- "${cur}") )
            ;;
        clear)
            COMPREPLY=( $(compgen -W "--domain" -- "${cur}") )
            ;;
        *)
            COMPREPLY=()
            ;;
    esac
}

complete -o default -F _dayzqt_cli_complete dayzqt-cli
complete -o default -F _dayzqt_cli_complete dayzqt
"""


def _zsh_script() -> str:
    return """# DayZQt CLI shell completion (zsh)
# Source this file in your .zshrc or run:
#   eval "$(dayzqt-cli completion zsh)"

#compdef dayzqt-cli dayzqt

_dayzqt_cli_complete() {
    local -a commands global_flags
    commands=(cache completion config doctor favorites launch mods servers services steam)
    global_flags=(--json --verbose --version --help)

    if (( CURRENT == 2 )); then
        _describe 'command' commands
        return
    fi

    local prev="${words[CURRENT-1]}"
    local prevprev="${words[CURRENT-2]:-}"

    case "${prev}" in
        servers)
            _describe 'subcommand' '(list info a2s stats connect)'
            ;;
        list)
            if [[ "${prevprev}" == "servers" ]]; then
                _describe 'option' '(--limit --page --refresh --filter --sort-by --sort-order --columns --map --country --min-players --max-players --search --favorites-only --modded --vanilla --online-only --empty --format --output --no-header)'
            elif [[ "${prevprev}" == "config" ]]; then
                _describe 'option' '(--filter --user-only --format)'
            fi
            ;;
        connect|launch)
            _describe 'option' '(--add-favorite --force-mod-validation -y --yes)'
            ;;
        doctor)
            _describe 'option' '(--format)'
            ;;
        mods)
            _describe 'subcommand' '(list info subscribe unsubscribe update clean deps)'
            ;;
        subscribe|unsubscribe|deps|info)
            ;;
        config)
            _describe 'subcommand' '(list get set unset)'
            ;;
        set)
            if [[ "${prevprev}" == "config" ]]; then
                _describe 'option' '(--type)'
            fi
            ;;
        favorites)
            _describe 'subcommand' '(list add remove)'
            ;;
        add)
            _describe 'option' '(--name)'
            ;;
        steam)
            _describe 'subcommand' '(status verify-ownership launch-options)'
            ;;
        launch-options)
            _describe 'subcommand' '(get set)'
            ;;
        services)
            _describe 'option' '(--initialized)'
            ;;
        cache)
            _describe 'subcommand' '(clear)'
            ;;
        clear)
            _describe 'option' '(--domain)'
            ;;
        *)
            ;;
    esac
}

_dayzqt_cli_complete "$@"
"""


def _fish_script() -> str:
    return """# DayZQt CLI shell completion (fish)
# Source this file in your config.fish or run:
#   dayzqt-cli completion fish | source

function __dayzqt_cli_complete_commands
    echo cache completion config doctor favorites launch mods servers services steam
end

function __dayzqt_cli_complete_global_flags
    echo --json --verbose --version --help
end

function _dayzqt_cli_complete
    set -l prev (commandline -opc)[count - 1]
    set -l prevprev (commandline -opc)[count - 2]
    set -l cur (commandline -cp)

    if test (count (commandline -opc)) -eq 1
        __dayzqt_cli_complete_commands | string match -r "$cur*"
        return
    end

    switch $prev
        case dayzqt-cli dayzqt
            (__dayzqt_cli_complete_commands; __dayzqt_cli_complete_global_flags) | string match -r "$cur*"
        case servers
            echo list info a2s stats connect | string match -r "$cur*"
        case list
            if test "$prevprev" = servers
                echo --limit --page --refresh --filter --sort-by --sort-order --columns --map --country --min-players --max-players --search --favorites-only --modded --vanilla --online-only --empty --format --output --no-header | string match -r "$cur*"
            else if test "$prevprev" = config
                echo --filter --user-only --format | string match -r "$cur*"
            end
        case connect launch
            echo --add-favorite --force-mod-validation -y --yes | string match -r "$cur*"
        case doctor
            echo --format | string match -r "$cur*"
        case mods
            echo list info subscribe unsubscribe update clean deps | string match -r "$cur*"
        case subscribe unsubscribe deps info
            true
        case config
            echo list get set unset | string match -r "$cur*"
        case set
            if test "$prevprev" = config
                echo --type | string match -r "$cur*"
            end
        case favorites
            echo list add remove | string match -r "$cur*"
        case add
            echo --name | string match -r "$cur*"
        case steam
            echo status verify-ownership launch-options | string match -r "$cur*"
        case launch-options
            echo get set | string match -r "$cur*"
        case services
            echo --initialized | string match -r "$cur*"
        case cache
            echo clear | string match -r "$cur*"
        case clear
            echo --domain | string match -r "$cur*"
        case '*'
            true
    end
end

complete -c dayzqt-cli -f -a '(_dayzqt_cli_complete)'
complete -c dayzqt -f -a '(_dayzqt_cli_complete)'
"""


_SCRIPTS = {
    "bash": _bash_script,
    "zsh": _zsh_script,
    "fish": _fish_script,
}


def register(subparsers: Any) -> None:
    """Register the ``completion`` subcommand."""
    parser = subparsers.add_parser(
        "completion", help=_("Generate shell completion script")
    )
    parser.add_argument(
        "shell",
        choices=sorted(_SCRIPTS),
        help=_("Shell type: bash, zsh or fish"),
    )


def run(ctx: Any, args: argparse.Namespace) -> int:
    """Generate and print the shell completion script."""
    script = _SCRIPTS[args.shell]()
    sys.stdout.write(script)
    sys.stdout.flush()
    return 0
