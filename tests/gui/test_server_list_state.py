from typing import Any

import pytest

from core.types.server import Server
from gui.server_browser.model.server_list_state import (
    PaginationState,
    ServerListState,
    ServerSorter,
)


@pytest.fixture
def sample_items() -> list[int]:
    """Provides a sample list of 100 items for pagination tests."""
    return list(range(100))


def test_pagination_initial_state() -> None:
    paginator = PaginationState(page_size=20)
    assert paginator.current_page == 0
    assert paginator.page_size == 20


def test_total_pages_calculation(sample_items: list[int]) -> None:
    paginator = PaginationState(page_size=20)
    assert paginator.get_total_pages(len(sample_items)) == 5

    paginator_uneven = PaginationState(page_size=21)
    assert (
        paginator_uneven.get_total_pages(len(sample_items)) == 5
    )  # 99/21 = 4.7 -> 5 pages

    paginator_empty = PaginationState(page_size=20)
    assert paginator_empty.get_total_pages(0) == 1


def test_get_page_subset(sample_items: list[int]) -> None:
    paginator = PaginationState(page_size=10)

    # First page
    subset = paginator.get_page_subset(sample_items)
    assert subset == list(range(10))

    # Go to page 3 (0-indexed)
    paginator.go_to_page(2, len(sample_items))
    subset = paginator.get_page_subset(sample_items)
    assert subset == list(range(20, 30))

    # Last page
    paginator.go_to_page(9, len(sample_items))
    subset = paginator.get_page_subset(sample_items)
    assert subset == list(range(90, 100))


def test_page_navigation(sample_items: list[int]) -> None:
    paginator = PaginationState(page_size=25)

    # Next page
    assert paginator.next_page(len(sample_items)) is True
    assert paginator.current_page == 1

    # Go to last page
    paginator.go_to_page(3, len(sample_items))
    assert paginator.current_page == 3

    # Cannot go past last page
    assert paginator.next_page(len(sample_items)) is False
    assert paginator.current_page == 3

    # Previous page
    assert paginator.previous_page() is True
    assert paginator.current_page == 2

    # Go to first page
    paginator.go_to_page(0, len(sample_items))
    assert paginator.current_page == 0

    # Cannot go before first page
    assert paginator.previous_page() is False
    assert paginator.current_page == 0


def test_get_page_info(sample_items: list[int]) -> None:
    paginator = PaginationState(page_size=10)
    assert paginator.get_page_info(len(sample_items)) == "Page 1 of 10"

    paginator.go_to_page(4, len(sample_items))
    assert paginator.get_page_info(len(sample_items)) == "Page 5 of 10"


#
# Header column indices used in ServerTableWidget._headers:
#   0: Fav   1: Rank   2: Name   3: Players   4: Country   5: Address   6: Mods


@pytest.fixture
def sample_servers() -> list[dict[str, Any]]:
    """Provides a sample list of server dictionaries for sorting tests."""
    return [
        {
            "name": "Server B",
            "players": 50,
            "rank": 2,
            "api_rank": 2,
            "ip": "1.1.1.2",
            "port": 2302,
            "country": "DE",
        },
        {
            "name": "Server A",
            "players": 10,
            "rank": 3,
            "api_rank": 3,
            "ip": "1.1.1.1",
            "port": 2302,
            "country": "US",
        },
        {
            "name": "Server C",
            "players": 50,
            "rank": 1,
            "api_rank": 1,
            "ip": "1.1.1.3",
            "port": 2302,
            "country": "FR",
        },
        {
            "name": "server d",
            "players": 0,
            "rank": 4,
            "api_rank": 4,
            "ip": "1.1.1.4",
            "port": 2302,
            "country": "AU",
        },
    ]


def test_server_sorter_initial_state() -> None:
    sorter = ServerSorter(sortable_columns=[1, 2, 3])
    assert sorter.current_column == -1
    assert sorter.is_ascending is True
    assert sorter.is_sorting_enabled_for_column(1) is True
    assert sorter.is_sorting_enabled_for_column(2) is True
    assert sorter.is_sorting_enabled_for_column(0) is False  # Fav not sortable
    assert sorter.is_sorting_enabled_for_column(4) is False  # Country not sortable
    assert sorter.is_sorting_enabled_for_column(0) is False  # Fav not sortable


