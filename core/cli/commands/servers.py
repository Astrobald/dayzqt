"""``servers`` commands: browse servers."""

from __future__ import annotations

import argparse
import math
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, is_dataclass
from typing import Any, TextIO, cast

from core.application_context import ApplicationContext
from core.cli.async_util import run as run_async
from core.cli.coerce import coerce_value
from core.cli.favorite_prompt import maybe_prompt_add_favorite
from core.cli.render import print_csv, print_json, print_table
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


def register(subparsers: Any) -> None:
    """Register the ``servers`` subcommands."""
    parser = subparsers.add_parser("servers", help="Browse servers")
    servers_sub = parser.add_subparsers(dest="servers_action", required=True)

    list_parser = servers_sub.add_parser(
        "list",
        help="List servers (first page)",
        epilog=f"Filter keys: {_FILTER_KEYS}",
    )
    list_parser.add_argument("--limit", type=int, default=50)
    list_parser.add_argument(
        "--page",
        type=int,
        default=1,
        help="Page number (1-based, default: 1)",
    )
    list_parser.add_argument(
        "--refresh",
        action="store_true",
        help="Bypass the cache and fetch fresh data",
    )
    list_parser.add_argument(
        "--filter",
        action="append",
        default=None,
        metavar="KEY=VALUE",
        help="Server filter (repeatable)",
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
            "Sort order matched by position to --sort-by (repeatable). "
            "Choices: asc, desc. Default: desc for every key"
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
        help="Filter by map name",
    )
    list_parser.add_argument(
        "--country",
        metavar="CODE",
        help="Filter by country code",
    )
    list_parser.add_argument(
        "--min-players",
        type=int,
        metavar="N",
        help="Filter servers with at least N players",
    )
    list_parser.add_argument(
        "--max-players",
        type=int,
        metavar="N",
        help="Filter servers with at most N players",
    )
    list_parser.add_argument(
        "--search",
        metavar="TEXT",
        help="Search in server name",
    )
    list_parser.add_argument(
        "--favorites-only",
        action="store_true",
        help="Show only favorite servers",
    )
    list_parser.add_argument(
        "--modded",
        action="store_true",
        help="Show only modded servers",
    )
    list_parser.add_argument(
        "--vanilla",
        action="store_true",
        help="Show only vanilla (non-modded) servers",
    )
    list_parser.add_argument(
        "--online-only",
        action="store_true",
        help="Show only servers with at least one player",
    )
    list_parser.add_argument(
        "--empty",
        action="store_true",
        help="Show only empty servers (zero players)",
    )
    list_parser.add_argument(
        "--format",
        choices=("table", "json", "csv"),
        default="table",
        help="Output format (default: table)",
    )
    list_parser.add_argument(
        "--output",
        metavar="PATH",
        help=(
            "Write output to a file instead of stdout "
            "(pagination info goes to stderr)"
        ),
    )
    list_parser.add_argument(
        "--no-header",
        action="store_true",
        help="Omit pagination info and column headers (scriptable output)",
    )

    info_parser = servers_sub.add_parser("info", help="Show a server by id")
    info_parser.add_argument("server_id")

    a2s_parser = servers_sub.add_parser("a2s", help="Query server info via A2S")
    a2s_parser.add_argument("ip")
    a2s_parser.add_argument("port", type=int)

    stats_parser = servers_sub.add_parser("stats", help="Show server list statistics")
    stats_parser.add_argument(
        "--refresh",
        action="store_true",
        help="Bypass the cache and fetch fresh data",
    )

    connect_parser = servers_sub.add_parser(
        "connect", help="Launch the game on a server (ip:port or id)"
    )
    connect_parser.add_argument(
        "server", help="Server id, ip:port or rank in 'servers list'"
    )
    connect_parser.add_argument(
        "--add-favorite",
        action="store_true",
        help="Add the server to favorites without asking",
    )
    connect_parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Assume yes to prompts (add the server to favorites without asking)",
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
        return server
    return dict(vars(server))


def _parse_filters(raw: list[str] | None) -> dict[str, Any] | None:
    if not raw:
        return None
    filters: dict[str, Any] = {}
    for item in raw:
        key, sep, value = item.partition("=")
        if not sep:
            raise ValueError(f"invalid filter (expected KEY=VALUE): {item!r}")
        filters[key] = coerce_value(value)
    return filters


def _parse_columns(raw: str) -> list[str]:
    """Validate and return the list of columns to display.

    Args:
        raw: Comma-separated column names.

    Returns:
        Ordered list of valid column names.

    Raises:
        ValueError: when an unknown column is requested.
    """
    columns = [col.strip() for col in raw.split(",") if col.strip()]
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
    last_reverse = True  # default: desc
    for index, column in enumerate(columns):
        if index < len(orders):
            last_reverse = orders[index] == "desc"
        criteria.append((column, last_reverse))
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
    if args.search:
        shortcuts["search_text"] = args.search
    if args.favorites_only:
        shortcuts["favorites_only"] = True
    if args.modded:
        shortcuts["is_modded"] = True
    if args.vanilla:
        shortcuts["is_modded"] = False
    if args.online_only:
        shortcuts["min_players"] = 1
    if args.empty:
        shortcuts["max_players"] = 0
    return shortcuts


