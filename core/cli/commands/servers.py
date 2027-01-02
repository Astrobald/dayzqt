"""``servers`` commands: browse servers."""

from __future__ import annotations

import argparse
import math
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, is_dataclass
from typing import Any, cast

from core.application_context import ApplicationContext
from core.cli.async_util import run as run_async
from core.cli.coerce import coerce_value
from core.cli.favorite_prompt import maybe_prompt_add_favorite
from core.cli.render import json_enabled, print_csv, print_json, print_table
from core.i18n import _
from core.interfaces.server_interfaces import IServerSource

_FILTER_KEYS = (
    "map, search_text, country, server_type, perspective, "
    "min_players, max_players, mod_filter, is_modded, favorites_only, "
    "hide_modded"
)

# Colonnes affichables pour ``servers list``. ``rank`` est ajouté dynamiquement
# après le tri global ; ``address`` est dérivé (``ip:port``).
LIST_COLUMNS: tuple[str, ...] = (
    "rank",
    "name",
    "address",
    "ip",
    "port",
    "players",
    "maxPlayers",
    "id",
)

# Colonnes affichées par défaut : volontairement réduites pour rester lisibles.
DEFAULT_COLUMNS: tuple[str, ...] = ("rank", "name", "address", "players")

# Colonnes utilisables comme clé de tri (``rank`` exclu : c'est une position,
# pas une donnée brute du serveur).
SORT_COLUMNS: tuple[str, ...] = (
    "name",
    "ip",
    "port",
    "players",
    "maxPlayers",
    "id",
)

# Colonnes dont la valeur est numériquement triable (entier).
_NUMERIC_COLUMNS: frozenset[str] = frozenset({"port", "players", "maxPlayers"})

# ``--filter KEY=VALUE`` keys grouped by the type the filter services
# expect. String keys must stay strings (a numeric-looking map or mod id
# is still a string); only the numeric/boolean keys are coerced.
_STRING_FILTER_KEYS: frozenset[str] = frozenset(
    {"map", "search_text", "country", "server_type", "perspective", "mod_filter"}
)
_INT_FILTER_KEYS: frozenset[str] = frozenset({"min_players", "max_players"})
_BOOL_FILTER_KEYS: frozenset[str] = frozenset(
    {"is_modded", "favorites_only", "hide_modded"}
)
_FILTER_KEY_SET: frozenset[str] = (
    _STRING_FILTER_KEYS | _INT_FILTER_KEYS | _BOOL_FILTER_KEYS
)


def _positive_int(value: str) -> int:
    """Argparse type for ``--limit``: reject zero and negative values."""
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError(f"limit must be >= 1, got {parsed}")
    return parsed


def _port(value: str) -> int:
    """Argparse type for ``servers a2s`` port: valid UDP port range only."""
    parsed = int(value)
    if not 1 <= parsed <= 65535:
        raise argparse.ArgumentTypeError(f"port must be in 1..65535, got {parsed}")
    return parsed


def is_rank_ref(ref: str) -> bool:
    """Return True when ``ref`` can be parsed as a list rank.

    ``str.isdigit()`` alone accepts non-ASCII digits that ``int()``
    rejects with ``ValueError`` and unbounded digit counts that hit
    ``int``'s conversion limit, so both must be excluded.
    """
    return ref.isascii() and ref.isdigit() and len(ref) <= 18


