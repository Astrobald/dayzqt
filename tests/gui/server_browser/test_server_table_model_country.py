"""
Regression tests: the server table Country column must read the country from
the CountryResolver, not only from the mutable server dict (which gets wiped
by refresh/merge on click).
"""

from unittest.mock import MagicMock

import pytest

from core.services.geolocation.country_resolver import CountryResolver
from gui.server_browser.view.server_table_model import ServerTableModel


@pytest.fixture
def resolver() -> CountryResolver:
    CountryResolver._instance = None
    instance = CountryResolver.get_instance()
    instance.clear()
    return instance


def test_country_column_uses_resolver_after_dict_wipe(
    resolver: CountryResolver, qapp: None
) -> None:
    model = ServerTableModel(
        server_manager_service=MagicMock(),
        headers=["Name", "Country"],
        country_resolver=resolver,
    )
    server = {
        "id": "s1",
        "ip": "1.2.3.4",
        "port": 2302,
        "name": "X",
        "country": "FR",
    }
    resolver.set_country(server, "FR")
    model.set_servers([server])

    # Simulate the click bug: a refresh/merge overwrites the in-band field.
    server["country"] = None

    index = model.index(0, 1)  # Country column
    assert model.data(index) == "FR"


def test_country_column_falls_back_to_dict_when_resolver_empty(
    resolver: CountryResolver, qapp: None
) -> None:
    model = ServerTableModel(
        server_manager_service=MagicMock(),
        headers=["Name", "Country"],
        country_resolver=resolver,
    )
    server = {"id": "s1", "name": "X", "country": "US"}
    model.set_servers([server])

    index = model.index(0, 1)
    assert model.data(index) == "US"