def run(ctx: ApplicationContext, args: argparse.Namespace) -> int:
    """Execute a ``servers`` subcommand."""
    source = ctx.get("server_source")

    if args.servers_action == "list":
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
            if args.format == "table"
            else ",".join(LIST_COLUMNS)
        )
        try:
            columns = _parse_columns(args.columns or default_columns)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1

        page_number = max(1, args.page)
        start = (page_number - 1) * args.limit

        pages = source.get_servers_paginated(
            filters=filters, force_refresh=args.refresh
        )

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
                file=sys.stderr if args.output else sys.stdout,
            )

        # ``--columns`` sélectionne aussi les champs du JSON.
        json_rows = [{col: row.get(col) for col in columns} for row in shown]

        output_stream: TextIO | None = None
        if args.output:
            with open(args.output, "w", encoding="utf-8") as f:
                output_stream = f
                try:
                    if args.format == "json":
                        print_json(json_rows, file=output_stream)
                    elif args.format == "csv":
                        print_csv(
                            shown,
                            columns,
                            header=not args.no_header,
                            file=output_stream,
                        )
                    else:
                        print_table(
                            _table_display_rows(shown, columns),
                            columns,
                            no_header=args.no_header,
                            file=output_stream,
                        )
                finally:
                    pass  # file closed by context manager
        else:
            if args.format == "json":
                print_json(json_rows)
            elif args.format == "csv":
                print_csv(shown, columns, header=not args.no_header)
            else:
                print_table(
                    _table_display_rows(shown, columns),
                    columns,
                    no_header=args.no_header,
                )
        return 0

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
        info = run_async(lambda: a2s.get_server_info_async(args.ip, args.port))
        if info is None:
            print(f"no A2S response for {args.ip}:{args.port}", file=sys.stderr)
            return 1
        print_json(_to_dict(info))
        return 0

    if args.servers_action == "stats":
        return _run_stats(ctx, source, args.refresh)

    if args.servers_action == "connect":
        return _run_connect(ctx, source, args.server, args.add_favorite, args.yes)

    return 1


def _run_stats(ctx: ApplicationContext, source: IServerSource, refresh: bool) -> int:
    """Show aggregated statistics on the server list."""
    pages = source.get_servers_paginated(force_refresh=refresh)
    all_servers: list[dict[str, Any]] = []
    for page in pages:
        all_servers.extend(page)

    rows = [_to_dict(s) for s in all_servers]
    total = len(rows)
    players_online = sum(int(r.get("players") or 0) for r in rows)
    empty = sum(1 for r in rows if not int(r.get("players") or 0))
    modded = sum(1 for r in rows if r.get("is_modded"))
    vanilla = sum(1 for r in rows if not r.get("is_modded"))
    country_counter = Counter(
        str(r.get("country") or "") for r in rows if r.get("country")
    )
    top_countries = country_counter.most_common(5)

    print(_("Total servers: {total}").format(total=total))
    print(_("Players online: {players}").format(players=players_online))
    print(_("Empty servers: {empty}").format(empty=empty))
    print(_("Modded: {modded}").format(modded=modded))
    print(_("Vanilla: {vanilla}").format(vanilla=vanilla))
    print()
    print(_("Top 5 countries:"))
    for country, count in top_countries:
        print(f"  {country or 'Unknown'}: {count}")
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


def _run_connect(
    ctx: ApplicationContext,
    source: IServerSource,
    server_ref: str,
    add_favorite: bool = False,
    yes: bool = False,
) -> int:
    """Launch the game on a server identified by id, ip:port or rank."""
    server = None
    if server_ref.isdigit():
        server = resolve_by_rank(source, int(server_ref))
    if server is None and ":" in server_ref:
        try:
            ip, port_str = server_ref.rsplit(":", 1)
            server = source.get_server_by_ip_port(ip, int(port_str))
        except ValueError:
            server = None
    if server is None:
        server = source.get_server_by_id(server_ref)
    if server is None:
        print(
            _("server not found: {server_ref}").format(server_ref=server_ref),
            file=sys.stderr,
        )
        return 1

    controller = ctx.get("launcher_controller")
    if controller is None:
        print(_("launcher controller not available"), file=sys.stderr)
        return 1

    server_data = dict(server)
    details = server_data.get("details")
    has_mod_info = (
        isinstance(details, dict) and isinstance(details.get("modIds"), list)
    ) or bool(server_data.get("mods"))
    if has_mod_info and ctx.has_service("a2s_query_service"):
        ip = server_data.get("ip") or ""
        port = server_data.get("port") or ""
        if ip and port:
            try:
                port_int = int(port)
            except (TypeError, ValueError):
                port_int = 0
            query_port_raw = server_data.get("portQuery") or port_int
            try:
                query_port = int(query_port_raw)
            except (TypeError, ValueError):
                query_port = port_int
            a2s = ctx.get("a2s_query_service")
            mods_list, _info, _source = a2s.get_full_server_data(
                str(ip),
                port_int,
                query_port,
                server_name=server_data.get("name"),
            )
            if mods_list is not None:
                workshop_ids = [
                    str(mod.workshop_id)
                    for mod in mods_list
                    if getattr(mod, "workshop_id", 0)
                ]
                server_data.setdefault("details", {})["modIds"] = workshop_ids
                if workshop_ids:
                    server_data["mods"] = workshop_ids
                else:
                    server_data.pop("mods", None)
                print(
                    _("Server requires {count} mod(s)").format(count=len(workshop_ids))
                )
            else:
                print(
                    _(
                        "warning: could not query server mods; launching without a mod list"
                    ),
                    file=sys.stderr,
                )
        else:
            print(_("launching without mod list"))

    maybe_prompt_add_favorite(ctx, server_data, force=add_favorite or yes)

    def progress(message: str, percent: int) -> None:
        sys.stdout.write(f"\r[{percent}%] {message}")
        sys.stdout.flush()

    def status(message: str) -> None:
        print(message)

    result = run_async(
        lambda: controller.launch_game(
            server_data,
            progress_callback=progress,
            status_callback=status,
        )
    )

    print(getattr(result, "message", result))
    return 0 if getattr(result, "success", False) else 1