def register(subparsers: Any) -> None:
    """Register the ``servers`` subcommands."""
    parser = subparsers.add_parser("servers", help=_("Browse servers"))
    servers_sub = parser.add_subparsers(dest="servers_action", required=True)

    list_parser = servers_sub.add_parser(
        "list",
        help=_("List servers (first page)"),
        epilog=f"Filter keys: {_FILTER_KEYS}",
    )
    list_parser.add_argument("--limit", type=_positive_int, default=50)
    list_parser.add_argument(
        "--page",
        type=int,
        default=1,
        help=_("Page number (1-based, default: 1)"),
    )
    list_parser.add_argument(
        "--refresh",
        action="store_true",
        help=_("Bypass the cache and fetch fresh data"),
    )
    list_parser.add_argument(
        "--filter",
        action="append",
        default=None,
        metavar="KEY=VALUE",
        help=_("Server filter (repeatable)"),
    )
    list_parser.add_argument(
        "--sort-by",
        action="append",
        choices=SORT_COLUMNS,
        default=None,
        metavar="COLUMN",
        help=(
            "Sort column (repeatable for multi-criteria sort). "
            f"Choices: {', '.join(SORT_COLUMNS)}. Default: players"
        ),
    )
    list_parser.add_argument(
        "--sort-order",
        action="append",
        choices=("asc", "desc"),
        default=None,
        metavar="ORDER",
        help=(
            _(
                "Sort order matched by position to --sort-by (repeatable). "
                "Choices: asc, desc. Default: desc for every key"
            )
        ),
    )
    list_parser.add_argument(
        "--columns",
        default=None,
        metavar="COLUMNS",
        help=(
            "Comma-separated columns to display "
            f"(default table: {','.join(DEFAULT_COLUMNS)}; "
            f"json/csv: {','.join(LIST_COLUMNS)})"
        ),
    )
    list_parser.add_argument(
        "--map",
        metavar="MAP",
        help=_("Filter by map name"),
    )
    list_parser.add_argument(
        "--country",
        metavar="CODE",
        help=_("Filter by country code"),
    )
    list_parser.add_argument(
        "--min-players",
        type=int,
        metavar="N",
        help=_("Filter servers with at least N players"),
    )
    list_parser.add_argument(
        "--max-players",
        type=int,
        metavar="N",
        help=_("Filter servers with at most N players"),
    )
    list_parser.add_argument(
        "--search",
        metavar="TEXT",
        help=_("Search in server name"),
    )
    list_parser.add_argument(
        "--favorites-only",
        action="store_true",
        help=_("Show only favorite servers"),
    )
    list_parser.add_argument(
        "--modded",
        action="store_true",
        help=_("Show only modded servers"),
    )
    list_parser.add_argument(
        "--vanilla",
        action="store_true",
        help=_("Show only vanilla (non-modded) servers"),
    )
    list_parser.add_argument(
        "--online-only",
        action="store_true",
        help=_("Show only servers with at least one player"),
    )
    list_parser.add_argument(
        "--empty",
        action="store_true",
        help=_("Show only empty servers (zero players)"),
    )
    list_parser.add_argument(
        "--format",
        choices=("table", "json", "csv"),
        default="table",
        help=_("Output format (default: table)"),
    )
    list_parser.add_argument(
        "--output",
        metavar="PATH",
        help=(
            _(
                "Write output to a file instead of stdout "
                "(pagination info goes to stderr)"
            )
        ),
    )
    list_parser.add_argument(
        "--no-header",
        action="store_true",
        help=_("Omit pagination info and column headers (scriptable output)"),
    )

    info_parser = servers_sub.add_parser("info", help=_("Show a server by id"))
    info_parser.add_argument("server_id")

    a2s_parser = servers_sub.add_parser("a2s", help=_("Query server info via A2S"))
    a2s_parser.add_argument("ip")
    a2s_parser.add_argument("port", type=_port)

    stats_parser = servers_sub.add_parser(
        "stats", help=_("Show server list statistics")
    )
    stats_parser.add_argument(
        "--refresh",
        action="store_true",
        help=_("Bypass the cache and fetch fresh data"),
    )

    connect_parser = servers_sub.add_parser(
        "connect", help=_("Launch the game on a server (ip:port or id)")
    )
    connect_parser.add_argument(
        "server",
        help=_("Server id, ip:port or rank in the default 'servers list' view"),
    )
    connect_parser.add_argument(
        "--force-mod-validation",
        action="store_true",
        help=_("Force mod validation before launch"),
    )
    connect_parser.add_argument(
        "--add-favorite",
        action="store_true",
        help=_("Add the server to favorites without asking"),
    )
    connect_parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help=_("Assume yes to prompts (add the server to favorites without asking)"),
    )


