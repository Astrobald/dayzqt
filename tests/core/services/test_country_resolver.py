"""
Tests for CountryResolver — the stable, dict-independent country store.

Regression: the geolocated country must survive dict copies/merges that wipe
the in-band "country" field (e.g. clicking a server triggers a refresh that
overwrites it). The resolver keeps it keyed by a stable server identity.
"""

import pytest

from core.services.geolocation.country_resolver import CountryResolver


@pytest.fixture
def resolver() -> CountryResolver:
    CountryResolver._instance = None
    instance = CountryResolver.get_instance()
    instance.clear()
    return instance


def test_resolves_by_id(resolver: CountryResolver) -> None:
    server = {"id": "s1", "ip": "1.2.3.4", "port": 2302}
    resolver.set_country(server, "FR")
    assert resolver.get_country({"id": "s1"}) == "FR"


def test_resolves_by_ip_port_when_no_id(resolver: CountryResolver) -> None:
    server = {"ip": "1.2.3.4", "port": 2302}
    resolver.set_country(server, "DE")
    assert resolver.get_country({"ip": "1.2.3.4", "port": 2302}) == "DE"


def test_set_country_ignores_empty(resolver: CountryResolver) -> None:
    server = {"id": "s1"}
    resolver.set_country(server, "")
    resolver.set_country(server, None)
    assert resolver.get_country(server) is None


def test_survives_dict_country_wipe(resolver: CountryResolver) -> None:
    """Simulates the click bug: the dict country is overwritten with None,
    but the resolver (keyed by id) still returns the geolocated country."""
    server = {"id": "s1", "ip": "1.2.3.4", "port": 2302, "country": "FR"}
    resolver.set_country(server, "FR")

    # A later refresh/merge wipes the in-band field.
    server["country"] = None

    assert resolver.get_country(server) == "FR"


def test_falls_back_to_dict_when_unknown(resolver: CountryResolver) -> None:
    server = {"id": "s1", "country": "US"}
    assert resolver.get_country(server) == "US"


def test_id_takes_precedence_over_ip_port(resolver: CountryResolver) -> None:
    server = {"id": "s1", "ip": "1.2.3.4", "port": 2302}
    resolver.set_country({"id": "s1"}, "FR")
    resolver.set_country({"ip": "1.2.3.4", "port": 2302}, "DE")
    assert resolver.get_country(server) == "FR"


def test_singleton_shared(resolver: CountryResolver) -> None:
    assert CountryResolver.get_instance() is resolver
