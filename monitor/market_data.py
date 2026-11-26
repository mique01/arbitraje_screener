from __future__ import annotations

import asyncio
import hashlib
import json
import math
import random
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Awaitable, Callable

import requests
import websockets

from monitor.config import AppConfig
from monitor.domain import Quote, decimal, utc_now


QuoteCallback = Callable[[Quote], Awaitable[None]]
StatusCallback = Callable[[str, str], Awaitable[None]]


@dataclass(slots=True)
class TokenState:
    access_token: str = ""
    refresh_token: str = ""
    expires_at: datetime | None = None

    def usable(self) -> bool:
        return bool(
            self.access_token
            and self.expires_at
            and utc_now() < self.expires_at - timedelta(seconds=45)
        )


class IOLTokenClient:
    """OAuth client for the documented IOL Inversiones token endpoint."""

    def __init__(self, config: AppConfig, username: str = "", password: str = ""):
        self.config = config
        self.username = username or config.iol_username
        self.password = password or config.iol_password
        self.state = TokenState()
        self._lock = threading.Lock()

    def access_token(self, force_refresh: bool = False) -> str:
        with self._lock:
            if not force_refresh and self.state.usable():
                return self.state.access_token
            if self.state.refresh_token:
                try:
                    return self._request_token(
                        {"grant_type": "refresh_token", "refresh_token": self.state.refresh_token}
                    )
                except requests.RequestException:
                    self.state = TokenState()
            if not self.username or not self.password:
                raise RuntimeError("Ingresá usuario y contraseña de IOL")
            return self._request_token(
                {
                    "grant_type": "password",
                    "username": self.username,
                    "password": self.password,
                }
            )

    def _request_token(self, payload: dict[str, str]) -> str:
        response = requests.post(
            f"{self.config.iol_base_url}/auth/token",
            json=payload,
            timeout=self.config.iol_request_timeout_seconds,
        )
        response.raise_for_status()
        envelope = response.json()
        data = envelope.get("data") or {}
        token = str(data.get("access_token") or "")
        if not token:
            raise RuntimeError("IOL no devolvió access_token")
        expires_in = int(data.get("expires_in") or 900)
        self.state = TokenState(
            access_token=token,
            refresh_token=str(data.get("refresh_token") or self.state.refresh_token),
            expires_at=utc_now() + timedelta(seconds=max(60, expires_in)),
        )
        return token