def _table_display_rows(
    rows: list[dict[str, Any]], columns: list[str]
) -> list[dict[str, Any]]:
    """Return row copies formatted for table display.

    When ``players`` is displayed, it is rendered as ``current/max``
    (e.g. ``170/170``). JSON and CSV keep the raw numeric values.
    """
    if "players" not in columns:
        return rows
    display_rows = []
    for row in rows:
        display = dict(row)
        players = display.get("players")
        max_players = display.get("maxPlayers")
        if players is not None and max_players is not None:
            display["players"] = f"{players}/{max_players}"
        display_rows.append(display)
    return display_rows


def _to_dict(server: Any) -> dict[str, Any]:
    if is_dataclass(server):
        return asdict(cast(Any, server))
    if isinstance(server, dict):
        # Copy: callers annotate rows (rank/address); the dict may be
        # owned by the source's cache and must not be mutated.
        return dict(server)
    return dict(vars(server))


def _player_count(row: dict[str, Any]) -> int:
    """Return the current player count of a server row (0 when unknown)."""
    try:
        return int(row.get("players") or 0)
    except (TypeError, ValueError):
        return 0


def _parse_filters(raw: list[str] | None) -> dict[str, Any] | None:
    if not raw:
        return None
    filters: dict[str, Any] = {}
    for item in raw:
        key, sep, value = item.partition("=")
        if not sep:
            raise ValueError(f"invalid filter (expected KEY=VALUE): {item!r}")
        if key not in _FILTER_KEY_SET:
            raise ValueError(f"unknown filter key '{key}' (valid: {_FILTER_KEYS})")
        if key in _STRING_FILTER_KEYS:
            filters[key] = value
        elif key in _INT_FILTER_KEYS:
            try:
                filters[key] = int(value)
            except ValueError:
                raise ValueError(
                    f"invalid integer for filter '{key}': {value!r}"
                ) from None
        else:
            filters[key] = coerce_value(value, "bool")
    return filters


def _parse_columns(raw: str) -> list[str]:
    """Validate and return the list of columns to display.

    Args:
        raw: Comma-separated column names.

    Returns:
        Ordered list of valid column names.

    Raises:
        ValueError: when no column is requested or an unknown one is.
    """
    seen: set[str] = set()
    columns: list[str] = []
    for col in (part.strip() for part in raw.split(",")):
        if col and col not in seen:
            seen.add(col)
            columns.append(col)
    if not columns:
        raise ValueError("no columns requested")
    for col in columns:
        if col not in LIST_COLUMNS:
            raise ValueError(
                f"unknown column '{col}' (valid: {', '.join(LIST_COLUMNS)})"
            )
    return columns


def _parse_sort_criteria(
    sort_by: list[str] | None, sort_order: list[str] | None
) -> list[tuple[str, bool]]:
    """Build the list of ``(column, reverse)`` sort criteria.

    Args:
        sort_by: Column names from ``--sort-by`` (repeatable).
        sort_order: Orders from ``--sort-order`` (repeatable), matched
            positionally to ``sort_by``.

    Returns:
        List of ``(column, reverse)`` tuples, in priority order
        (first = most significant). Defaults to ``[("players", True)]``.

    Raises:
        ValueError: when a sort column is invalid.
    """
    columns = sort_by or ["players"]
    orders = sort_order or []

    criteria: list[tuple[str, bool]] = []
    for index, column in enumerate(columns):
        # An unspecified order defaults to desc for that key (matching
        # the ``--help`` text); it does not inherit the previous key's order.
        reverse = orders[index] == "desc" if index < len(orders) else True
        criteria.append((column, reverse))
    return criteria


def _numeric_sort_key(
    column: str, reverse: bool
) -> Callable[[dict[str, Any]], tuple[int, int | None]]:
    """Build a sort key for a numeric column.

    ``None`` and non-numeric values map to ``(1, 0)`` so they always sort
    last; descending order negates the value instead of reversing the
    comparison, keeping missing values last in both directions.
    """

    def key(row: dict[str, Any]) -> tuple[int, int | None]:
        value = row.get(column)
        if value is None:
            return (1, 0)
        try:
            numeric = int(value)
        except (TypeError, ValueError):
            return (1, 0)
        return (0, -numeric) if reverse else (0, numeric)

    return key


