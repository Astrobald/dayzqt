# DayZQt CLI

DayZQt ships a command-line interface that drives the same business services
as the Qt GUI, without any GUI toolkit. It is the fallback frontend when Qt
is not installed (`dayzqt --frontend cli`).

## Running

```bash
python main_cli.py <command> [args]
# or, once installed:
dayzqt --frontend cli <command> [args]
# or the dedicated CLI entry point:
dayzqt-cli <command> [args]
```

Global flags (`--json`, `-v/--verbose`, `--version`) must be placed **before**
the subcommand. Short aliases are also accepted for the main commands:
`s`→servers, `m`→mods, `l`→launch, `c`→config, `f`→favorites, `ca`→cache,
`sv`→services, `st`→steam, `d`→doctor.

```bash
dayzqt --frontend cli --json servers list --limit 5   # correct
dayzqt --frontend cli servers list --json             # wrong: unrecognized
```

## Output conventions

- Lists print an aligned table; single objects print JSON.
- `--json` switches table output to machine-readable JSON arrays/objects —
  handy for `jq` or scripts.
- Errors go to **stderr**; results go to **stdout**.
- Exit code is `0` on success, `1` on failure (server not found, Steam not
  running, failed mod operation, absent config key, etc.).

## Servers

```bash
# First page of servers (default limit: 50)
# The "id" column is the key used by `servers info` and `launch`;
# ip:port works for `launch` and `servers info` too.
dayzqt servers list

# More results, fresh data (bypass cache), filtered
dayzqt servers list --limit 200 --refresh \
    --filter map=Chernarus --filter min_players=10

# Shortcut filters (repeatable --filter still works, explicit wins)
dayzqt servers list --map Chernarus --country DE --min-players 10 \
    --search " militia " --favorites-only

# Sort, pick columns, paginate
# Table defaults to rank,name,address,players (players shown as cur/max);
# json/csv default to all columns. `address` is derived as ip:port.
dayzqt servers list --sort-by players --sort-order desc \
    --sort-by name --columns rank,name,address,players --page 2

# Machine-readable output: table | json | csv
dayzqt servers list --format json --output servers.json
dayzqt servers list --format csv --no-header   # no pagination/column header

# Aggregated statistics over the current server list
dayzqt servers stats

# Full details for one server as JSON
dayzqt servers info "server-id-or-key-or-ip:port"

# Live A2S query against a server address
dayzqt servers a2s 1.2.3.4 2302

# Launch the game on a server (same as `dayzqt launch`);
# a plain number is the rank in the default `servers list` view
# (not a filtered/sorted custom listing)
dayzqt servers connect "server-id-or-ip:port"
dayzqt servers connect 25
```

`--filter` accepts `KEY=VALUE` pairs (repeatable). Values are coerced
automatically: `10` → int, `true` → bool, everything else stays a string.

Filter keys: `map`, `search_text`, `country`, `server_type`, `perspective`,
`min_players`, `max_players`, `mod_filter`, `is_modded`, `favorites_only`,
`hide_modded`.

Sorting: `--sort-by` is repeatable (`name`, `ip`, `port`, `players`,
`maxPlayers`, `id`); `--sort-order` is matched **by position** to
`--sort-by` (`asc`/`desc`, default `desc` for every key without an
explicit order). Missing values always sort last.
Contradictory flags are rejected: `--modded` + `--vanilla`,
`--online-only` + `--empty`.

Pagination info (`Page X of Y — N of M servers`) goes to stdout in table
mode, or to **stderr** for machine-readable output (`--json`,
`--format json|csv`, `--output`) so stdout/the file stays parseable.

## Favorites

```bash
dayzqt favorites list
dayzqt favorites add 1.2.3.4 2302 --name "My favorite server"
dayzqt favorites remove <server-id>
```

## Mods

```bash
# Installed mods: "id<TAB>name"
dayzqt mods list

# Details for one mod (JSON)
dayzqt mods info 1564026768

# Subscribe / unsubscribe on the Steam Workshop
dayzqt mods subscribe 1564026768   # live progress bar per mod
dayzqt mods unsubscribe 1564026768 2116157322

# Update all required mods, remove unused ones, inspect dependencies
dayzqt mods update
dayzqt mods clean
dayzqt mods deps 1564026768
```

## Steam

```bash
# Is the Steam client running? (exit 1 when stopped)
dayzqt steam status

# Verify DayZ ownership for a Steam ID (defaults to the configured one)
dayzqt steam verify-ownership 76561198000000000

# Read or write the game's Steam launch options
dayzqt steam launch-options get
dayzqt steam launch-options set "-nosplash -world=dayz.chernarusplus"
```

