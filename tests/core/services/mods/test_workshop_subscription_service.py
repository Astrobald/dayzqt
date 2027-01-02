"""Unit tests for WorkshopSubscriptionService (pure logic, no network)."""

import asyncio
from typing import Any, cast

import pytest

from core.services.mods.workshop_subscription_service import (
    SUBSCRIPTION_DELAY,
    WorkshopSubscriptionService,
)
from core.services.network.async_http_client import RestClient

API_KEY = "test-key"
APP_ID = "221100"


class FakeResponse:
    """Minimal stand-in for an HTTP response object."""

    def __init__(self, status_code: int = 200) -> None:
        self.status_code = status_code


class FakeRestClient:
    """Stand-in for RestClient recording posted endpoint and payload."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.responses: list[FakeResponse | Exception] = []

    async def post(self, endpoint: str, *, data: dict[str, Any]) -> FakeResponse:
        self.calls.append((endpoint, data))
        if self.responses:
            outcome = self.responses.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        return FakeResponse(200)


class Recorder:
    """Collects asynchronous side effects triggered by the service."""

    def __init__(self) -> None:
        self.delays: list[float] = []
        self.rate_limits: list[str] = []
        self.rate_limit_error: Exception | None = None

    async def sleep(self, delay: float) -> None:
        self.delays.append(delay)

    async def acquire_rate_limit(self, action: str) -> None:
        self.rate_limits.append(action)
        if self.rate_limit_error is not None:
            raise self.rate_limit_error


def is_valid_mod_id(mod_id: str) -> bool:
    return mod_id.isdigit() and 8 <= len(mod_id) <= 12


def make_service(
    *,
    client: FakeRestClient | None = None,
    api_key: str | None = API_KEY,
    steam_api_missing: bool = False,
    recorder: Recorder | None = None,
) -> tuple[WorkshopSubscriptionService, FakeRestClient, Recorder]:
    fake_client = client if client is not None else FakeRestClient()
    rec = recorder if recorder is not None else Recorder()
    api: RestClient | None = (
        None if steam_api_missing else cast(RestClient, fake_client)
    )
    service = WorkshopSubscriptionService(
        api_key=lambda: api_key,
        app_id=APP_ID,
        steam_api=lambda: api,
        api_semaphore=asyncio.Semaphore(10),
        acquire_rate_limit=rec.acquire_rate_limit,
        is_valid_mod_id=is_valid_mod_id,
        sleep=rec.sleep,
    )
    return service, fake_client, rec


# subscribe_mods


@pytest.mark.asyncio
async def test_subscribe_success_groups_report() -> None:
    service, _client, recorder = make_service()

    report = await service.subscribe_mods(["1559212036", "1565871491"])

    assert report == {
        "subscribed": ["1559212036", "1565871491"],
        "failed": {},
        "skipped": [],
        "total": 2,
    }
    assert recorder.delays == [SUBSCRIPTION_DELAY, SUBSCRIPTION_DELAY]


@pytest.mark.asyncio
async def test_subscribe_posts_expected_endpoint_and_payload() -> None:
    service, client, _ = make_service()

    await service.subscribe_mods(["1559212036"])

    endpoint, data = client.calls[0]
    assert endpoint == "IPublishedFileService/Subscribe/v1/"
    assert data == {
        "key": API_KEY,
        "publishedfileid": "1559212036",
        "appid": APP_ID,
    }


@pytest.mark.asyncio
async def test_subscribe_skips_invalid_mod_ids() -> None:
    service, client, recorder = make_service()

    report = await service.subscribe_mods(["abc", "2222222222", "123"])

    assert report["skipped"] == ["abc", "123"]
    assert report["subscribed"] == ["2222222222"]
    assert [data["publishedfileid"] for _, data in client.calls] == ["2222222222"]
    assert recorder.rate_limits == ["Subscribe"]


@pytest.mark.asyncio
async def test_subscribe_without_api_key_skips_everything() -> None:
    service, client, recorder = make_service(api_key=None)

    report = await service.subscribe_mods(["1111111111", "2222222222"])

    assert report == {
        "subscribed": [],
        "failed": {},
        "skipped": ["1111111111", "2222222222"],
        "total": 2,
    }
    assert client.calls == []
    assert recorder.rate_limits == []


@pytest.mark.asyncio
async def test_subscribe_empty_api_key_skips() -> None:
    service, client, _ = make_service(api_key="")

    report = await service.subscribe_mods(["1111111111"])

    assert report["skipped"] == ["1111111111"]
    assert client.calls == []


@pytest.mark.asyncio
async def test_subscribe_records_http_error_and_continues() -> None:
    client = FakeRestClient()
    client.responses = [FakeResponse(500), FakeResponse(200)]
    service, client, recorder = make_service(client=client)

    report = await service.subscribe_mods(["1111111111", "2222222222"])

    assert report["subscribed"] == ["2222222222"]
    assert report["failed"] == {"1111111111": "HTTP 500"}
    assert recorder.delays == [SUBSCRIPTION_DELAY]


@pytest.mark.asyncio
async def test_subscribe_records_connection_error() -> None:
    client = FakeRestClient()
    client.responses = [ConnectionError("network down")]
    service, _, _ = make_service(client=client)

    report = await service.subscribe_mods(["1111111111"])

    assert report["subscribed"] == []
    assert report["failed"] == {"1111111111": "network down"}


@pytest.mark.asyncio
async def test_subscribe_records_rate_limit_failure() -> None:
    recorder = Recorder()
    recorder.rate_limit_error = OSError("rate limit down")
    service, client, _ = make_service(recorder=recorder)

    report = await service.subscribe_mods(["1111111111"])

    assert report["failed"] == {"1111111111": "rate limit down"}
    assert client.calls == []


@pytest.mark.asyncio
async def test_subscribe_without_steam_api_records_failure() -> None:
    service, _, _ = make_service(steam_api_missing=True)

    report = await service.subscribe_mods(["1111111111"])

    assert report["failed"] == {"1111111111": "Steam API client not available"}
    assert report["subscribed"] == []


@pytest.mark.asyncio
async def test_subscribe_reports_progress_for_valid_ids() -> None:
    service, _, _ = make_service()
    progress: list[tuple[int, int]] = []

    await service.subscribe_mods(
        ["abc", "1111111111", "2222222222"],
        progress_callback=lambda done, total: progress.append((done, total)),
    )

    assert progress == [(1, 2), (2, 2)]


@pytest.mark.asyncio
async def test_subscribe_converts_numeric_ids_to_strings() -> None:
    service, client, _ = make_service()

    report = await service.subscribe_mods(cast(list[str], [1559212036]))

    assert report["subscribed"] == ["1559212036"]
    assert client.calls[0][1]["publishedfileid"] == "1559212036"


# unsubscribe_mods


@pytest.mark.asyncio
async def test_unsubscribe_success_payload_content() -> None:
    service, client, recorder = make_service()

    report = await service.unsubscribe_mods(["1559212036", "1565871491"])

    assert report == {
        "unsubscribed": ["1559212036", "1565871491"],
        "failed": {},
        "skipped": [],
        "total": 2,
    }
    assert [endpoint for endpoint, _ in client.calls] == [
        "IPublishedFileService/Unsubscribe/v1/",
        "IPublishedFileService/Unsubscribe/v1/",
    ]
    assert client.calls[0][1] == {
        "key": API_KEY,
        "publishedfileid": "1559212036",
        "appid": APP_ID,
    }
    assert recorder.rate_limits == ["Unsubscribe", "Unsubscribe"]


@pytest.mark.asyncio
async def test_unsubscribe_records_http_error() -> None:
    client = FakeRestClient()
    client.responses = [FakeResponse(403)]
    service, _, _ = make_service(client=client)

    report = await service.unsubscribe_mods(["1111111111"])

    assert report["unsubscribed"] == []
    assert report["failed"] == {"1111111111": "HTTP 403"}


@pytest.mark.asyncio
async def test_unsubscribe_without_api_key_skips() -> None:
    service, client, _ = make_service(api_key=None)

    report = await service.unsubscribe_mods(["1111111111"])

    assert report["unsubscribed"] == []
    assert report["skipped"] == ["1111111111"]
    assert client.calls == []


@pytest.mark.asyncio
async def test_unsubscribe_reports_progress() -> None:
    service, _, _ = make_service()
    progress: list[tuple[int, int]] = []

    await service.unsubscribe_mods(
        ["1111111111", "2222222222"],
        progress_callback=lambda done, total: progress.append((done, total)),
    )

    assert progress == [(1, 2), (2, 2)]


# update_subscriptions


@pytest.mark.asyncio
async def test_update_subscriptions_uses_custom_report_key() -> None:
    service, client, _ = make_service()

    report = await service.update_subscriptions(
        ["1111111111"],
        endpoint="IPublishedFileService/Custom/v1/",
        action="Custom",
        action_lower="custom",
        success_message="Custom on mod {}",
        error_verb="custom on",
        report_key="custom",
        progress_callback=None,
    )

    assert report["custom"] == ["1111111111"]
    assert report["failed"] == {}
    assert report["skipped"] == []
    assert report["total"] == 1
    assert client.calls[0][0] == "IPublishedFileService/Custom/v1/"


@pytest.mark.asyncio
async def test_update_subscriptions_empty_ids_still_requires_api_key() -> None:
    service, client, _ = make_service(api_key=None)

    report = await service.update_subscriptions(
        [],
        endpoint="IPublishedFileService/Subscribe/v1/",
        action="Subscribe",
        action_lower="subscribe",
        success_message="Subscribed to mod {}",
        error_verb="subscribe to",
        report_key="subscribed",
        progress_callback=None,
    )

    assert report == {
        "subscribed": [],
        "failed": {},
        "skipped": [],
        "total": 0,
    }
    assert client.calls == []


@pytest.mark.asyncio
async def test_update_subscriptions_empty_ids_with_key() -> None:
    service, client, recorder = make_service()

    report = await service.update_subscriptions(
        [],
        endpoint="IPublishedFileService/Subscribe/v1/",
        action="Subscribe",
        action_lower="subscribe",
        success_message="Subscribed to mod {}",
        error_verb="subscribe to",
        report_key="subscribed",
        progress_callback=None,
    )

    assert report["subscribed"] == []
    assert report["total"] == 0
    assert client.calls == []
    assert recorder.rate_limits == []
