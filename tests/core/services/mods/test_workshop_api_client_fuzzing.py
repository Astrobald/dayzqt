"""Fuzzing tests for WorkshopAPIClient response parsing.

The Steam Web API is an untrusted upstream: malformed payloads (missing keys,
wrong container types, non-dict entries inside ``publishedfiledetails``) must
never crash the launcher. These tests feed malformed payloads through the real
parsing path of ``get_mod_details_async`` and assert graceful degradation
(a dict is returned, no exception raised).

Covers the robustness gap flagged in docs/29_CRITICAL_REMARKS.md §2.1.
"""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.network.async_http_client import RestClient
from core.services.steam.steam_rate_limit_service import SteamRateLimitService
from tests.core.services.mods.workshop_api_fakes import (
    FakePrefs,
    FakeResponse,
    make_workshop_client,
)

# Malformed payloads exercising the publishedfiledetails parsing branch.
# A non-dict entry (str/int/None) inside the list previously raised
# AttributeError on ``.get()``; all cases must now degrade gracefully.
MALFORMED_PAYLOADS: list[Any] = [
    {"response": None},
    {"response": {"publishedfiledetails": None}},
    {"response": {"publishedfiledetails": {"not": "a_list"}}},
    {"response": {"publishedfiledetails": ["garbage"]}},
    {"response": {"publishedfiledetails": [None, 123, True]}},
    {
        "response": {
            "publishedfiledetails": [
                "not_a_dict",
                None,
                42,
                {"publishedfileid": "12345678"},
                {"consumer_app_id": "221100", "result": 1},
            ]
        }
    },
    {"response": "not_a_dict"},
    {"response": [{"unexpected": "list"}]},
    "top_level_string",
    [],
    {},
    {
        "response": {
            "publishedfiledetails": [
                {"publishedfileid": 12345678},
                {"publishedfileid": {}},
                {"publishedfileid": None},
            ]
        }
    },
    {"response": {"publishedfiledetails": [{}] * 500}},
    {"response": {"publishedfiledetails": {"__class__": "evil"}}},
]


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", MALFORMED_PAYLOADS)
async def test_get_mod_details_async_handles_malformed_payload(payload: Any) -> None:
    """Malformed Steam API payloads degrade gracefully (no crash, returns dict)."""
    client = make_workshop_client(
        http_client=MagicMock(), prefs=FakePrefs({"mod_cache_enabled": False})
    )
    with (
        patch.object(
            RestClient,
            "post",
            new_callable=AsyncMock,
            return_value=FakeResponse(payload),
        ),
        patch.object(SteamRateLimitService, "acquire", new_callable=AsyncMock),
    ):
        result = await client.get_mod_details_async(["12345678"])
    assert isinstance(result, dict)
    assert all(isinstance(k, str) for k in result)
