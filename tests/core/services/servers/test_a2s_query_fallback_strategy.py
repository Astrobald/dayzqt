"""Unit tests for QueryFallbackStrategy."""

from collections.abc import Callable, Coroutine
from typing import Any

import pytest

from core.services.servers.a2s_query_fallback_strategy import (
    CallbackPair,
    QueryFallbackStrategy,
)


class FakeApiService:
    """Mod list API double with configurable answers and failures."""

    def __init__(
        self,
        battlemetrics: list[str] | None = None,
        dzsa: list[str] | None = None,
        battlemetrics_enabled: bool = True,
        dzsa_enabled: bool = True,
        battlemetrics_error: Exception | None = None,
        dzsa_error: Exception | None = None,
    ) -> None:
        self.battlemetrics = battlemetrics
        self.dzsa = dzsa
        self.battlemetrics_enabled = battlemetrics_enabled
        self.dzsa_enabled = dzsa_enabled
        self.battlemetrics_error = battlemetrics_error
        self.dzsa_error = dzsa_error
        self.battlemetrics_calls: list[dict[str, Any]] = []
        self.dzsa_calls: list[tuple[str, int]] = []

    def query_battlemetrics(
        self,
        ip: str,
        port: int,
        server_name: str | None = None,
        battlemetrics_id: str | None = None,
    ) -> list[str] | None:
        """Record the call and answer with the configured mod ids."""
        self.battlemetrics_calls.append(
            {
                "ip": ip,
                "port": port,
                "server_name": server_name,
                "battlemetrics_id": battlemetrics_id,
            }
        )
        if self.battlemetrics_error is not None:
            raise self.battlemetrics_error
        return self.battlemetrics

    def query_dzsa(self, ip: str, port: int) -> list[str] | None:
        """Record the call and answer with the configured mod ids."""
        self.dzsa_calls.append((ip, port))
        if self.dzsa_error is not None:
            raise self.dzsa_error
        return self.dzsa


class CallbackSlot:
    """Mutable callback pair mimicking the owning async service."""

    def __init__(self, pair: CallbackPair = (None, None)) -> None:
        self.pair = pair
        self.restored: list[CallbackPair] = []

    def get(self) -> CallbackPair:
        """Return the current callback pair."""
        return self.pair

    def restore(self, status: Callable[[str], None] | None, progress: Any) -> None:
        """Install the given callbacks and remember them."""
        self.pair = (status, progress)
        self.restored.append(self.pair)


class FakeRetryRunner:
    """Retry loop double that clears callbacks like the async service does."""

    def __init__(
        self,
        slot: CallbackSlot,
        result: object = None,
        error: Exception | None = None,
    ) -> None:
        self.slot = slot
        self.result = result
        self.error = error
        self.calls: list[dict[str, Any]] = []

    async def run_with_retry(
        self,
        coro_factory: Callable[[], Coroutine[Any, Any, Any]],
        timeout: float | None = None,
        max_retries: int | None = None,
        jitter: bool = True,
        quiet: bool = False,
    ) -> Any:
        """Clear the callbacks in a finally block, then answer or raise."""
        self.calls.append(
            {
                "coro": coro_factory,
                "timeout": timeout,
                "max_retries": max_retries,
                "quiet": quiet,
            }
        )
        try:
            if self.error is not None:
                raise self.error
            return self.result
        finally:
            self.slot.pair = (None, None)


def make_strategy(api_service: FakeApiService | None = None) -> QueryFallbackStrategy:
    """Build a strategy wired to a fake API service and retry runner."""
    service = api_service if api_service is not None else FakeApiService()
    slot = CallbackSlot()
    return QueryFallbackStrategy(
        api_service=lambda: service,
        retry_runner=FakeRetryRunner(slot),
        get_callbacks=slot.get,
        restore_callbacks=slot.restore,
    )


