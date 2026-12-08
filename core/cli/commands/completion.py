"""``completion`` command: generate shell completion scripts."""

from __future__ import annotations

import argparse
import sys
from typing import Any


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

    case "${prev}" in
        dayzqt-cli|dayzqt)
            COMPREPLY=( $(compgen -W "${commands} ${global_flags}" -- "${cur}") )
            ;;
        servers)
            local subcmds="list info a2s stats connect"
            COMPREPLY=( $(compgen -W "${subcmds}" -- "${cur}") )
            ;;
        list)
            local opts="--limit --page --refresh --filter --sort-by --sort-order --columns --map --country --min-players --max-players --search --favorites-only --modded --vanilla --online-only --empty --format --output --no-header ${global_flags}"
            COMPREPLY=( $(compgen -W "${opts}" -- "${cur}") )
            ;;
        connect)
            COMPREPLY=( $(compgen -W "--add-favorite -y --yes ${global_flags}" -- "${cur}") )
            ;;
        launch)
            COMPREPLY=( $(compgen -W "--force-mod-validation --add-favorite -y --yes ${global_flags}" -- "${cur}") )
            ;;
        doctor)
            COMPREPLY=( $(compgen -W "--format ${global_flags}" -- "${cur}") )
            ;;
        mods)
            local subcmds="list info subscribe unsubscribe update clean deps"
            COMPREPLY=( $(compgen -W "${subcmds}" -- "${cur}") )
            ;;
        subscribe|unsubscribe|deps|info)
            COMPREPLY=( $(compgen -W "${global_flags}" -- "${cur}") )
            ;;
        update|clean)
            COMPREPLY=( $(compgen -W "${global_flags}" -- "${cur}") )
            ;;
        config)
            local subcmds="list get set unset"
            COMPREPLY=( $(compgen -W "${subcmds}" -- "${cur}") )
            ;;
        set)
            COMPREPLY=( $(compgen -W "--type ${global_flags}" -- "${cur}") )
            ;;
        favorites)
            local subcmds="list add remove"
            COMPREPLY=( $(compgen -W "${subcmds}" -- "${cur}") )
            ;;
        add)
            COMPREPLY=( $(compgen -W "--name ${global_flags}" -- "${cur}") )
            ;;
        steam)
            local subcmds="status verify-ownership launch-options"
            COMPREPLY=( $(compgen -W "${subcmds}" -- "${cur}") )
            ;;
        launch-options)
            local subcmds="get set"
            COMPREPLY=( $(compgen -W "${subcmds}" -- "${cur}") )
            ;;
        set)
            COMPREPLY=( $(compgen -W "${global_flags}" -- "${cur}") )
            ;;
        services)
            COMPREPLY=( $(compgen -W "--initialized ${global_flags}" -- "${cur}") )
            ;;
        cache)
            local subcmds="clear"
            COMPREPLY=( $(compgen -W "${subcmds}" -- "${cur}") )
            ;;
        clear)
            COMPREPLY=( $(compgen -W "--domain ${global_flags}" -- "${cur}") )
            ;;
        *)
            COMPREPLY=( $(compgen -W "${global_flags}" -- "${cur}") )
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

    case "${prev}" in
        servers)
            _describe 'subcommand' '(list info a2s stats connect)'
            ;;
        list)
            _describe 'option' '(--limit --page --refresh --filter --sort-by --sort-order --columns --map --country --min-players --max-players --search --favorites-only --modded --vanilla --online-only --empty --format --output --no-header --json --verbose --version --help)'
            ;;
        connect|launch)
            _describe 'option' '(--add-favorite --force-mod-validation -y --yes --json --verbose --version --help)'
            ;;
        doctor)
            _describe 'option' '(--format --json --verbose --version --help)'
            ;;
        mods)
            _describe 'subcommand' '(list info subscribe unsubscribe update clean deps)'
            ;;
        subscribe|unsubscribe|deps|info)
            _describe 'option' '(--json --verbose --version --help)'
            ;;
        config)
            _describe 'subcommand' '(list get set unset)'
            ;;
        set)
            _describe 'option' '(--type --json --verbose --version --help)'
            ;;
        favorites)
            _describe 'subcommand' '(list add remove)'
            ;;
        add)
            _describe 'option' '(--name --json --verbose --version --help)'
            ;;
        steam)
            _describe 'subcommand' '(status verify-ownership launch-options)'
            ;;
        launch-options)
            _describe 'subcommand' '(get set)'
            ;;
        services)
            _describe 'option' '(--initialized --json --verbose --version --help)'
            ;;
        cache)
            _describe 'subcommand' '(clear)'
            ;;
        clear)
            _describe 'option' '(--domain --json --verbose --version --help)'
            ;;
        *)
            _describe 'option' '(--json --verbose --version --help)'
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
            echo --limit --page --refresh --filter --sort-by --sort-order --columns --map --country --min-players --max-players --search --favorites-only --modded --vanilla --online-only --empty --format --output --no-header --json --verbose --version --help | string match -r "$cur*"
        case connect launch
            echo --add-favorite --force-mod-validation -y --yes --json --verbose --version --help | string match -r "$cur*"
        case doctor
            echo --format --json --verbose --version --help | string match -r "$cur*"
        case mods
            echo list info subscribe unsubscribe update clean deps | string match -r "$cur*"
        case subscribe unsubscribe deps info
            echo --json --verbose --version --help | string match -r "$cur*"
        case config
            echo list get set unset | string match -r "$cur*"
        case set
            echo --type --json --verbose --version --help | string match -r "$cur*"
        case favorites
            echo list add remove | string match -r "$cur*"
        case add
            echo --name --json --verbose --version --help | string match -r "$cur*"
        case steam
            echo status verify-ownership launch-options | string match -r "$cur*"
        case launch-options
            echo get set | string match -r "$cur*"
        case services
            echo --initialized --json --verbose --version --help | string match -r "$cur*"
        case cache
            echo clear | string match -r "$cur*"
        case clear
            echo --domain --json --verbose --version --help | string match -r "$cur*"
        case '*'
            __dayzqt_cli_complete_global_flags | string match -r "$cur*"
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
        "completion", help="Generate shell completion script"
    )
    parser.add_argument(
        "shell",
        choices=sorted(_SCRIPTS),
        help="Shell type: bash, zsh or fish",
    )


def run(ctx: Any, args: argparse.Namespace) -> int:
    """Generate and print the shell completion script."""
    script = _SCRIPTS[args.shell]()
    sys.stdout.write(script)
    sys.stdout.flush()
    return 0
