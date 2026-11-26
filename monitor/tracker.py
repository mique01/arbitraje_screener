from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from monitor.domain import OpportunityCalculation, Quote
from monitor.storage import Repository


@dataclass(slots=True)
class TrackerResult:
    opportunity_id: str | None
    opened: bool = False
    closed: bool = False


class OpportunityTracker:
    def __init__(self, repository: Repository):
        self.repository = repository
        self.active = repository.active_opportunity_ids()

    def evaluate(self, calc: OpportunityCalculation, ci: Quote, t1: Quote) -> TrackerResult:
        active_id = self.active.get(calc.ticker)
        if calc.valid and calc.profitable:
            if active_id is None:
                opportunity_id = self.repository.create_opportunity(calc, ci, t1)
                self.active[calc.ticker] = opportunity_id
                return TrackerResult(opportunity_id, opened=True)
            self.repository.update_opportunity(active_id, calc)
            return TrackerResult(active_id)
        if active_id is not None:
            self.repository.close_opportunity(active_id, calc.reason, calc)
            self.active.pop(calc.ticker, None)
            return TrackerResult(active_id, closed=True)
        return TrackerResult(None)

    def close_all(self, reason: str) -> None:
        for ticker, opportunity_id in list(self.active.items()):
            self.repository.close_opportunity(opportunity_id, reason)
            self.active.pop(ticker, None)


@dataclass(slots=True)
class LiquidityState:
    price: Decimal
    displayed: Decimal
    available: Decimal


class LiquidityTracker:
    """Conservative virtual consumption of visible top-of-book liquidity.

    Same-price updates do not replenish consumed quantity unless displayed size
    grows; only the positive delta is considered new liquidity. A price change
    establishes a new level and resets availability.
    """

    def __init__(self):
        self._states: dict[tuple[str, str, str, str], LiquidityState] = {}

    def observe(
        self,
        scenario_id: str,
        ticker: str,
        side: str,
        price: Decimal,
        displayed: Decimal,
    ) -> Decimal:
        key = (scenario_id, ticker, side, str(price))
        competing = [stored for stored in self._states if stored[:3] == key[:3] and stored != key]
        for stored in competing:
            self._states.pop(stored, None)
        state = self._states.get(key)
        if state is None:
            state = LiquidityState(price, displayed, displayed)
            self._states[key] = state
        elif displayed > state.displayed:
            state.available += displayed - state.displayed
            state.displayed = displayed
        else:
            state.displayed = displayed
            state.available = min(state.available, displayed)
        return max(state.available, Decimal("0"))

    def consume(self, scenario_id: str, ticker: str, side: str, price: Decimal, quantity: Decimal) -> Decimal:
        key = (scenario_id, ticker, side, str(price))
        state = self._states.get(key)
        if state is None:
            return Decimal("0")
        filled = min(max(quantity, Decimal("0")), max(state.available, Decimal("0")))
        state.available -= filled
        return filled