class TestQueryFallbackStrategyApiFallback:
    """API fallback chain: BattleMetrics first, DZSA as last resort."""

    @pytest.mark.asyncio
    async def test_returns_mods_when_battlemetrics_answers(self) -> None:
        api = FakeApiService(battlemetrics=["333"])
        strategy = make_strategy(api)
        mods = await strategy.try_api_fallback(
            "1.2.3.4", 2302, 27015, server_name="srv", battlemetrics_id="42"
        )
        assert mods is not None
        assert [mod.workshop_id for mod in mods] == [333]
        assert api.battlemetrics_calls == [
            {
                "ip": "1.2.3.4",
                "port": 2302,
                "server_name": "srv",
                "battlemetrics_id": "42",
            }
        ]
        assert api.dzsa_calls == []

    @pytest.mark.asyncio
    async def test_falls_back_to_dzsa_when_battlemetrics_returns_nothing(
        self,
    ) -> None:
        api = FakeApiService(battlemetrics=None, dzsa=["444"])
        strategy = make_strategy(api)
        mods = await strategy.try_api_fallback("1.2.3.4", 2302, 27015)
        assert mods is not None
        assert [mod.workshop_id for mod in mods] == [444]
        assert api.dzsa_calls == [("1.2.3.4", 2302)]

    @pytest.mark.asyncio
    async def test_falls_back_to_dzsa_when_battlemetrics_raises(self) -> None:
        api = FakeApiService(
            battlemetrics_error=OSError("bm down"),
            dzsa=["444"],
        )
        strategy = make_strategy(api)
        mods = await strategy.try_api_fallback("1.2.3.4", 2302, 27015)
        assert mods is not None
        assert [mod.workshop_id for mod in mods] == [444]

    @pytest.mark.asyncio
    async def test_returns_none_without_api_service(self) -> None:
        slot = CallbackSlot()
        strategy = QueryFallbackStrategy(
            api_service=lambda: None,
            retry_runner=FakeRetryRunner(slot),
            get_callbacks=slot.get,
            restore_callbacks=slot.restore,
        )
        assert await strategy.try_api_fallback("1.2.3.4", 2302, 27015) is None

    @pytest.mark.asyncio
    async def test_returns_none_when_both_apis_disabled(self) -> None:
        api = FakeApiService(
            battlemetrics_enabled=False,
            dzsa_enabled=False,
        )
        strategy = make_strategy(api)
        assert await strategy.try_api_fallback("1.2.3.4", 2302, 27015) is None
        assert api.battlemetrics_calls == []
        assert api.dzsa_calls == []

    @pytest.mark.asyncio
    async def test_returns_none_when_every_api_fails(self) -> None:
        api = FakeApiService(
            battlemetrics_error=OSError("bm"),
            dzsa_error=RuntimeError("dzsa"),
        )
        strategy = make_strategy(api)
        assert await strategy.try_api_fallback("1.2.3.4", 2302, 27015) is None

    @pytest.mark.asyncio
    async def test_returns_none_when_apis_return_no_mods(self) -> None:
        api = FakeApiService(battlemetrics=None, dzsa=None)
        strategy = make_strategy(api)
        assert await strategy.try_api_fallback("1.2.3.4", 2302, 27015) is None

    @pytest.mark.asyncio
    async def test_non_numeric_mod_ids_are_dropped(self) -> None:
        api = FakeApiService(battlemetrics=["111", "abc"])
        strategy = make_strategy(api)
        mods = await strategy.try_api_fallback("1.2.3.4", 2302, 27015)
        assert mods is not None
        assert [mod.workshop_id for mod in mods] == [111]


class TestQueryFallbackStrategyRetryCallbacks:
    """Callback restoration around the retried operation."""

    @pytest.mark.asyncio
    async def test_returns_retry_result_and_forwards_arguments(self) -> None:
        slot = CallbackSlot()
        runner = FakeRetryRunner(slot, result={"rules": "ok"})
        strategy = QueryFallbackStrategy(
            api_service=lambda: None,
            retry_runner=runner,
            get_callbacks=slot.get,
            restore_callbacks=slot.restore,
        )

        async def factory() -> dict[str, str]:
            return {"rules": "ok"}

        result = await strategy.run_with_retry_preserving_callbacks(
            factory, timeout=3.0, max_retries=2, quiet=True
        )

        assert result == {"rules": "ok"}
        assert len(runner.calls) == 1
        assert runner.calls[0]["coro"] is factory
        assert runner.calls[0]["timeout"] == 3.0
        assert runner.calls[0]["max_retries"] == 2
        assert runner.calls[0]["quiet"] is True
        assert slot.restored == [(None, None)]

    @pytest.mark.asyncio
    async def test_callbacks_restored_after_success(self) -> None:
        original: CallbackPair = (lambda _msg: None, lambda _msg, _pct: None)
        slot = CallbackSlot(original)
        runner = FakeRetryRunner(slot, result="done")
        strategy = QueryFallbackStrategy(
            api_service=lambda: None,
            retry_runner=runner,
            get_callbacks=slot.get,
            restore_callbacks=slot.restore,
        )

        async def factory() -> str:
            return "done"

        assert (
            await strategy.run_with_retry_preserving_callbacks(
                factory, timeout=1.0, max_retries=0
            )
            == "done"
        )
        assert slot.pair == original
        assert slot.restored == [original]

    @pytest.mark.asyncio
    async def test_callbacks_restored_when_retry_raises(self) -> None:
        original: CallbackPair = (lambda _msg: None, lambda _msg, _pct: None)
        slot = CallbackSlot(original)
        runner = FakeRetryRunner(slot, error=ValueError("boom"))
        strategy = QueryFallbackStrategy(
            api_service=lambda: None,
            retry_runner=runner,
            get_callbacks=slot.get,
            restore_callbacks=slot.restore,
        )

        async def factory() -> str:
            return "never"

        with pytest.raises(ValueError, match="boom"):
            await strategy.run_with_retry_preserving_callbacks(
                factory, timeout=1.0, max_retries=0
            )
        assert slot.pair == original
        assert slot.restored == [original]
