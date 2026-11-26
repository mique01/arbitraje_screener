from __future__ import annotations

import tempfile
import unittest
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from monitor.calculator import calculate_opportunity
from monitor.config import AppConfig
from monitor.domain import Quote, StrategySettings, utc_now
from monitor.market_data import IOLTokenClient, parse_iol_quote_message
from monitor.storage import Repository
from monitor.tracker import LiquidityTracker, OpportunityTracker


def quote(
    settlement: str,
    *,
    ticker: str = "GGAL",
    bid: str = "105",
    bid_size: str = "1000",
    ask: str = "106",
    ask_size: str = "1000",
    age_seconds: int = 0,
    factor: str = "1",
    sequence: str = "",
) -> Quote:
    return Quote(
        ticker=ticker,
        settlement=settlement,
        bid=Decimal(bid),
        bid_size=Decimal(bid_size),
        ask=Decimal(ask),
        ask_size=Decimal(ask_size),
        timestamp=utc_now() - timedelta(seconds=age_seconds),
        price_factor=Decimal(factor),
        source="test",
        synthetic=True,
        sequence=sequence or f"{ticker}-{settlement}-{age_seconds}",
    )


class CalculatorTests(unittest.TestCase):
    def test_strategy_sells_ci_bid_and_buys_t1_offer(self):
        settings = StrategySettings.from_dict(
            {
                "buy_commission_rate": "0.001",
                "sell_commission_rate": "0.001",
                "min_profit_ars": "0",
                "min_net_return_pct": "0",
                "visible_liquidity_pct": "100",
            }
        )
        ci = quote("T0", bid="110", bid_size="10")
        t1 = quote("T1", ask="100", ask_size="8")
        result = calculate_opportunity(ci, t1, settings, now=utc_now())
        self.assertEqual(result.quantity, Decimal("8"))
        self.assertEqual(result.sell_gross, Decimal("880"))
        self.assertEqual(result.buy_gross, Decimal("800"))
        self.assertTrue(result.profitable)

    def test_iva_and_market_rights_are_applied_when_fee_is_not_effective(self):
        settings = StrategySettings.from_dict(
            {
                "buy_commission_rate": "0.01",
                "sell_commission_rate": "0.01",
                "effective_fee_mode": False,
                "vat_rate": "0.21",
                "market_rights_rate": "0.001",
                "min_profit_ars": "0",
                "min_net_return_pct": "0",
                "visible_liquidity_pct": "100",
            }
        )
        result = calculate_opportunity(
            quote("T0", bid="105", bid_size="10"),
            quote("T1", ask="100", ask_size="10"),
            settings,
            now=utc_now(),
        )
        expected_rate = Decimal("0.01") * Decimal("1.21") + Decimal("0.001")
        expected_cost = Decimal("1050") * expected_rate + Decimal("1000") * expected_rate
        self.assertEqual(result.total_costs, expected_cost)

    def test_bond_factor_is_applied_to_money_not_nominal_quantity(self):
        settings = StrategySettings.from_dict(
            {"visible_liquidity_pct": "100", "min_profit_ars": "0", "min_net_return_pct": "0"}
        )
        result = calculate_opportunity(
            quote("T0", ticker="AL30", bid="70000", bid_size="100", factor="0.01"),
            quote("T1", ticker="AL30", ask="69000", ask_size="100", factor="0.01"),
            settings,
            now=utc_now(),
        )
        self.assertEqual(result.sell_gross, Decimal("70000"))
        self.assertEqual(result.buy_gross, Decimal("69000"))

    def test_stale_quote_is_invalid(self):
        settings = StrategySettings.from_dict({"max_quote_age_seconds": "5"})
        result = calculate_opportunity(
            quote("T0", age_seconds=10), quote("T1", age_seconds=10), settings, now=utc_now()
        )
        self.assertFalse(result.valid)
        self.assertEqual(result.reason, "STALE_QUOTES")

    def test_timestamp_gap_is_invalid(self):
        settings = StrategySettings.from_dict(
            {"max_quote_age_seconds": "30", "max_timestamp_gap_seconds": "2"}
        )
        result = calculate_opportunity(
            quote("T0", age_seconds=1), quote("T1", age_seconds=8), settings, now=utc_now()
        )
        self.assertFalse(result.valid)
        self.assertEqual(result.reason, "TIMESTAMP_GAP")


