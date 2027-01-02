"""Unit tests for WorkshopBatchParser (pure logic, no network)."""

import asyncio
from typing import Any, cast
from unittest.mock import MagicMock

import pytest

from core.services.cache.mods_cache_service import ModsCacheService
from core.services.mods.workshop_batch_parser import WorkshopBatchParser

DEFAULT_LIMIT = 10 * 1024 * 1024


class FakeResponse:
    """Minimal stand-in for an HTTP response object."""

    def __init__(
        self,
        json_data: Any,
        status_code: int = 200,
        headers: dict[str, Any] | None = None,
    ) -> None:
        self.json = json_data
        self.status_code = status_code
        self.headers = headers or {}


def make_parser(
    *,
    mods_cache_service: ModsCacheService | None = None,
    max_response_size: int = DEFAULT_LIMIT,
) -> WorkshopBatchParser:
    return WorkshopBatchParser(
        cache_lock=asyncio.Lock(),
        mods_cache_service=lambda: mods_cache_service,
        mod_details_cache_ttl=3600,
        max_response_size=lambda: max_response_size,
    )


def make_payload(details: Any) -> dict[str, Any]:
    return {"response": {"publishedfiledetails": details}}


# parse_response


def test_parse_normal_response() -> None:
    details = [{"publishedfileid": "12345678", "result": 1}]
    response = FakeResponse(make_payload(details))
    assert make_parser().parse_response(response, 1) == details


def test_parse_empty_details_returns_empty_list() -> None:
    response = FakeResponse(make_payload([]))
    assert make_parser().parse_response(response, 1) == []


def test_parse_none_response_returns_none() -> None:
    assert make_parser().parse_response(None, 1) is None


def test_parse_non_200_response_returns_none() -> None:
    response = FakeResponse(make_payload([]), status_code=500)
    assert make_parser().parse_response(response, 1) is None


def test_parse_oversized_content_length_returns_none() -> None:
    response = FakeResponse(
        make_payload([]), headers={"Content-Length": str(DEFAULT_LIMIT + 1)}
    )
    assert make_parser().parse_response(response, 1) is None


def test_parse_large_integer_content_length_returns_none() -> None:
    huge = "9" * 100
    response = FakeResponse(make_payload([]), headers={"Content-Length": huge})
    assert make_parser().parse_response(response, 1) is None


def test_parse_invalid_content_length_is_ignored() -> None:
    response = FakeResponse(make_payload([]), headers={"Content-Length": "abc"})
    assert make_parser().parse_response(response, 1) == []


def test_parse_none_content_length_type_is_ignored() -> None:
    response = FakeResponse(make_payload([]), headers={"Content-Length": None})
    assert make_parser().parse_response(response, 1) == []


def test_parse_missing_headers_attribute_is_allowed() -> None:
    class NoHeadersResponse:
        status_code = 200
        json = make_payload([])

    assert make_parser().parse_response(NoHeadersResponse(), 1) == []


@pytest.mark.parametrize(
    "json_data",
    ["top_level_string", [], 42, None],
)
def test_parse_non_dict_response_data_returns_none(json_data: Any) -> None:
    response = FakeResponse(json_data)
    assert make_parser().parse_response(response, 1) is None


@pytest.mark.parametrize(
    "json_data",
    [
        {},
        {"response": None},
        {"response": "not_a_dict"},
        {"response": []},
        {"response": {}},
        {"response": {"publishedfiledetails": None}},
        {"response": {"publishedfiledetails": {"not": "a_list"}}},
    ],
)
def test_parse_invalid_envelope_returns_none(json_data: dict[str, Any]) -> None:
    response = FakeResponse(json_data)
    assert make_parser().parse_response(response, 1) is None


def test_parse_preserves_non_dict_entries() -> None:
    details: list[Any] = ["garbage", None, 42, {"publishedfileid": "12345678"}]
    response = FakeResponse(make_payload(details))
    assert make_parser().parse_response(response, 1) == details


# absorb_results


@pytest.mark.asyncio
async def test_absorb_results_without_cache() -> None:
    parser = make_parser()
    mod_details: dict[str, Any] = {}
    entry = {"publishedfileid": "12345678", "result": 1}
    await parser.absorb_results([entry], mod_details, False, 1)
    assert mod_details == {"12345678": entry}


@pytest.mark.asyncio
async def test_absorb_results_skips_entries_without_id() -> None:
    parser = make_parser()
    mod_details: dict[str, Any] = {}
    entries = [{"result": 1}, {"publishedfileid": ""}]
    await parser.absorb_results(entries, mod_details, False, 1)
    assert mod_details == {}


@pytest.mark.asyncio
async def test_absorb_results_skips_non_dict_entries() -> None:
    parser = make_parser()
    mod_details: dict[str, Any] = {}
    entry = {"publishedfileid": "12345678", "result": 1}
    await parser.absorb_results(["garbage", None, 42, entry], mod_details, False, 1)
    assert mod_details == {"12345678": entry}


@pytest.mark.asyncio
async def test_absorb_results_converts_numeric_id_to_string() -> None:
    parser = make_parser()
    mod_details: dict[str, Any] = {}
    entry = {"publishedfileid": 12345678, "result": 1}
    await parser.absorb_results([entry], mod_details, False, 1)
    assert mod_details == {"12345678": entry}


@pytest.mark.asyncio
async def test_absorb_results_empty_list() -> None:
    parser = make_parser()
    mod_details: dict[str, Any] = {}
    await parser.absorb_results([], mod_details, True, 1)
    assert mod_details == {}


@pytest.mark.asyncio
async def test_absorb_results_writes_to_cache() -> None:
    mock_cache = MagicMock(spec=ModsCacheService)
    parser = make_parser(mods_cache_service=cast(ModsCacheService, mock_cache))
    mod_details: dict[str, Any] = {}
    entry = {"publishedfileid": "12345678", "result": 1}
    await parser.absorb_results([entry], mod_details, True, 1)
    assert mod_details == {"12345678": entry}
    mock_cache.set_mod_data.assert_called_once_with("12345678", entry, ttl_seconds=3600)


@pytest.mark.asyncio
async def test_absorb_results_with_cache_disabled_does_not_write() -> None:
    mock_cache = MagicMock(spec=ModsCacheService)
    parser = make_parser(mods_cache_service=cast(ModsCacheService, mock_cache))
    mod_details: dict[str, Any] = {}
    entry = {"publishedfileid": "12345678", "result": 1}
    await parser.absorb_results([entry], mod_details, False, 1)
    mock_cache.set_mod_data.assert_not_called()


@pytest.mark.asyncio
async def test_absorb_results_without_cache_service_does_not_fail() -> None:
    parser = make_parser()
    mod_details: dict[str, Any] = {}
    entry = {"publishedfileid": "12345678", "result": 1}
    await parser.absorb_results([entry], mod_details, True, 1)
    assert mod_details == {"12345678": entry}


@pytest.mark.asyncio
async def test_absorb_results_updates_previous_entry() -> None:
    parser = make_parser()
    mod_details: dict[str, Any] = {"12345678": {"stale": True}}
    entry = {"publishedfileid": "12345678", "result": 1}
    await parser.absorb_results([entry], mod_details, False, 1)
    assert mod_details["12345678"] is entry