def test_sort_by_name(sample_servers: list[dict[str, Any]]) -> None:
    sorter = ServerSorter(sortable_columns=[2])
    sorter.set_sort_column(2)  # Column 2 = Name

    # Ascending
    sorted_list = sorter.sort(sample_servers.copy())
    assert [s["name"] for s in sorted_list] == [
        "Server A",
        "Server B",
        "Server C",
        "server d",
    ]

    # Descending
    sorter.set_sort_column(2)  # Toggle direction
    sorted_list = sorter.sort(sample_servers.copy())
    assert [s["name"] for s in sorted_list] == [
        "server d",
        "Server C",
        "Server B",
        "Server A",
    ]


def test_sort_by_players(sample_servers: list[dict[str, Any]]) -> None:
    sorter = ServerSorter(sortable_columns=[3])
    sorter.set_sort_column(3)  # Column 3 = Players

    # Ascending
    sorted_list = sorter.sort(sample_servers.copy())
    assert [s["players"] for s in sorted_list] == [0, 10, 50, 50]

    # Descending
    sorter.set_sort_column(3)  # Toggle direction
    sorted_list = sorter.sort(sample_servers.copy())
    assert [s["players"] for s in sorted_list] == [50, 50, 10, 0]


def test_sort_by_rank(sample_servers: list[dict[str, Any]]) -> None:
    sorter = ServerSorter(sortable_columns=[1])
    sorter.set_sort_column(1)  # Column 1 = Rank

    # Ascending
    sorted_list = sorter.sort(sample_servers.copy())
    assert [s["rank"] for s in sorted_list] == [1, 2, 3, 4]

    # Descending
    sorter.set_sort_column(1)  # Toggle direction
    sorted_list = sorter.sort(sample_servers.copy())
    assert [s["rank"] for s in sorted_list] == [4, 3, 2, 1]


def test_sort_by_mods(sample_servers: list[dict[str, Any]]) -> None:
    """Sort servers by mod count (column 6 = Mods)."""
    servers_with_mods = [
        *sample_servers,
        {
            "name": "Server E 2mods",
            "players": 40,
            "rank": 5,
            "api_rank": 5,
            "ip": "1.1.1.5",
            "port": 2302,
            "country": "UK",
            "details": {"modIds": ["mod_A", "mod_B"]},
        },
        {
            "name": "Server F 0mods_END",
            "players": 30,
            "rank": 6,
            "api_rank": 6,
            "ip": "1.1.1.6",
            "port": 2302,
            "details": {"modIds": []},
        },
    ]
    sorter = ServerSorter(sortable_columns=[6])
    sorter.set_sort_column(6)  # Column 6 = Mods

    # Ascending: 0-mods servers first, then 2-mods
    sorted_list = sorter.sort(servers_with_mods.copy())
    mods_found = [
        len(s.get("details", {}).get("modIds", s.get("modIds", [])))
        for s in sorted_list
    ]
    assert mods_found == [0, 0, 0, 0, 0, 2], f"Expected [0,0,0,0,0,2] got {mods_found}"

    # Descending: 2-mods first, then 0-mods
    sorter.set_sort_column(6)  # Toggle direction
    sorted_list = sorter.sort(servers_with_mods.copy())
    mods_found_desc = [
        len(s.get("details", {}).get("modIds", s.get("modIds", [])))
        for s in sorted_list
    ]
    assert mods_found_desc == [
        2,
        0,
        0,
        0,
        0,
        0,
    ], f"Expected [2,0,0,0,0,0] got {mods_found_desc}"


def test_stable_sort(sample_servers: list[dict[str, Any]]) -> None:
    """Tests that sorting is stable (e.g., two servers with 50 players keep their relative order)."""
    sorter = ServerSorter(sortable_columns=[3])
    sorter.set_sort_column(3)  # Column 3 = Players
    sorter.set_sort_column(3)  # Toggle to descending

    sorted_list = sorter.sort(sample_servers.copy())

    # The two servers with 50 players should appear in their original relative order
    # In the original list, Server B (rank 2) is before Server C (rank 1)
    # Python's sort is stable, so this order should be preserved for equal keys.
    fifty_player_servers = [s for s in sorted_list if s["players"] == 50]
    assert len(fifty_player_servers) == 2
    # This test depends on the stability of list.sort(), which is guaranteed in Python.
    # The order of equal elements is preserved.
    assert fifty_player_servers[0]["name"] == "Server B"
    assert fifty_player_servers[1]["name"] == "Server C"