def _sort_text_column(
    rows: list[dict[str, Any]], column: str, reverse: bool
) -> list[dict[str, Any]]:
    """Sort rows on a text column, keeping ``None`` values last.

    Present values are sorted according to ``reverse`` then ``None``
    values are appended, whatever the sort direction.
    """
    present = [row for row in rows if row.get(column) is not None]
    missing = [row for row in rows if row.get(column) is None]
    present.sort(key=lambda row: str(row.get(column)), reverse=reverse)
    return present + missing


def _sort_rows(
    rows: list[dict[str, Any]], criteria: list[tuple[str, bool]]
) -> list[dict[str, Any]]:
    """Sort server rows by multiple criteria.

    Criteria are applied in priority order (first = most significant) using
    Python's stable sort, from least to most significant key. Numeric columns
    are compared as integers; other columns as strings. Missing or ``None``
    values always sort last.

    Args:
        rows: Server rows (dicts).
        criteria: List of ``(column, reverse)`` tuples.

    Returns:
        A new sorted list (the input is not mutated).
    """
    result = list(rows)

    # Stable sort: apply from least significant to most significant key.
    for column, reverse in reversed(criteria):
        if column in _NUMERIC_COLUMNS:
            result.sort(key=_numeric_sort_key(column, reverse))
        else:
            result = _sort_text_column(result, column, reverse)

    return result