class MarketDataTests(unittest.TestCase):
    def test_parses_official_iol_bbo_shape(self):
        message = {
            "type": "Q",
            "code": 200,
            "msg": {
                "S": "GGAL",
                "M": "BCBA",
                "T": "T0",
                "V": [
                    {"T": "BID", "X": 5803, "P": 5950, "N": 1},
                    {"T": "OFFER", "X": 499, "P": 5955, "N": 1},
                ],
                "D": "2026-10-21T16:27:29.5630681-03:00",
            },
        }
        parsed = parse_iol_quote_message(message, {"GGAL": {"price_factor": "1"}})
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.bid, Decimal("5950"))
        self.assertEqual(parsed.bid_size, Decimal("5803"))
        self.assertEqual(parsed.ask, Decimal("5955"))
        self.assertEqual(parsed.ask_size, Decimal("499"))
        self.assertFalse(parsed.synthetic)

    def test_token_client_uses_refresh_after_expiration(self):
        config = AppConfig(
            app_env="test",
            database_path=Path("test.db"),
            app_username="admin",
            app_password="",
            iol_username="user",
            iol_password="password",
            iol_base_url="https://api.iolinversiones.com",
            iol_ws_url="wss://stream-marketdata.invertironline.com",
            engine_poll_seconds=1,
            iol_request_timeout_seconds=5,
            max_iol_tickers=25,
        )
        first = Mock()
        first.raise_for_status.return_value = None
        first.json.return_value = {"data": {"access_token": "a", "refresh_token": "r", "expires_in": 60}}
        second = Mock()
        second.raise_for_status.return_value = None
        second.json.return_value = {"data": {"access_token": "b", "refresh_token": "r2", "expires_in": 900}}
        with patch("monitor.market_data.requests.post", side_effect=[first, second]) as post:
            client = IOLTokenClient(config)
            self.assertEqual(client.access_token(), "a")
            client.state.expires_at = utc_now() - timedelta(seconds=1)
            self.assertEqual(client.access_token(), "b")
        self.assertEqual(post.call_args_list[1].kwargs["json"]["grant_type"], "refresh_token")


class PersistenceAndTrackerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.repository = Repository(Path(self.temp.name) / "monitor.db")

    def tearDown(self):
        self.temp.cleanup()

    def test_settings_and_watchlists_survive_repository_restart(self):
        self.repository.update_settings({"min_profit_ars": "321"})
        created = self.repository.save_watchlist(
            {"name": "Prueba", "items": ["AL30", "AL30", "GD30"]}
        )
        reopened = Repository(self.repository.path)
        self.assertEqual(reopened.get_settings().min_profit_ars, Decimal("321"))
        saved = next(item for item in reopened.list_watchlists() if item["id"] == created["id"])
        self.assertEqual([item["ticker"] for item in saved["items"]], ["AL30", "GD30"])

    def test_duplicate_and_out_of_order_quotes_are_rejected(self):
        newest = quote("T0", sequence="same")
        self.assertTrue(self.repository.store_quote(newest))
        self.assertFalse(self.repository.store_quote(newest))
        older = Quote(
            ticker=newest.ticker,
            settlement=newest.settlement,
            bid=newest.bid,
            bid_size=newest.bid_size,
            ask=newest.ask,
            ask_size=newest.ask_size,
            timestamp=newest.timestamp - timedelta(seconds=5),
            sequence="older",
        )
        self.assertFalse(self.repository.store_quote(older))

    def test_one_persistent_edge_creates_one_opportunity_episode(self):
        settings = StrategySettings.from_dict(
            {"visible_liquidity_pct": "100", "min_profit_ars": "0", "min_net_return_pct": "0"}
        )
        ci, t1 = quote("T0", bid="110"), quote("T1", ask="100")
        calc = calculate_opportunity(ci, t1, settings, now=utc_now())
        tracker = OpportunityTracker(self.repository)
        first = tracker.evaluate(calc, ci, t1)
        second = tracker.evaluate(calc, ci, t1)
        self.assertTrue(first.opened)
        self.assertFalse(second.opened)
        self.assertEqual(len(self.repository.list_opportunities()), 1)

    def test_liquidity_only_replenishes_by_visible_increase(self):
        tracker = LiquidityTracker()
        self.assertEqual(tracker.observe("A", "GGAL", "SELL_CI", Decimal("100"), Decimal("10")), Decimal("10"))
        self.assertEqual(tracker.consume("A", "GGAL", "SELL_CI", Decimal("100"), Decimal("7")), Decimal("7"))
        self.assertEqual(tracker.observe("A", "GGAL", "SELL_CI", Decimal("100"), Decimal("10")), Decimal("3"))
        self.assertEqual(tracker.observe("A", "GGAL", "SELL_CI", Decimal("100"), Decimal("14")), Decimal("7"))


if __name__ == "__main__":
    unittest.main()
