from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any

from monitor.calculator import calculate_opportunity
from monitor.config import AppConfig
from monitor.domain import Quote, StrategySettings, utc_now
from monitor.market_data import IOLWebSocketProvider, SyntheticProvider
from monitor.simulation import PaperTradingEngine
from monitor.storage import Repository
from monitor.tracker import OpportunityTracker


class MonitorEngine:
    def __init__(self, config: AppConfig, repository: Repository):
        self.config = config
        self.repository = repository
        self.tracker = OpportunityTracker(repository)
        self.simulator = PaperTradingEngine(repository)
        self.quotes: dict[str, dict[str, Quote]] = {}
        self.stop_event = asyncio.Event()
        self.restart_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._pending: set[asyncio.Task[Any]] = set()
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._runtime_username = ""
        self._runtime_password = ""

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self.stop_event.clear()
            self.restart_event.clear()
            self._task = asyncio.create_task(self._run(), name="byma-monitor-engine")

    async def stop(self) -> None:
        self.stop_event.set()
        self.restart_event.set()
        if self._task:
            await asyncio.gather(self._task, return_exceptions=True)
        for task in list(self._pending):
            task.cancel()
        await asyncio.gather(*self._pending, return_exceptions=True)
        self.tracker.close_all("ENGINE_STOPPED")
        self.repository.update_engine_status(state="STOPPED", detail="Motor detenido")

    def set_iol_credentials(self, username: str, password: str) -> None:
        self._runtime_username = username.strip()
        self._runtime_password = password
        self.restart_event.set()

    def clear_iol_credentials(self) -> None:
        self._runtime_username = ""
        self._runtime_password = ""
        self.restart_event.set()

    def credentials_available(self) -> bool:
        return bool(
            (self._runtime_username and self._runtime_password)
            or (self.config.iol_username and self.config.iol_password)
        )

    def request_restart(self) -> None:
        self.restart_event.set()

    async def _run(self) -> None:
        while not self.stop_event.is_set():
            self.restart_event.clear()
            settings = self.repository.get_settings()
            items = self.repository.monitored_items()
            self.repository.update_engine_status(
                state="STARTING",
                detail="Preparando proveedor de market data",
                source=settings.data_source,
                monitored_count=len(items),
            )
            try:
                if settings.data_source == "iol":
                    provider = IOLWebSocketProvider(
                        self.config, self._runtime_username, self._runtime_password
                    )
                    await provider.stream(
                        items,
                        self.on_quote,
                        self.on_status,
                        self.stop_event,
                        self.restart_event,
                    )
                else:
                    await SyntheticProvider().stream(
                        items,
                        self.on_quote,
                        self.on_status,
                        self.stop_event,
                        self.restart_event,
                        self.config.engine_poll_seconds,
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await self.on_status("ERROR", f"{type(exc).__name__}: {exc}")
                try:
                    await asyncio.wait_for(self.stop_event.wait(), timeout=5)
                except asyncio.TimeoutError:
                    pass

    async def on_status(self, state: str, detail: str) -> None:
        settings = self.repository.get_settings()
        self.repository.update_engine_status(
            state=state,
            detail=detail[:500],
            source=settings.data_source,
            monitored_count=len(self.repository.monitored_items()),
            last_update=utc_now().isoformat() if state in {"CONNECTED", "SYNTHETIC"} else None,
        )
        await self.publish({"type": "status", "state": state, "detail": detail})

    async def on_quote(self, quote: Quote) -> None:
        accepted = self.repository.store_quote(quote)
        if not accepted:
            return
        self.quotes.setdefault(quote.ticker, {})[quote.settlement] = quote
        self.repository.update_engine_status(last_update=quote.timestamp.isoformat())
        pair = self.quotes[quote.ticker]
        if "T0" not in pair or "T1" not in pair:
            return
        settings = self.repository.get_settings()
        calc = calculate_opportunity(pair["T0"], pair["T1"], settings, now=utc_now())
        result = self.tracker.evaluate(calc, pair["T0"], pair["T1"])
        if result.opened and result.opportunity_id:
            for scenario in self.repository.scenarios():
                if not scenario["enabled"]:
                    continue
                task = asyncio.create_task(
                    self._execute_after_latency(
                        result.opportunity_id, scenario, quote.ticker, int(scenario["latency_ms"])
                    )
                )
                self._pending.add(task)
                task.add_done_callback(self._pending.discard)
        await self.publish(
            {
                "type": "quote",
                "ticker": quote.ticker,
                "settlement": quote.settlement,
                "opportunity": calc.as_json(),
            }
        )

    async def _execute_after_latency(
        self,
        opportunity_id: str,
        scenario: dict[str, Any],
        ticker: str,
        latency_ms: int,
    ) -> None:
        await asyncio.sleep(max(0, latency_ms) / 1000)
        pair = self.quotes.get(ticker, {})
        if "T0" not in pair or "T1" not in pair:
            return
        self.simulator.execute(
            opportunity_id,
            scenario,
            pair["T0"],
            pair["T1"],
            self.repository.get_settings(),
        )
        self.simulator.process_settlements()
        await self.publish({"type": "trade", "ticker": ticker})

    def screener(self) -> list[dict[str, Any]]:
        settings = self.repository.get_settings()
        now = utc_now()
        rows: list[dict[str, Any]] = []
        for item in self.repository.monitored_items():
            ticker = str(item["ticker"])
            pair = self.quotes.get(ticker, {})
            if "T0" not in pair or "T1" not in pair:
                rows.append(
                    {
                        "ticker": ticker,
                        "valid": False,
                        "profitable": False,
                        "reason": "WAITING_FOR_BOTH_TERMS",
                        "source": settings.data_source,
                        "synthetic": settings.data_source != "iol",
                    }
                )
                continue
            calc = calculate_opportunity(pair["T0"], pair["T1"], settings, now=now)
            row = calc.as_json()
            row["quote_ci_timestamp"] = pair["T0"].timestamp.isoformat()
            row["quote_t1_timestamp"] = pair["T1"].timestamp.isoformat()
            rows.append(row)
        return sorted(rows, key=lambda row: Decimal(str(row.get("net_return_pct", "-999"))), reverse=True)

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=20)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(queue)

    async def publish(self, message: dict[str, Any]) -> None:
        for queue in list(self._subscribers):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(message)
            except asyncio.QueueFull:
                pass