def parse_iol_quote_message(
    message: dict[str, Any],
    metadata: dict[str, dict[str, Any]],
) -> Quote | None:
    if message.get("type") != "Q" or not isinstance(message.get("msg"), dict):
        return None
    payload = message["msg"]
    ticker = str(payload.get("S") or "").upper()
    settlement = str(payload.get("T") or "").upper()
    if not ticker or settlement not in {"T0", "T1"}:
        return None
    levels = payload.get("V") if isinstance(payload.get("V"), list) else []
    bids = [level for level in levels if str(level.get("T", "")).upper() == "BID"]
    offers = [level for level in levels if str(level.get("T", "")).upper() == "OFFER"]
    best_bid = max(bids, key=lambda level: decimal(level.get("P")), default={})
    best_offer = min(offers, key=lambda level: decimal(level.get("P")), default={})
    timestamp_raw = str(payload.get("D") or "")
    inferred = False
    try:
        timestamp = datetime.fromisoformat(timestamp_raw.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        timestamp = utc_now()
        inferred = True
    item = metadata.get(ticker, {})
    sequence_material = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    sequence = hashlib.sha256(sequence_material.encode("utf-8")).hexdigest()[:20]
    return Quote(
        ticker=ticker,
        settlement=settlement,
        bid=decimal(best_bid.get("P")),
        bid_size=decimal(best_bid.get("X")),
        ask=decimal(best_offer.get("P")),
        ask_size=decimal(best_offer.get("X")),
        timestamp=timestamp,
        currency=str(item.get("currency", "ARS")),
        instrument_type=str(item.get("instrument_type", "UNKNOWN")),
        price_factor=decimal(item.get("price_factor"), "1"),
        lot_size=decimal(item.get("lot_size"), "1"),
        source="iol_websocket",
        synthetic=False,
        sequence=sequence,
        timestamp_inferred=inferred,
    )


class IOLWebSocketProvider:
    def __init__(self, config: AppConfig, username: str = "", password: str = ""):
        self.config = config
        self.tokens = IOLTokenClient(config, username, password)

    async def stream(
        self,
        items: list[dict[str, Any]],
        on_quote: QuoteCallback,
        on_status: StatusCallback,
        stop_event: asyncio.Event,
        restart_event: asyncio.Event,
    ) -> None:
        if not items:
            await on_status("IDLE", "No hay instrumentos en watchlists activas")
            await _wait_for_event(stop_event, restart_event)
            return
        chunks = [items[index : index + self.config.max_iol_tickers] for index in range(0, len(items), self.config.max_iol_tickers)]
        await on_status("CONNECTING", f"Abriendo {len(chunks)} conexión(es) IOL")
        tasks = [
            asyncio.create_task(
                self._stream_chunk(chunk, on_quote, on_status, stop_event, restart_event, number)
            )
            for number, chunk in enumerate(chunks, start=1)
        ]
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _stream_chunk(
        self,
        items: list[dict[str, Any]],
        on_quote: QuoteCallback,
        on_status: StatusCallback,
        stop_event: asyncio.Event,
        restart_event: asyncio.Event,
        connection_number: int,
    ) -> None:
        metadata = {str(item["ticker"]).upper(): item for item in items}
        subscriptions = [
            f"{ticker}|BCBA|{term}"
            for ticker in metadata
            for term in ("T0", "T1")
        ]
        backoff = 1.0
        while not stop_event.is_set() and not restart_event.is_set():
            try:
                token = await asyncio.to_thread(self.tokens.access_token)
                async with websockets.connect(
                    self.config.iol_ws_url,
                    ping_interval=None,
                    close_timeout=5,
                    max_size=2_000_000,
                ) as websocket:
                    await websocket.send(json.dumps({"action": "auth_token", "token": token}))
                    heartbeat = asyncio.create_task(self._heartbeat(websocket, stop_event))
                    reconnect_at = asyncio.get_running_loop().time() + 13 * 60
                    subscribed = False
                    backoff = 1.0
                    try:
                        while not stop_event.is_set() and not restart_event.is_set():
                            if asyncio.get_running_loop().time() >= reconnect_at:
                                break
                            raw = await asyncio.wait_for(websocket.recv(), timeout=20)
                            data = json.loads(raw)
                            if data.get("type") == "Success" and data.get("msg") == "Connected":
                                await websocket.send(
                                    json.dumps(
                                        {
                                            "action": "subscribe",
                                            "trades": [],
                                            "quotes": subscriptions,
                                            "order_book": [],
                                        }
                                    )
                                )
                                subscribed = True
                                await on_status(
                                    "CONNECTED",
                                    f"IOL WebSocket conectado · canal {connection_number} · {len(subscriptions)} títulos/plazos",
                                )
                                continue
                            if data.get("type") == "Error":
                                code = int(data.get("code") or 0)
                                detail = str(data.get("msg") or "Error WebSocket")
                                if code in {401, 403}:
                                    await asyncio.to_thread(self.tokens.access_token, True)
                                    raise RuntimeError(f"IOL {code}: {detail}")
                                await on_status("DEGRADED", f"IOL {code}: {detail}")
                                continue
                            quote = parse_iol_quote_message(data, metadata)
                            if quote is not None:
                                await on_quote(quote)
                    finally:
                        heartbeat.cancel()
                        await asyncio.gather(heartbeat, return_exceptions=True)
                        if subscribed:
                            try:
                                await websocket.send(json.dumps({"action": "unsubscribe_all"}))
                            except Exception:
                                pass
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await on_status("RECONNECTING", f"IOL desconectado: {type(exc).__name__}. Reintento en {backoff:.0f}s")
                try:
                    await asyncio.wait_for(_wait_for_event(stop_event, restart_event), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2, 60.0)

    @staticmethod
    async def _heartbeat(websocket: Any, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            await asyncio.sleep(15)
            await websocket.send(json.dumps({"action": "ping"}))


class SyntheticProvider:
    """Deterministic, clearly-labelled market feed for safe end-to-end tests."""

    def __init__(self):
        self.tick = 0
        self.random = random.Random(20261126)

    async def stream(
        self,
        items: list[dict[str, Any]],
        on_quote: QuoteCallback,
        on_status: StatusCallback,
        stop_event: asyncio.Event,
        restart_event: asyncio.Event,
        interval: float,
    ) -> None:
        await on_status("SYNTHETIC", "Proveedor sintético activo · los resultados no son mercado real")
        while not stop_event.is_set() and not restart_event.is_set():
            self.tick += 1
            timestamp = utc_now()
            for index, item in enumerate(items):
                ticker = str(item["ticker"]).upper()
                base = Decimal(str(1000 + index * 175))
                wave = Decimal(str(math.sin((self.tick + index) / 4) * 4))
                ci_bid = base + wave + Decimal("3.5")
                # Periodically remove the edge so opportunity episodes close.
                edge = Decimal("7.0") if (self.tick + index) % 13 < 8 else Decimal("0.5")
                t1_ask = ci_bid - edge
                size = Decimal(str(500 + ((self.tick * 37 + index * 113) % 800)))
                for settlement, bid, ask in (
                    ("T0", ci_bid, ci_bid + Decimal("1.5")),
                    ("T1", t1_ask - Decimal("1.5"), t1_ask),
                ):
                    sequence = f"synthetic-{self.tick}-{ticker}-{settlement}"
                    await on_quote(
                        Quote(
                            ticker=ticker,
                            settlement=settlement,
                            bid=bid.quantize(Decimal("0.01")),
                            bid_size=size,
                            ask=ask.quantize(Decimal("0.01")),
                            ask_size=(size * Decimal("0.85")).quantize(Decimal("1")),
                            timestamp=timestamp,
                            currency=str(item.get("currency", "ARS")),
                            instrument_type=str(item.get("instrument_type", "UNKNOWN")),
                            price_factor=decimal(item.get("price_factor"), "1"),
                            lot_size=decimal(item.get("lot_size"), "1"),
                            source="synthetic",
                            synthetic=True,
                            sequence=sequence,
                        )
                    )
            try:
                await asyncio.wait_for(_wait_for_event(stop_event, restart_event), timeout=interval)
            except asyncio.TimeoutError:
                pass


async def _wait_for_event(*events: asyncio.Event) -> None:
    tasks = [asyncio.create_task(event.wait()) for event in events]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
