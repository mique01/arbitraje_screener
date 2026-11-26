from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any


ZERO = Decimal("0")
ONE_HUNDRED = Decimal("100")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def decimal(value: Any, default: str = "0") -> Decimal:
    if value is None or value == "":
        return Decimal(default)
    return Decimal(str(value))


@dataclass(frozen=True, slots=True)
class Quote:
    ticker: str
    settlement: str
    bid: Decimal
    bid_size: Decimal
    ask: Decimal
    ask_size: Decimal
    timestamp: datetime
    currency: str = "ARS"
    instrument_type: str = "UNKNOWN"
    price_factor: Decimal = Decimal("1")
    lot_size: Decimal = Decimal("1")
    source: str = "synthetic"
    synthetic: bool = True
    sequence: str = ""
    timestamp_inferred: bool = False

    def as_json(self) -> dict[str, Any]:
        result = asdict(self)
        for key in ("bid", "bid_size", "ask", "ask_size", "price_factor", "lot_size"):
            result[key] = str(result[key])
        result["timestamp"] = self.timestamp.isoformat()
        return result


@dataclass(frozen=True, slots=True)
class StrategySettings:
    buy_commission_rate: Decimal = Decimal("0.001")
    sell_commission_rate: Decimal = Decimal("0.001")
    effective_fee_mode: bool = True
    vat_rate: Decimal = Decimal("0.21")
    market_rights_rate: Decimal = Decimal("0")
    other_variable_rate: Decimal = Decimal("0")
    fixed_cost: Decimal = Decimal("0")
    minimum_commission: Decimal = Decimal("0")
    capital: Decimal = Decimal("1000000")
    max_trade_amount: Decimal = Decimal("250000")
    min_net_return_pct: Decimal = Decimal("0.05")
    min_profit_ars: Decimal = Decimal("100")
    max_quote_age_seconds: Decimal = Decimal("20")
    max_timestamp_gap_seconds: Decimal = Decimal("5")
    latency_ms: int = 500
    slippage_bps: Decimal = Decimal("0")
    visible_liquidity_pct: Decimal = Decimal("50")
    monitor_start: str = "11:00"
    monitor_end: str = "17:00"
    data_source: str = "synthetic"
    iol_poll_seconds: int = 60

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "StrategySettings":
        fields = cls()
        return cls(
            buy_commission_rate=decimal(payload.get("buy_commission_rate"), str(fields.buy_commission_rate)),
            sell_commission_rate=decimal(payload.get("sell_commission_rate"), str(fields.sell_commission_rate)),
            effective_fee_mode=bool(payload.get("effective_fee_mode", fields.effective_fee_mode)),
            vat_rate=decimal(payload.get("vat_rate"), str(fields.vat_rate)),
            market_rights_rate=decimal(payload.get("market_rights_rate"), str(fields.market_rights_rate)),
            other_variable_rate=decimal(payload.get("other_variable_rate"), str(fields.other_variable_rate)),
            fixed_cost=decimal(payload.get("fixed_cost"), str(fields.fixed_cost)),
            minimum_commission=decimal(payload.get("minimum_commission"), str(fields.minimum_commission)),
            capital=decimal(payload.get("capital"), str(fields.capital)),
            max_trade_amount=decimal(payload.get("max_trade_amount"), str(fields.max_trade_amount)),
            min_net_return_pct=decimal(payload.get("min_net_return_pct"), str(fields.min_net_return_pct)),
            min_profit_ars=decimal(payload.get("min_profit_ars"), str(fields.min_profit_ars)),
            max_quote_age_seconds=decimal(payload.get("max_quote_age_seconds"), str(fields.max_quote_age_seconds)),
            max_timestamp_gap_seconds=decimal(payload.get("max_timestamp_gap_seconds"), str(fields.max_timestamp_gap_seconds)),
            latency_ms=int(payload.get("latency_ms", fields.latency_ms)),
            slippage_bps=decimal(payload.get("slippage_bps"), str(fields.slippage_bps)),
            visible_liquidity_pct=decimal(payload.get("visible_liquidity_pct"), str(fields.visible_liquidity_pct)),
            monitor_start=str(payload.get("monitor_start", fields.monitor_start)),
            monitor_end=str(payload.get("monitor_end", fields.monitor_end)),
            data_source=str(payload.get("data_source", fields.data_source)),
            iol_poll_seconds=max(10, int(payload.get("iol_poll_seconds", fields.iol_poll_seconds))),
        )

    def as_json(self) -> dict[str, Any]:
        result = asdict(self)
        for key, value in list(result.items()):
            if isinstance(value, Decimal):
                result[key] = str(value)
        return result


@dataclass(frozen=True, slots=True)
class OpportunityCalculation:
    ticker: str
    valid: bool
    profitable: bool
    reason: str
    bid_ci: Decimal
    bid_ci_size: Decimal
    offer_t1: Decimal
    offer_t1_size: Decimal
    gross_spread_pct: Decimal
    sell_gross: Decimal
    buy_gross: Decimal
    total_costs: Decimal
    net_profit: Decimal
    net_return_pct: Decimal
    quantity: Decimal
    operable_amount: Decimal
    quote_age_seconds: Decimal
    timestamp_gap_seconds: Decimal
    price_factor: Decimal
    source: str
    synthetic: bool

    def as_json(self) -> dict[str, Any]:
        result = asdict(self)
        for key, value in list(result.items()):
            if isinstance(value, Decimal):
                result[key] = str(value)
        return result