def test_favorites_always_first(sample_servers: list[dict[str, Any]]) -> None:
    """Favorites must stay on top regardless of the selected sort column/direction."""
    favorite_names = {"Server A", "server d"}

    def is_favorite(server: dict[str, Any]) -> bool:
        return server.get("name") in favorite_names

    sorter = ServerSorter(sortable_columns=[3], is_favorite=is_favorite)
    sorter.set_sort_column(3)  # Column 3 = Players, ascending

    sorted_list = sorter.sort(sample_servers.copy())
    # Favorites first (sorted by players asc within group), then non-favorites
    assert [s["name"] for s in sorted_list] == [
        "server d",  # favorite, 0 players
        "Server A",  # favorite, 10 players
        "Server B",  # 50 players (stable order vs Server C)
        "Server C",  # 50 players
    ]

    # Toggle to descending: favorites still on top
    sorter.set_sort_column(3)
    sorted_list = sorter.sort(sample_servers.copy())
    assert [s["name"] for s in sorted_list] == [
        "Server A",  # favorite, 10 players
        "server d",  # favorite, 0 players
        "Server B",  # 50 players
        "Server C",  # 50 players
    ]


def test_favorites_first_without_sort_column(
    sample_servers: list[dict[str, Any]],
) -> None:
    """Favorites are moved on top even when no sort column is selected."""
    sorter = ServerSorter(
        sortable_columns=[3], is_favorite=lambda s: s.get("name") == "Server C"
    )
    sorted_list = sorter.sort(sample_servers.copy())
    assert sorted_list[0]["name"] == "Server C"
    # Non-favorites keep their original relative order (stable sort)
    assert [s["name"] for s in sorted_list[1:]] == ["Server B", "Server A", "server d"]


def test_set_page_size_invalid_does_not_change() -> None:
    """set_page_size with <=0 is a no-op (line 32-34)."""
    paginator = PaginationState(page_size=20)
    paginator.set_page_size(0)
    assert paginator.page_size == 20
    assert paginator.current_page == 0  # not reset

    paginator.set_page_size(-5)
    assert paginator.page_size == 20


def test_set_page_size_valid_resets_to_first() -> None:
    """set_page_size with positive value resets to page 0."""
    paginator = PaginationState(page_size=20)
    paginator.go_to_page(3, 100)
    paginator.set_page_size(10)
    assert paginator.page_size == 10
    assert paginator.current_page == 0


def test_get_page_info_zero_pages() -> None:
    """get_page_info with total_items=0 still returns a valid string (line 73)."""
    paginator = PaginationState(page_size=20)
    # get_total_pages(0) returns 1, so this exercises the fallback path
    # by directly verifying total_pages > 0 is always true
    info = paginator.get_page_info(0)
    assert "Page 1 of 1" in info

    # Also test the dead-code branch by mocking get_total_pages to return 0
    paginator2 = PaginationState(page_size=20)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(paginator2, "get_total_pages", lambda _: 0)
        assert paginator2.get_page_info(0) == "Page 1 of 1"


def test_set_sort_column_reset_to_none() -> None:
    """set_sort_column(-1) resets the sort column (lines 107-108)."""
    sorter = ServerSorter(sortable_columns=[1, 2, 3])
    sorter.set_sort_column(2)
    assert sorter.current_column == 2
    sorter.set_sort_column(-1)
    assert sorter.current_column == -1


def test_set_sort_column_non_sortable_ignored() -> None:
    """Setting a non-sortable column is a no-op (line 110)."""
    sorter = ServerSorter(sortable_columns=[1, 2, 3])
    sorter.set_sort_column(1)
    original = sorter.current_column
    sorter.set_sort_column(99)  # not in sortable_columns
    assert sorter.current_column == original


def test_get_favorite_status_without_favorite_func() -> None:
    """_get_favorite_status returns 1 when _is_favorite is None (line 142)."""
    sorter = ServerSorter(sortable_columns=[1, 2, 3], is_favorite=None)
    assert sorter._get_favorite_status({"id": "1"}) == 1


def test_get_players_value_error() -> None:
    """_get_sort_key_function: get_players handles ValueError (line 163)."""
    sorter = ServerSorter(sortable_columns=[3])
    sorter._sort_column = 3
    func = sorter._get_sort_key_function(3)
    result = func({"players": "abc"})
    assert result == 0


def test_get_players_type_error() -> None:
    """_get_sort_key_function: get_players handles TypeError (line 166)."""
    sorter = ServerSorter(sortable_columns=[3])
    sorter._sort_column = 3
    func = sorter._get_sort_key_function(3)
    result = func({"players": [1, 2, 3]})  # list can't convert to int
    assert result == 0


