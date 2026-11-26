from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from monitor.calculator import calculate_opportunity
from monitor.domain import Quote, StrategySettings, utc_now
from monitor.storage import Repository
from monitor.tracker import LiquidityTracker


def next_business_day(value: date) -> date:
    candidate = value + timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate


class PaperTradingEngine:
    def __init__(self, repository: Repository):
        self.repository = repository
        self.liquidity = LiquidityTracker()

    def execute(
        self,
        opportunity_id: str,
        scenario: dict[str, Any],
        ci: Quote,
        t1: Quote,
        base_settings: StrategySettings,
    ) -> list[str]:
        scenario_settings = StrategySettings.from_dict(
            {
                **base_settings.as_json(),
                "buy_commission_rate": scenario["commission_rate"],
                "sell_commission_rate": scenario["commission_rate"],
                "latency_ms": scenario["latency_ms"],
            }
        )
        theoretical = calculate_opportunity(ci, t1, scenario_settings, now=utc_now())
        trade_ids = [
            self._save(
                opportunity_id,
                scenario,
                "THEORETICAL",
                "EXECUTED" if theoretical.valid and theoretical.profitable else "REJECTED",
                theoretical,
                rejection=None if theoretical.valid and theoretical.profitable else theoretical.reason,
                settings=scenario_settings,
            )
        ]

        items = {item["ticker"]: Decimal(str(item["initial_holdings"])) for item in self.repository.monitored_items()}
        portfolio = self.repository.get_portfolio(str(scenario["id"]), scenario_settings.capital, items)
        holdings = portfolio["holdings"].get(ci.ticker, Decimal("0"))
        operational = calculate_opportunity(
            ci,
            t1,
            scenario_settings,
            now=utc_now(),
            holdings=holdings,
            capital=portfolio["cash"],
        )
        if not operational.valid or not operational.profitable:
            reason = operational.reason
            if holdings <= 0:
                reason = "INSUFFICIENT_HOLDINGS"
            elif portfolio["cash"] <= 0:
                reason = "INSUFFICIENT_CAPITAL"
            trade_ids.append(
                self._save(
                    opportunity_id,
                    scenario,
                    "OPERATIONAL",
                    "REJECTED",
                    operational,
                    rejection=reason,
                    settings=scenario_settings,
                )
            )
            return trade_ids

        ratio = min(max(scenario_settings.visible_liquidity_pct, Decimal("0")), Decimal("100")) / Decimal("100")
        sell_available = self.liquidity.observe(
            str(scenario["id"]), ci.ticker, "SELL_CI", ci.bid, ci.bid_size * ratio
        )
        buy_available = self.liquidity.observe(
            str(scenario["id"]), t1.ticker, "BUY_T1", t1.ask, t1.ask_size * ratio
        )
        requested = operational.quantity
        paired = min(requested, sell_available, buy_available)
        if paired <= 0:
            status = "REJECTED"
            reason = "VISIBLE_LIQUIDITY_CONSUMED"
            executed = operational
        else:
            self.liquidity.consume(str(scenario["id"]), ci.ticker, "SELL_CI", ci.bid, paired)
            self.liquidity.consume(str(scenario["id"]), t1.ticker, "BUY_T1", t1.ask, paired)
            executed = calculate_opportunity(
                replace(ci, bid_size=paired),
                replace(t1, ask_size=paired),
                StrategySettings.from_dict(
                    {**scenario_settings.as_json(), "visible_liquidity_pct": "100"}
                ),
                now=utc_now(),
                holdings=holdings,
                capital=portfolio["cash"],
            )
            status = "EXECUTED" if paired >= requested else "PARTIAL"
            reason = None

        trade_id = self._save(
            opportunity_id,
            scenario,
            "OPERATIONAL",
            status,
            executed,
            rejection=reason,
            settings=scenario_settings,
        )
        trade_ids.append(trade_id)
        if status in {"EXECUTED", "PARTIAL"} and executed.quantity > 0:
            portfolio["holdings"][ci.ticker] = holdings - executed.quantity
            portfolio["cash"] = portfolio["cash"] + executed.sell_gross - executed.buy_gross - executed.total_costs
            self.repository.update_portfolio(str(scenario["id"]), portfolio["cash"], portfolio["holdings"])
            self.repository.add_settlement(
                str(scenario["id"]),
                ci.ticker,
                executed.quantity,
                next_business_day(utc_now().date()).isoformat(),
                trade_id,
            )
        return trade_ids

    def process_settlements(self) -> int:
        count = 0
        for settlement in self.repository.due_settlements(utc_now().date().isoformat()):
            scenario_id = str(settlement["scenario_id"])
            portfolio = self.repository.get_portfolio(scenario_id, Decimal("0"), {})
            ticker = str(settlement["ticker"])
            portfolio["holdings"][ticker] = portfolio["holdings"].get(ticker, Decimal("0")) + Decimal(settlement["quantity"])
            self.repository.update_portfolio(scenario_id, portfolio["cash"], portfolio["holdings"])
            self.repository.settle(str(settlement["id"]))
            count += 1
        return count

    def _save(
        self,
        opportunity_id: str,
        scenario: dict[str, Any],
        mode: str,
        status: str,
        calc: Any,
        *,
        rejection: str | None,
        settings: StrategySettings,
    ) -> str:
        return self.repository.save_trade(
            {
                "id": str(uuid.uuid4()),
                "opportunity_id": opportunity_id,
                "scenario_id": str(scenario["id"]),
                "scenario_name": str(scenario["name"]),
                "mode": mode,
                "status": status,
                "ticker": calc.ticker,
                "quantity": calc.quantity,
                "sell_price": calc.bid_ci,
                "buy_price": calc.offer_t1,
                "gross_pnl": calc.sell_gross - calc.buy_gross,
                "total_costs": calc.total_costs,
                "net_pnl": calc.net_profit,
                "net_return_pct": calc.net_return_pct,
                "rejection_reason": rejection,
                "config_snapshot": settings.as_json(),
                "source": calc.source,
                "synthetic": calc.synthetic,
            }
        )
