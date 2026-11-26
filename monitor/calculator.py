from __future__ import annotations

from datetime import datetime
from decimal import Decimal, ROUND_DOWN

from monitor.domain import ONE_HUNDRED, ZERO, OpportunityCalculation, Quote, StrategySettings


def _fee_rate(base_rate: Decimal, settings: StrategySettings) -> Decimal:
    if settings.effective_fee_mode:
        return base_rate
    return (
        base_rate * (Decimal("1") + settings.vat_rate)
        + settings.market_rights_rate
        + settings.other_variable_rate
    )


def _round_to_lot(quantity: Decimal, lot_size: Decimal) -> Decimal:
    if quantity <= ZERO or lot_size <= ZERO:
        return ZERO
    lots = (quantity / lot_size).to_integral_value(rounding=ROUND_DOWN)
    return lots * lot_size


def calculate_opportunity(
    ci: Quote,
    t1: Quote,
    settings: StrategySettings,
    *,
    now: datetime,
    holdings: Decimal | None = None,
    capital: Decimal | None = None,
) -> OpportunityCalculation:
    if ci.ticker != t1.ticker:
        raise ValueError("Quotes must belong to the same ticker")
    if ci.currency != t1.currency:
        return _invalid(ci, t1, "CURRENCY_MISMATCH", now)
    if ci.price_factor != t1.price_factor:
        return _invalid(ci, t1, "PRICE_FACTOR_MISMATCH", now)

    age = max(Decimal(str((now - ci.timestamp).total_seconds())), Decimal(str((now - t1.timestamp).total_seconds())))
    gap = Decimal(str(abs((ci.timestamp - t1.timestamp).total_seconds())))
    if age > settings.max_quote_age_seconds:
        return _invalid(ci, t1, "STALE_QUOTES", now, age, gap)
    if gap > settings.max_timestamp_gap_seconds:
        return _invalid(ci, t1, "TIMESTAMP_GAP", now, age, gap)
    if ci.bid <= ZERO or t1.ask <= ZERO:
        return _invalid(ci, t1, "MISSING_EXECUTABLE_PRICE", now, age, gap)

    liquidity_ratio = min(max(settings.visible_liquidity_pct, ZERO), ONE_HUNDRED) / ONE_HUNDRED
    quantity = min(ci.bid_size, t1.ask_size) * liquidity_ratio
    factor = ci.price_factor
    lot_size = max(ci.lot_size, t1.lot_size)

    max_amount = settings.max_trade_amount
    effective_capital = settings.capital if capital is None else capital
    if max_amount > ZERO:
        quantity = min(quantity, max_amount / (t1.ask * factor))
    if effective_capital > ZERO:
        quantity = min(quantity, effective_capital / (t1.ask * factor))
    if holdings is not None:
        quantity = min(quantity, max(holdings, ZERO))
    quantity = _round_to_lot(quantity, lot_size)
    if quantity <= ZERO:
        return _invalid(ci, t1, "NO_OPERABLE_QUANTITY", now, age, gap)

    slippage = settings.slippage_bps / Decimal("10000")
    sell_price = ci.bid * (Decimal("1") - slippage)
    buy_price = t1.ask * (Decimal("1") + slippage)
    sell_gross = sell_price * quantity * factor
    buy_gross = buy_price * quantity * factor

    sell_fee = max(sell_gross * _fee_rate(settings.sell_commission_rate, settings), settings.minimum_commission)
    buy_fee = max(buy_gross * _fee_rate(settings.buy_commission_rate, settings), settings.minimum_commission)
    total_costs = sell_fee + buy_fee + settings.fixed_cost
    net_profit = sell_gross - buy_gross - total_costs
    buy_total = buy_gross + buy_fee
    gross_spread = (ci.bid / t1.ask - Decimal("1")) * ONE_HUNDRED
    net_return = (net_profit / buy_total * ONE_HUNDRED) if buy_total > ZERO else ZERO
    profitable = net_profit > ZERO and net_profit >= settings.min_profit_ars and net_return >= settings.min_net_return_pct
    reason = "ELIGIBLE" if profitable else "BELOW_THRESHOLD"

    return OpportunityCalculation(
        ticker=ci.ticker,
        valid=True,
        profitable=profitable,
        reason=reason,
        bid_ci=ci.bid,
        bid_ci_size=ci.bid_size,
        offer_t1=t1.ask,
        offer_t1_size=t1.ask_size,
        gross_spread_pct=gross_spread,
        sell_gross=sell_gross,
        buy_gross=buy_gross,
        total_costs=total_costs,
        net_profit=net_profit,
        net_return_pct=net_return,
        quantity=quantity,
        operable_amount=buy_gross,
        quote_age_seconds=max(age, ZERO),
        timestamp_gap_seconds=gap,
        price_factor=factor,
        source=ci.source,
        synthetic=ci.synthetic or t1.synthetic,
    )


def _invalid(
    ci: Quote,
    t1: Quote,
    reason: str,
    now: datetime,
    age: Decimal | None = None,
    gap: Decimal | None = None,
) -> OpportunityCalculation:
    quote_age = age if age is not None else max(
        Decimal(str((now - ci.timestamp).total_seconds())),
        Decimal(str((now - t1.timestamp).total_seconds())),
    )
    timestamp_gap = gap if gap is not None else Decimal(str(abs((ci.timestamp - t1.timestamp).total_seconds())))
    gross = ((ci.bid / t1.ask - Decimal("1")) * ONE_HUNDRED) if ci.bid > ZERO and t1.ask > ZERO else ZERO
    return OpportunityCalculation(
        ticker=ci.ticker,
        valid=False,
        profitable=False,
        reason=reason,
        bid_ci=ci.bid,
        bid_ci_size=ci.bid_size,
        offer_t1=t1.ask,
        offer_t1_size=t1.ask_size,
        gross_spread_pct=gross,
        sell_gross=ZERO,
        buy_gross=ZERO,
        total_costs=ZERO,
        net_profit=ZERO,
        net_return_pct=ZERO,
        quantity=ZERO,
        operable_amount=ZERO,
        quote_age_seconds=max(quote_age, ZERO),
        timestamp_gap_seconds=timestamp_gap,
        price_factor=ci.price_factor,
        source=ci.source,
        synthetic=ci.synthetic or t1.synthetic,
    )