def test_get_mods_value_error() -> None:
    """_get_sort_key_function: get_mods handles ValueError (line 173)."""
    sorter = ServerSorter(sortable_columns=[6])
    sorter._sort_column = 6
    func = sorter._get_sort_key_function(6)
    func({"details": {"modIds": "not_a_list_len"}})
    # "not_a_list_len" has len() == 13, so this won't raise ValueError
    # Use a value that will raise when len() is called
    assert func({"details": {"modIds": object()}}) == 0


def test_get_mods_type_error() -> None:
    """_get_sort_key_function: get_mods handles TypeError (line 174)."""
    sorter = ServerSorter(sortable_columns=[6])
    sorter._sort_column = 6
    func = sorter._get_sort_key_function(6)
    result = func({"modIds": 12345})  # int has no len()
    assert result == 0


def test_sort_by_address_column(sample_servers: list[dict[str, Any]]) -> None:
    """Sort by Address column (column 5) exercises get_address (line 163)."""
    sorter = ServerSorter(sortable_columns=[5])
    sorter.set_sort_column(5)
    result = sorter.sort(sample_servers.copy())
    addresses = [f"{s.get('ip', '')}:{s.get('port', '')}" for s in result]
    assert addresses == sorted(addresses)


def test_sort_by_country_column(sample_servers: list[dict[str, Any]]) -> None:
    """Sort by Country column (column 4) exercises get_country (line 166)."""
    sorter = ServerSorter(sortable_columns=[4])
    sorter.set_sort_column(4)
    sorter.set_sort_direction(True)
    result = sorter.sort(sample_servers.copy())
    countries = [str(s.get("country", "")).lower() for s in result]
    assert countries == sorted(countries)


def _state_server(name: str) -> Server:
    """Build a minimal Server record for ServerListState tests."""
    return Server({"id": name, "name": name, "ip": "10.0.0.1", "port": 2302})


class TestServerListState:
    """Unit tests for the pure ServerListState data class."""

    def test_initial_state_is_empty(self) -> None:
        state = ServerListState()
        assert state.all_servers == []
        assert state.full_servers == []
        assert state.filtered_servers == []
        assert state.current_filters == {}
        assert state.remaining_cached_servers == []
        assert state.has_loaded_all is False
        assert state.needs_sort is True
        assert state.is_empty is True
        assert state.total_count == 0
        assert state.filtered_count == 0

    def test_replace_catalogue_populates_all_lists(self) -> None:
        state = ServerListState()
        servers = [_state_server("a"), _state_server("b")]
        state.replace_catalogue(servers)

        assert state.all_servers == servers
        assert state.full_servers == servers
        assert state.filtered_servers == servers
        # Same Server objects, independent list containers
        assert state.all_servers is not state.filtered_servers
        assert state.all_servers[0] is servers[0]
        assert state.needs_sort is True
        assert state.is_empty is False
        assert state.total_count == 2
        assert state.filtered_count == 2

    def test_replace_catalogue_copies_input(self) -> None:
        state = ServerListState()
        servers = [_state_server("a")]
        state.replace_catalogue(servers)
        servers.append(_state_server("b"))
        assert state.total_count == 1

    def test_append_batch_extends_and_refreshes_snapshot(self) -> None:
        state = ServerListState()
        state.replace_catalogue([_state_server("a")])
        state.filtered_servers = []
        state.needs_sort = False

        state.append_batch([_state_server("b"), _state_server("c")])

        assert state.total_count == 3
        assert state.full_servers == state.all_servers
        assert state.full_servers is not state.all_servers
        # Displayed list and sort flag are untouched by appends
        assert state.filtered_servers == []
        assert state.needs_sort is False

    def test_set_filtered_replaces_displayed_list_only(self) -> None:
        state = ServerListState()
        a, b = _state_server("a"), _state_server("b")
        state.replace_catalogue([a, b])

        state.set_filtered([b])

        assert state.filtered_servers == [b]
        assert state.filtered_servers[0] is b
        assert state.total_count == 2
        assert state.filtered_count == 1
        assert state.full_servers == [a, b]

    def test_clear_resets_everything(self) -> None:
        state = ServerListState()
        state.replace_catalogue([_state_server("a")])
        state.current_filters = {"name": "x"}
        state.remaining_cached_servers = [{"id": "cached"}]
        state.has_loaded_all = True
        state.needs_sort = False

        state.clear()

        assert state.is_empty is True
        assert state.all_servers == []
        assert state.full_servers == []
        assert state.filtered_servers == []
        assert state.current_filters == {}
        assert state.remaining_cached_servers == []
        assert state.has_loaded_all is False
        assert state.needs_sort is True