## Launch

```bash
# Launch the game on a server (by id, ip:port or rank in the default
# `servers list` view)
dayzqt launch "server-id-or-key"
dayzqt launch 1.2.3.4:2302 --force-mod-validation
dayzqt launch 25   # the server ranked #25 in the default `servers list` view

# `connect` is an alias for `launch`
dayzqt connect 1.2.3.4:2302

# Add the server to favorites without being prompted
dayzqt launch 1.2.3.4:2302 --add-favorite
dayzqt launch 1.2.3.4:2302 --yes

# `-y` is a short alias for `--yes`
dayzqt connect 1.2.3.4:2302 -y
```

On an interactive terminal, `launch` asks whether to add the server to
favorites before starting (skipped if already a favorite; never blocks
non-interactive use). Missing or outdated mods are downloaded automatically
before the game starts.

Progress is printed as `[42%] message` lines; the exit code reflects whether
the launch succeeded.

## Config

Preferences are stored as `UPPER_CASE` keys.

```bash
dayzqt config list                      # all preferences (JSON)
dayzqt config list --format lines       # KEY=value, one per line
dayzqt config list --format table       # aligned columns, values truncated
dayzqt config list --filter steam       # keys starting with "steam"
dayzqt config list --user-only          # only keys differing from defaults
# In table/lines formats, keys differing from the defaults are marked with "*"
dayzqt config get SERVER_PAGE_SIZE      # one value (exit 1 when unset)
dayzqt config set SERVER_PAGE_SIZE 100  # auto-typed: stored as int 100
dayzqt config set UI_OPTION_NOSPLASH true --type bool
dayzqt config set GAME_PATH "/games/dayz" --type str
dayzqt config unset OLD_KEY             # remove a preference
```

`config set` coerces values automatically (`auto`): JSON literals become
typed values, anything else stays a string. Use `--type` to force
`str|int|float|bool|json`. Setting an unknown key prints a warning on
stderr but still saves it.

Dialogs offering a "Don't ask again" checkbox persist their opt-out as a
regular preference (e.g. `UI_PROMPT_ADD_FAVORITE`,
`UI_SHOW_CANCEL_AFTER_DOWNLOAD_DIALOG`). To make them appear again, run
`dayzqt config unset <KEY>` or remove the key from `config.json`.

## Cache

```bash
# Clear timestamp caches and invalidate mod caches
dayzqt cache clear

# Invalidate only specific cache domains (repeatable)
dayzqt cache clear --domain mods --domain mod_cache
```

## Doctor

```bash
# Environment diagnostic: Steam, DayZ install, API key, caches (table)
dayzqt doctor

# Machine-readable report
dayzqt doctor --format json
```

Each check prints a status symbol (`ok` / `error` / `skipped`) and a
message. Checks that cannot run (e.g. DayZ path unknown) are marked as
skipped rather than failed. The exit code is `1` when at least one
non-skipped check reports an error, `0` otherwise — usable as a health
gate in scripts.

## Services

```bash
# List every service registered in the application context
dayzqt services

# Only services already instantiated
dayzqt services --initialized
```

## Shell completion

Generate and activate completion for your shell:

```bash
# Bash
eval "$(dayzqt-cli completion bash)"   # add to ~/.bashrc

# Zsh
eval "$(dayzqt-cli completion zsh)"    # add to ~/.zshrc

# Fish
dayzqt-cli completion fish | source    # add to ~/.config/fish/config.fish
```

Once activated, press <TAB> to complete subcommands (`servers`, `mods`,
`launch`, `config`, `favorites`, `steam`, `cache`, `services`, `doctor`,
`completion`) and their options (`--limit`, `--format`, `--filter`,
`--add-favorite`, etc.). Completion is static: it suggests commands and
flags, not dynamic values (server ids, mod ids, config keys).
Works for both `dayzqt` and `dayzqt-cli`.

## Signals

Pressing Ctrl-C during a command interrupts it cleanly: network clients are
closed, the async runtime is stopped, and the process exits with code `130`.

## Typical workflows

Find a Chernarus server with at least 20 players and launch on it:

```bash
dayzqt --json servers list --filter map=Chernarus --filter min_players=20
# pick an "id" from the JSON output, then:
dayzqt launch <id>
```

Install a mod and check its dependencies before subscribing:

```bash
dayzqt mods deps 1564026768
dayzqt mods subscribe 1564026768
dayzqt mods update
```