def _build_shortcut_filters(args: argparse.Namespace) -> dict[str, Any]:
    """Build the filter dict from CLI shortcut arguments.

    Shortcuts are merged with any explicit ``--filter KEY=VALUE`` options;
    explicit filters take precedence over shortcuts.
    """
    shortcuts: dict[str, Any] = {}
    if args.map:
        shortcuts["map"] = args.map
    if args.country:
        shortcuts["country"] = args.country
    if args.min_players is not None:
        shortcuts["min_players"] = args.min_players
    if args.max_players is not None:
        shortcuts["max_players"] = args.max_players
    if args.search and args.search.strip():
        shortcuts["search_text"] = args.search.strip()
    if args.favorites_only:
        shortcuts["favorites_only"] = True
    if args.modded:
        shortcuts["is_modded"] = True
    if args.vanilla:
        shortcuts["is_modded"] = False
    if args.online_only:
        # Keep a stronger explicit threshold instead of overwriting it.
        shortcuts["min_players"] = max(shortcuts.get("min_players", 0), 1)
    # ``--empty`` has no shortcut entry: the shared PlayerCountFilter
    # treats ``max_players=0`` as "unset" (the GUI relies on that), so
    # the command applies the zero-player selection itself.
    return shortcuts


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute a ``servers`` subcommand."""
    source = ctx.get("server_source")
    if source is None:
        print(_("server source not available"), file=sys.stderr)
        return 1

    if args.servers_action == "list":
        return _run_list(ctx, source, args)

    if args.servers_action == "info":
        server = None
        # Accepter soit un identifiant interne (steam_..., dzsa_...),
        # soit une adresse "ip:port".
        if ":" in args.server_id:
            try:
                ip, port_str = args.server_id.rsplit(":", 1)
                server = source.get_server_by_ip_port(ip, int(port_str))
            except ValueError:
                server = None
        if server is None:
            server = source.get_server_by_id(args.server_id)
        if server is None:
            print(
                _("server not found: {server_id}").format(server_id=args.server_id),
                file=sys.stderr,
            )
            return 1
        print_json(_to_dict(server))
        return 0

    if args.servers_action == "a2s":
        a2s = ctx.get("a2s_query_service")
        if a2s is None:
            print(_("A2S query service not available"), file=sys.stderr)
            return 1
        info = run_async(lambda: a2s.get_server_info_async(args.ip, args.port))
        if info is None:
            print(_("no A2S response %s:%s") % (args.ip, args.port), file=sys.stderr)
            return 1
        print_json(_to_dict(info))
        return 0

    if args.servers_action == "stats":
        return _run_stats(ctx, source, args.refresh)

    if args.servers_action == "connect":
        return _run_connect(
            ctx,
            source,
            args.server,
            args.add_favorite,
            args.yes,
            force_mod_validation=args.force_mod_validation,
        )

    return 1


def _run_list(
    ctx: ApplicationContext, source: IServerSource, args: argparse.Namespace
) -> int:
    """Execute a ``servers list`` subcommand."""
    if args.limit < 1:
        print(
            _("--limit must be >= 1, got {limit}").format(limit=args.limit),
            file=sys.stderr,
        )
        return 1
    if args.modded and args.vanilla:
        print(_("--modded and --vanilla are mutually exclusive"), file=sys.stderr)
        return 1
    if args.online_only and args.empty:
        print(
            _("--online-only and --empty are mutually exclusive"),
            file=sys.stderr,
        )
        return 1
    effective_sort_columns = args.sort_by or ["players"]
    if args.sort_order and len(args.sort_order) > len(effective_sort_columns):
        print(
            "more --sort-order values than --sort-by columns",
            file=sys.stderr,
        )
        return 1
    try:
        explicit_filters = _parse_filters(args.filter)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    # Filtres raccourcis fusionnés avec les filtres explicites
    # (--filter KEY=VALUE l'emporte sur les raccourcis).
    filters: dict[str, Any] = {}
    filters.update(_build_shortcut_filters(args))
    if explicit_filters:
        filters.update(explicit_filters)

    # Valider les colonnes demandées avant toute récupération. Les
    # formats machine (json/csv) gardent toutes les colonnes par défaut
    # pour ne rien perdre pour les scripts.
    default_columns = (
        ",".join(DEFAULT_COLUMNS)
        if args.format == "table" and not json_enabled()
        else ",".join(LIST_COLUMNS)
    )
    try:
        columns = _parse_columns(args.columns or default_columns)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    page_number = max(1, args.page)
    start = (page_number - 1) * args.limit

    pages = source.get_servers_paginated(filters=filters, force_refresh=args.refresh)

    # Récupérer l'ensemble des serveurs retournés par la source
    # (toutes les pages confondues) avant tout tri ou pagination.
    all_servers: list[Any] = []
    for server_page in pages:
        all_servers.extend(server_page)

    # Appliquer les filtres sur l'ensemble des serveurs, pas sur une page.
    if filters:
        filter_service = ctx.get("server_filter_service")
        if filter_service is not None:
            all_servers = filter_service.filter_servers(all_servers, filters)

    # Convertir en dicts, trier l'ensemble (multi-critères), puis numéroter
    # le classement.
    rows = [_to_dict(server) for server in all_servers]
    if args.empty:
        rows = [row for row in rows if not _player_count(row)]
    criteria = _parse_sort_criteria(args.sort_by, args.sort_order)
    rows = _sort_rows(rows, criteria)
    for idx, row in enumerate(rows, 1):
        row["rank"] = idx
        ip, port = row.get("ip"), row.get("port")
        row["address"] = f"{ip}:{port}" if ip and port else ""

    total = len(rows)
    total_pages = max(1, math.ceil(total / args.limit)) if args.limit > 0 else 1
    shown = rows[start : start + args.limit]

    # En-tête de pagination (i18n : msgid en anglais, placeholders conservés).
    # Avec --output, il part sur stderr pour garder stdout et le fichier
    # réservés aux données.
    if total and not args.no_header:
        print(
            _(
                "Page {current_page} of {total_pages} — "
                "{shown_count} of {total_count} servers"
            ).format(
                current_page=page_number,
                total_pages=total_pages,
                shown_count=len(shown),
                total_count=total,
            ),
            file=(
                sys.stderr
                if args.output or args.format in ("json", "csv") or json_enabled()
                else sys.stdout
            ),
        )

    # ``--columns`` sélectionne aussi les champs du JSON.
    json_rows = [{col: row.get(col) for col in columns} for row in shown]

    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as output_stream:
                if args.format == "csv":
                    print_csv(
                        shown,
                        columns,
                        header=not args.no_header,
                        file=output_stream,
                    )
                elif args.format == "json" or json_enabled():
                    print_json(json_rows, file=output_stream)
                else:
                    print_table(
                        _table_display_rows(shown, columns),
                        columns,
                        no_header=args.no_header,
                        file=output_stream,
                    )
        except OSError as exc:
            print(
                _("could not open output file '{path}': {error}").format(
                    path=args.output, error=exc
                ),
                file=sys.stderr,
            )
            return 1
    else:
        if args.format == "csv":
            print_csv(shown, columns, header=not args.no_header)
        elif args.format == "json" or json_enabled():
            print_json(json_rows)
        else:
            print_table(
                _table_display_rows(shown, columns),
                columns,
                no_header=args.no_header,
            )
    return 0


def _run_stats(ctx: ApplicationContext, source: IServerSource, refresh: bool) -> int:
    """Show aggregated statistics on the server list."""
    pages = source.get_servers_paginated(force_refresh=refresh)
    all_servers: list[dict[str, Any]] = []
    for page in pages:
        all_servers.extend(page)

    rows = [_to_dict(s) for s in all_servers]
    total = len(rows)
    players_online = sum(_player_count(r) for r in rows)
    empty = sum(1 for r in rows if not _player_count(r))
    modded = sum(1 for r in rows if r.get("is_modded"))
    # is_modded=None means "undetected" (valid source output), not vanilla.
    vanilla = sum(1 for r in rows if r.get("is_modded") is False)
    unknown = total - modded - vanilla
    country_counter = Counter(
        str(r.get("country") or "") for r in rows if r.get("country")
    )
    top_countries = country_counter.most_common(5)

    print(_("Total servers: {total}").format(total=total))
    print(_("Players online: {players}").format(players=players_online))
    print(_("Empty servers: {empty}").format(empty=empty))
    print(_("Modded: {modded}").format(modded=modded))
    print(_("Vanilla: {vanilla}").format(vanilla=vanilla))
    print(_("Unknown: {unknown}").format(unknown=unknown))
    print()
    print(_("Top 5 countries:"))
    for country, count in top_countries:
        print(f"  {country or _('Unknown')}: {count}")
    return 0


def resolve_by_rank(source: IServerSource, rank: int) -> dict[str, Any] | None:
    """Return the server at ``rank`` (1-based) in the default sorted list.

    Uses the same ordering as ``servers list`` with no filters (players
    descending), so the rank matches the ``rank`` column shown there.
    """
    if rank < 1:
        return None
    rows: list[dict[str, Any]] = []
    for page in source.get_servers_paginated():
        for server in page:
            rows.append(_to_dict(server))
    rows = _sort_rows(rows, [("players", True)])
    if rank > len(rows):
        return None
    return rows[rank - 1]


def resolve_server_ref(
    ctx: ApplicationContext,
    source: IServerSource | None,
    controller: Any,
    ref: str,
) -> dict[str, Any] | None:
    """Resolve a server by rank, ip:port, or id.

    Single point of truth shared by ``servers connect`` and ``launch
    connect`` so both entry points resolve references identically.
    ``source`` may be ``None``; in that case rank resolution is skipped
    and the controller methods are used instead.
    """
    resolved: dict[str, Any] | None
    if is_rank_ref(ref):
        if source is not None:
            by_rank = resolve_by_rank(source, int(ref))
            if by_rank is not None:
                return by_rank
        # Numeric ids (e.g. BattleMetrics) fall back to an id lookup so a
        # bare id copied from ``servers list`` JSON stays launchable.
        resolved = controller.find_server_by_id(ref)
    elif ":" in ref:
        ip, _sep, port = ref.rpartition(":")
        try:
            resolved = controller.find_server_by_ip_port(ip, int(port))
        except (TypeError, ValueError):
            resolved = None
    else:
        resolved = controller.find_server_by_id(ref)
    return resolved


def _enrich_server_mods(ctx: ApplicationContext, server_data: dict[str, Any]) -> None:
    """Populate ``details.modIds`` via an A2S query when missing.

    Server lists carry no mod data; without this the launch validator
    falls back to a vanilla launch on modded servers.
    """
    details = server_data.get("details")
    has_mod_info = (
        isinstance(details, dict) and isinstance(details.get("modIds"), list)
    ) or bool(server_data.get("mods"))
    if has_mod_info or not ctx.has_service("a2s_query_service"):
        return
    ip = server_data.get("ip")
    port = server_data.get("port")
    if not ip or not port:
        return
    try:
        port_int = int(port)
    except (TypeError, ValueError):
        return
    query_port_raw = server_data.get("portQuery") or port_int
    try:
        query_port = int(query_port_raw)
    except (TypeError, ValueError):
        query_port = port_int

    print(
        _("Querying server mods via A2S..."),
        file=sys.stderr if json_enabled() else sys.stdout,
    )
    a2s = ctx.get("a2s_query_service")
    mods_list, _info, _source = a2s.get_full_server_data(
        str(ip),
        port_int,
        query_port,
        server_name=server_data.get("name"),
    )
    if mods_list is None:
        print(
            _("warning: could not query server mods; launching without a mod list"),
            file=sys.stderr,
        )
        return
    workshop_ids = [
        str(mod.workshop_id) for mod in mods_list if getattr(mod, "workshop_id", 0)
    ]
    details = server_data.setdefault("details", {})
    details["modIds"] = workshop_ids
    if workshop_ids:
        server_data["mods"] = workshop_ids
    else:
        server_data.pop("mods", None)
    print(
        _("Server requires {count} mod(s)").format(count=len(workshop_ids)),
        file=sys.stderr if json_enabled() else sys.stdout,
    )


def _launch_resolved_server(
    ctx: ApplicationContext,
    server_data: dict[str, Any],
    add_favorite: bool = False,
    yes: bool = False,
    force_mod_validation: bool = False,
) -> int:
    """Enrich mod info, prompt for favorite, then launch the game.

    Shared by ``servers connect`` and ``launch connect`` so both entry
    points behave identically.
    """
    server_data = dict(server_data)
    if isinstance(server_data.get("details"), dict):
        server_data["details"] = dict(server_data["details"])
    _enrich_server_mods(ctx, server_data)
    maybe_prompt_add_favorite(ctx, server_data, force=add_favorite or yes)

    controller = ctx.get("launcher_controller")
    if controller is None:
        print(_("launcher controller not available"), file=sys.stderr)
        return 1

    def progress(message: str, percent: int) -> None:
        # Human progress must never pollute stdout in --json mode.
        stream = sys.stderr if json_enabled() else sys.stdout
        stream.write(f"\r[{percent}%] {message}")
        stream.flush()

    def status(message: str) -> None:
        print(message, file=sys.stderr if json_enabled() else sys.stdout)

    result = run_async(
        lambda: controller.launch_game(
            server_data,
            force_mod_validation=force_mod_validation,
            progress_callback=progress,
            status_callback=status,
        )
    )

    if json_enabled():
        print_json(
            {
                "success": bool(getattr(result, "success", False)),
                "message": str(getattr(result, "message", result)),
            }
        )
    else:
        print(getattr(result, "message", result))
    return 0 if getattr(result, "success", False) else 1


def _run_connect(
    ctx: ApplicationContext,
    source: IServerSource,
    server_ref: str,
    add_favorite: bool = False,
    yes: bool = False,
    force_mod_validation: bool = False,
) -> int:
    """Launch the game on a server identified by id, ip:port or rank."""
    controller = ctx.get("launcher_controller")
    if controller is None:
        print(_("launcher controller not available"), file=sys.stderr)
        return 1

    server = resolve_server_ref(ctx, source, controller, server_ref)
    if server is None:
        print(
            _("server not found: {server_ref}").format(server_ref=server_ref),
            file=sys.stderr,
        )
        return 1

    return _launch_resolved_server(
        ctx,
        dict(server),
        add_favorite=add_favorite,
        yes=yes,
        force_mod_validation=force_mod_validation,
    )
