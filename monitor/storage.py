from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator

from monitor.domain import OpportunityCalculation, Quote, StrategySettings, utc_now


def _iso(value: datetime | None = None) -> str:
    return (value or utc_now()).astimezone(timezone.utc).isoformat()


def _decode_json(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


class Repository:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._initialize()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._lock, self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS watchlists (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS watchlist_items (
                    watchlist_id TEXT NOT NULL REFERENCES watchlists(id) ON DELETE CASCADE,
                    ticker TEXT NOT NULL,
                    instrument_type TEXT NOT NULL DEFAULT 'UNKNOWN',
                    currency TEXT NOT NULL DEFAULT 'ARS',
                    price_factor TEXT NOT NULL DEFAULT '1',
                    lot_size TEXT NOT NULL DEFAULT '1',
                    initial_holdings TEXT NOT NULL DEFAULT '0',
                    PRIMARY KEY (watchlist_id, ticker)
                );

                CREATE TABLE IF NOT EXISTS scenarios (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    commission_rate TEXT NOT NULL,
                    latency_ms INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS latest_quotes (
                    ticker TEXT NOT NULL,
                    settlement TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    sequence TEXT NOT NULL,
                    PRIMARY KEY (ticker, settlement)
                );

                CREATE TABLE IF NOT EXISTS quote_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    settlement TEXT NOT NULL,
                    bid TEXT NOT NULL,
                    bid_size TEXT NOT NULL,
                    ask TEXT NOT NULL,
                    ask_size TEXT NOT NULL,
                    quote_timestamp TEXT NOT NULL,
                    captured_at TEXT NOT NULL,
                    source TEXT NOT NULL,
                    synthetic INTEGER NOT NULL,
                    sequence TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_quote_events_ticker_time
                    ON quote_events(ticker, captured_at DESC);

                CREATE TABLE IF NOT EXISTS opportunities (
                    id TEXT PRIMARY KEY,
                    ticker TEXT NOT NULL,
                    status TEXT NOT NULL,
                    appeared_at TEXT NOT NULL,
                    activated_at TEXT,
                    ended_at TEXT,
                    initial_bid_ci TEXT NOT NULL,
                    initial_offer_t1 TEXT NOT NULL,
                    initial_bid_size TEXT NOT NULL,
                    initial_offer_size TEXT NOT NULL,
                    initial_gross_spread_pct TEXT NOT NULL,
                    initial_net_return_pct TEXT NOT NULL,
                    max_net_return_pct TEXT NOT NULL,
                    max_profit TEXT NOT NULL,
                    quote_ci_timestamp TEXT NOT NULL,
                    quote_t1_timestamp TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    end_reason TEXT,
                    source TEXT NOT NULL,
                    synthetic INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_opportunities_status_time
                    ON opportunities(status, appeared_at DESC);

                CREATE TABLE IF NOT EXISTS opportunity_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    opportunity_id TEXT NOT NULL REFERENCES opportunities(id) ON DELETE CASCADE,
                    event_time TEXT NOT NULL,
                    state TEXT NOT NULL,
                    bid_ci TEXT NOT NULL,
                    offer_t1 TEXT NOT NULL,
                    quantity TEXT NOT NULL,
                    net_return_pct TEXT NOT NULL,
                    net_profit TEXT NOT NULL,
                    reason TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS simulated_trades (
                    id TEXT PRIMARY KEY,
                    opportunity_id TEXT NOT NULL REFERENCES opportunities(id),
                    scenario_id TEXT NOT NULL,
                    scenario_name TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    quantity TEXT NOT NULL,
                    sell_price TEXT NOT NULL,
                    buy_price TEXT NOT NULL,
                    gross_pnl TEXT NOT NULL,
                    total_costs TEXT NOT NULL,
                    net_pnl TEXT NOT NULL,
                    net_return_pct TEXT NOT NULL,
                    rejection_reason TEXT,
                    config_snapshot TEXT NOT NULL,
                    executed_at TEXT NOT NULL,
                    source TEXT NOT NULL,
                    synthetic INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_trades_time ON simulated_trades(executed_at DESC);

                CREATE TABLE IF NOT EXISTS settlements (
                    id TEXT PRIMARY KEY,
                    scenario_id TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    quantity TEXT NOT NULL,
                    due_date TEXT NOT NULL,
                    status TEXT NOT NULL,
                    trade_id TEXT NOT NULL REFERENCES simulated_trades(id)
                );

                CREATE TABLE IF NOT EXISTS scenario_portfolios (
                    scenario_id TEXT PRIMARY KEY,
                    cash TEXT NOT NULL,
                    holdings_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS engine_status (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    state TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    source TEXT NOT NULL,
                    last_update TEXT,
                    monitored_count INTEGER NOT NULL DEFAULT 0,
                    api_calls_today INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );
                """
            )
            if db.execute("SELECT 1 FROM settings WHERE id=1").fetchone() is None:
                settings = StrategySettings().as_json()
                db.execute(
                    "INSERT INTO settings(id,payload,updated_at) VALUES(1,?,?)",
                    (json.dumps(settings), _iso()),
                )
            if db.execute("SELECT 1 FROM watchlists LIMIT 1").fetchone() is None:
                watchlist_id = str(uuid.uuid4())
                now = _iso()
                db.execute(
                    "INSERT INTO watchlists(id,name,enabled,created_at,updated_at) VALUES(?,?,?,?,?)",
                    (watchlist_id, "Bonos líquidos", 1, now, now),
                )
                for ticker, instrument_type, factor, lot, holdings in (
                    ("AL30", "BONO", "0.01", "1", "100000"),
                    ("GD30", "BONO", "0.01", "1", "100000"),
                    ("AE38", "BONO", "0.01", "1", "50000"),
                    ("YPFD", "ACCION", "1", "1", "1000"),
                    ("GGAL", "ACCION", "1", "1", "1000"),
                ):
                    db.execute(
                        """INSERT INTO watchlist_items(
                            watchlist_id,ticker,instrument_type,currency,price_factor,lot_size,initial_holdings
                        ) VALUES(?,?,?,?,?,?,?)""",
                        (watchlist_id, ticker, instrument_type, "ARS", factor, lot, holdings),
                    )
            if db.execute("SELECT 1 FROM scenarios LIMIT 1").fetchone() is None:
                now = _iso()
                for code, name, commission, latency in (
                    ("A", "A · 0,10% / 250 ms", "0.001", 250),
                    ("B", "B · 0,20% / 500 ms", "0.002", 500),
                    ("C", "C · 0,30% / 1.000 ms", "0.003", 1000),
                    ("D", "D · 0,50% / 2.000 ms", "0.005", 2000),
                ):
                    db.execute(
                        "INSERT INTO scenarios(id,name,enabled,commission_rate,latency_ms,created_at) VALUES(?,?,?,?,?,?)",
                        (code, name, 1, commission, latency, now),
                    )
            db.execute(
                """INSERT OR IGNORE INTO engine_status(
                    id,state,detail,source,last_update,monitored_count,api_calls_today,updated_at
                ) VALUES(1,'STARTING','Engine initialization','synthetic',NULL,0,0,?)""",
                (_iso(),),
            )

    def get_settings(self) -> StrategySettings:
        with self.connection() as db:
            row = db.execute("SELECT payload FROM settings WHERE id=1").fetchone()
        return StrategySettings.from_dict(_decode_json(row["payload"] if row else None, {}))

    def update_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        current = self.get_settings().as_json()
        current.update(payload)
        settings = StrategySettings.from_dict(current)
        with self._lock, self.connection() as db:
            db.execute(
                "UPDATE settings SET payload=?, updated_at=? WHERE id=1",
                (json.dumps(settings.as_json()), _iso()),
            )
        return settings.as_json()

    def list_watchlists(self) -> list[dict[str, Any]]:
        with self.connection() as db:
            lists = [dict(row) for row in db.execute("SELECT * FROM watchlists ORDER BY name")]
            for watchlist in lists:
                items = db.execute(
                    "SELECT ticker,instrument_type,currency,price_factor,lot_size,initial_holdings FROM watchlist_items WHERE watchlist_id=? ORDER BY ticker",
                    (watchlist["id"],),
                ).fetchall()
                watchlist["enabled"] = bool(watchlist["enabled"])
                watchlist["items"] = [dict(item) for item in items]
        return lists

    def save_watchlist(self, payload: dict[str, Any], watchlist_id: str | None = None) -> dict[str, Any]:
        watchlist_id = watchlist_id or str(uuid.uuid4())
        name = str(payload.get("name", "Nueva lista")).strip() or "Nueva lista"
        enabled = 1 if payload.get("enabled", True) else 0
        items = payload.get("items") or []
        normalized: dict[str, dict[str, str]] = {}
        for item in items:
            if isinstance(item, str):
                item = {"ticker": item}
            ticker = str(item.get("ticker", "")).strip().upper()
            if not ticker or not ticker.replace(".", "").replace("-", "").isalnum():
                continue
            normalized[ticker] = {
                "ticker": ticker,
                "instrument_type": str(item.get("instrument_type", "UNKNOWN")).upper(),
                "currency": str(item.get("currency", "ARS")).upper(),
                "price_factor": str(item.get("price_factor", "1")),
                "lot_size": str(item.get("lot_size", "1")),
                "initial_holdings": str(item.get("initial_holdings", "0")),
            }
        now = _iso()
        with self._lock, self.connection() as db:
            exists = db.execute("SELECT 1 FROM watchlists WHERE id=?", (watchlist_id,)).fetchone()
            if exists:
                db.execute(
                    "UPDATE watchlists SET name=?,enabled=?,updated_at=? WHERE id=?",
                    (name, enabled, now, watchlist_id),
                )
                db.execute("DELETE FROM watchlist_items WHERE watchlist_id=?", (watchlist_id,))
            else:
                db.execute(
                    "INSERT INTO watchlists(id,name,enabled,created_at,updated_at) VALUES(?,?,?,?,?)",
                    (watchlist_id, name, enabled, now, now),
                )
            for item in normalized.values():
                db.execute(
                    """INSERT INTO watchlist_items(
                        watchlist_id,ticker,instrument_type,currency,price_factor,lot_size,initial_holdings
                    ) VALUES(?,?,?,?,?,?,?)""",
                    (
                        watchlist_id,
                        item["ticker"],
                        item["instrument_type"],
                        item["currency"],
                        item["price_factor"],
                        item["lot_size"],
                        item["initial_holdings"],
                    ),
                )
        return next(item for item in self.list_watchlists() if item["id"] == watchlist_id)

    def delete_watchlist(self, watchlist_id: str) -> bool:
        with self._lock, self.connection() as db:
            cursor = db.execute("DELETE FROM watchlists WHERE id=?", (watchlist_id,))
        return cursor.rowcount > 0

    def monitored_items(self) -> list[dict[str, Any]]:
        with self.connection() as db:
            rows = db.execute(
                """SELECT i.ticker,i.instrument_type,i.currency,i.price_factor,i.lot_size,
                          MAX(CAST(i.initial_holdings AS REAL)) AS initial_holdings
                   FROM watchlist_items i JOIN watchlists w ON w.id=i.watchlist_id
                   WHERE w.enabled=1 GROUP BY i.ticker,i.instrument_type,i.currency,i.price_factor,i.lot_size
                   ORDER BY i.ticker"""
            ).fetchall()
        return [dict(row) for row in rows]

    def scenarios(self) -> list[dict[str, Any]]:
        with self.connection() as db:
            rows = db.execute("SELECT * FROM scenarios ORDER BY id").fetchall()
        result = [dict(row) for row in rows]
        for row in result:
            row["enabled"] = bool(row["enabled"])
        return result

    def store_quote(self, quote: Quote) -> bool:
        payload = json.dumps(quote.as_json())
        with self._lock, self.connection() as db:
            existing = db.execute(
                "SELECT timestamp,sequence FROM latest_quotes WHERE ticker=? AND settlement=?",
                (quote.ticker, quote.settlement),
            ).fetchone()
            if existing and existing["timestamp"] > quote.timestamp.isoformat():
                return False
            if existing and existing["sequence"] and existing["sequence"] == quote.sequence:
                return False
            db.execute(
                """INSERT INTO latest_quotes(ticker,settlement,payload,timestamp,sequence)
                   VALUES(?,?,?,?,?) ON CONFLICT(ticker,settlement) DO UPDATE SET
                   payload=excluded.payload,timestamp=excluded.timestamp,sequence=excluded.sequence""",
                (quote.ticker, quote.settlement, payload, quote.timestamp.isoformat(), quote.sequence),
            )
            db.execute(
                """INSERT INTO quote_events(
                    ticker,settlement,bid,bid_size,ask,ask_size,quote_timestamp,captured_at,source,synthetic,sequence
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    quote.ticker,
                    quote.settlement,
                    str(quote.bid),
                    str(quote.bid_size),
                    str(quote.ask),
                    str(quote.ask_size),
                    quote.timestamp.isoformat(),
                    _iso(),
                    quote.source,
                    int(quote.synthetic),
                    quote.sequence,
                ),
            )
        return True

    def latest_quote_payloads(self) -> dict[str, dict[str, dict[str, Any]]]:
        with self.connection() as db:
            rows = db.execute("SELECT ticker,settlement,payload FROM latest_quotes").fetchall()
        result: dict[str, dict[str, dict[str, Any]]] = {}
        for row in rows:
            result.setdefault(row["ticker"], {})[row["settlement"]] = _decode_json(row["payload"], {})
        return result

    def create_opportunity(self, calc: OpportunityCalculation, ci: Quote, t1: Quote) -> str:
        opportunity_id = str(uuid.uuid4())
        now = _iso()
        with self._lock, self.connection() as db:
            db.execute(
                """INSERT INTO opportunities(
                    id,ticker,status,appeared_at,activated_at,initial_bid_ci,initial_offer_t1,
                    initial_bid_size,initial_offer_size,initial_gross_spread_pct,initial_net_return_pct,
                    max_net_return_pct,max_profit,quote_ci_timestamp,quote_t1_timestamp,last_seen_at,
                    source,synthetic
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    opportunity_id, calc.ticker, "DETECTED", now, None, str(calc.bid_ci),
                    str(calc.offer_t1), str(calc.bid_ci_size), str(calc.offer_t1_size),
                    str(calc.gross_spread_pct), str(calc.net_return_pct), str(calc.net_return_pct),
                    str(calc.net_profit), ci.timestamp.isoformat(), t1.timestamp.isoformat(), now,
                    calc.source, int(calc.synthetic),
                ),
            )
            self._insert_opportunity_event(db, opportunity_id, "DETECTED", calc)
            db.execute(
                "UPDATE opportunities SET status='ACTIVE',activated_at=? WHERE id=?",
                (now, opportunity_id),
            )
            self._insert_opportunity_event(db, opportunity_id, "ACTIVE", calc)
        return opportunity_id

    def update_opportunity(self, opportunity_id: str, calc: OpportunityCalculation) -> None:
        with self._lock, self.connection() as db:
            row = db.execute(
                "SELECT max_net_return_pct,max_profit FROM opportunities WHERE id=?",
                (opportunity_id,),
            ).fetchone()
            if not row:
                return
            max_return = max(Decimal(row["max_net_return_pct"]), calc.net_return_pct)
            max_profit = max(Decimal(row["max_profit"]), calc.net_profit)
            db.execute(
                "UPDATE opportunities SET max_net_return_pct=?,max_profit=?,last_seen_at=? WHERE id=?",
                (str(max_return), str(max_profit), _iso(), opportunity_id),
            )
            self._insert_opportunity_event(db, opportunity_id, "ACTIVE", calc)

    def close_opportunity(self, opportunity_id: str, reason: str, calc: OpportunityCalculation | None = None) -> None:
        with self._lock, self.connection() as db:
            db.execute(
                "UPDATE opportunities SET status='CLOSED',ended_at=?,end_reason=? WHERE id=? AND status!='CLOSED'",
                (_iso(), reason, opportunity_id),
            )
            if calc is not None:
                self._insert_opportunity_event(db, opportunity_id, "CLOSED", calc, reason)

    @staticmethod
    def _insert_opportunity_event(
        db: sqlite3.Connection,
        opportunity_id: str,
        state: str,
        calc: OpportunityCalculation,
        reason: str | None = None,
    ) -> None:
        db.execute(
            """INSERT INTO opportunity_events(
                opportunity_id,event_time,state,bid_ci,offer_t1,quantity,net_return_pct,net_profit,reason
            ) VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                opportunity_id, _iso(), state, str(calc.bid_ci), str(calc.offer_t1),
                str(calc.quantity), str(calc.net_return_pct), str(calc.net_profit), reason or calc.reason,
            ),
        )

    def list_opportunities(self, limit: int = 200) -> list[dict[str, Any]]:
        with self.connection() as db:
            rows = db.execute(
                """SELECT *,
                    CASE WHEN ended_at IS NULL THEN (julianday('now')-julianday(appeared_at))*86400
                         ELSE (julianday(ended_at)-julianday(appeared_at))*86400 END AS duration_seconds
                   FROM opportunities ORDER BY appeared_at DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        result = [dict(row) for row in rows]
        for row in result:
            row["synthetic"] = bool(row["synthetic"])
        return result

    def active_opportunity_ids(self) -> dict[str, str]:
        with self.connection() as db:
            rows = db.execute("SELECT ticker,id FROM opportunities WHERE status='ACTIVE'").fetchall()
        return {row["ticker"]: row["id"] for row in rows}

    def save_trade(self, payload: dict[str, Any]) -> str:
        trade_id = payload.get("id") or str(uuid.uuid4())
        with self._lock, self.connection() as db:
            db.execute(
                """INSERT INTO simulated_trades(
                    id,opportunity_id,scenario_id,scenario_name,mode,status,ticker,quantity,
                    sell_price,buy_price,gross_pnl,total_costs,net_pnl,net_return_pct,
                    rejection_reason,config_snapshot,executed_at,source,synthetic
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    trade_id, payload["opportunity_id"], payload["scenario_id"], payload["scenario_name"],
                    payload["mode"], payload["status"], payload["ticker"], str(payload.get("quantity", 0)),
                    str(payload.get("sell_price", 0)), str(payload.get("buy_price", 0)),
                    str(payload.get("gross_pnl", 0)), str(payload.get("total_costs", 0)),
                    str(payload.get("net_pnl", 0)), str(payload.get("net_return_pct", 0)),
                    payload.get("rejection_reason"), json.dumps(payload["config_snapshot"]),
                    payload.get("executed_at", _iso()), payload.get("source", "synthetic"),
                    int(bool(payload.get("synthetic", True))),
                ),
            )
        return str(trade_id)

    def list_trades(self, limit: int = 300) -> list[dict[str, Any]]:
        with self.connection() as db:
            rows = db.execute(
                "SELECT * FROM simulated_trades ORDER BY executed_at DESC LIMIT ?", (limit,)
            ).fetchall()
        result = [dict(row) for row in rows]
        for row in result:
            row["synthetic"] = bool(row["synthetic"])
            row["config_snapshot"] = _decode_json(row["config_snapshot"], {})
        return result

    def get_portfolio(self, scenario_id: str, initial_cash: Decimal, initial_holdings: dict[str, Decimal]) -> dict[str, Any]:
        with self._lock, self.connection() as db:
            row = db.execute(
                "SELECT cash,holdings_json FROM scenario_portfolios WHERE scenario_id=?", (scenario_id,)
            ).fetchone()
            if row is None:
                holdings = {key: str(value) for key, value in initial_holdings.items()}
                db.execute(
                    "INSERT INTO scenario_portfolios(scenario_id,cash,holdings_json,updated_at) VALUES(?,?,?,?)",
                    (scenario_id, str(initial_cash), json.dumps(holdings), _iso()),
                )
                return {"cash": initial_cash, "holdings": initial_holdings.copy()}
        return {
            "cash": Decimal(row["cash"]),
            "holdings": {key: Decimal(value) for key, value in _decode_json(row["holdings_json"], {}).items()},
        }

    def update_portfolio(self, scenario_id: str, cash: Decimal, holdings: dict[str, Decimal]) -> None:
        with self._lock, self.connection() as db:
            db.execute(
                """INSERT INTO scenario_portfolios(scenario_id,cash,holdings_json,updated_at)
                   VALUES(?,?,?,?) ON CONFLICT(scenario_id) DO UPDATE SET
                   cash=excluded.cash,holdings_json=excluded.holdings_json,updated_at=excluded.updated_at""",
                (scenario_id, str(cash), json.dumps({k: str(v) for k, v in holdings.items()}), _iso()),
            )

    def add_settlement(self, scenario_id: str, ticker: str, quantity: Decimal, due_date: str, trade_id: str) -> None:
        with self._lock, self.connection() as db:
            db.execute(
                "INSERT INTO settlements(id,scenario_id,ticker,quantity,due_date,status,trade_id) VALUES(?,?,?,?,?,'PENDING',?)",
                (str(uuid.uuid4()), scenario_id, ticker, str(quantity), due_date, trade_id),
            )

    def due_settlements(self, today: str) -> list[dict[str, Any]]:
        with self.connection() as db:
            rows = db.execute(
                "SELECT * FROM settlements WHERE status='PENDING' AND due_date<=?", (today,)
            ).fetchall()
        return [dict(row) for row in rows]

    def settle(self, settlement_id: str) -> None:
        with self._lock, self.connection() as db:
            db.execute("UPDATE settlements SET status='SETTLED' WHERE id=?", (settlement_id,))

    def update_engine_status(self, **values: Any) -> None:
        allowed = {"state", "detail", "source", "last_update", "monitored_count", "api_calls_today"}
        fields = {key: value for key, value in values.items() if key in allowed}
        fields["updated_at"] = _iso()
        assignments = ",".join(f"{key}=?" for key in fields)
        with self._lock, self.connection() as db:
            db.execute(
                f"UPDATE engine_status SET {assignments} WHERE id=1",
                (*fields.values(),),
            )

    def engine_status(self) -> dict[str, Any]:
        with self.connection() as db:
            row = db.execute("SELECT * FROM engine_status WHERE id=1").fetchone()
        return dict(row) if row else {}

    def dashboard_stats(self) -> dict[str, Any]:
        with self.connection() as db:
            opportunity_count = db.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0]
            active_count = db.execute("SELECT COUNT(*) FROM opportunities WHERE status='ACTIVE'").fetchone()[0]
            trade_count = db.execute("SELECT COUNT(*) FROM simulated_trades").fetchone()[0]
            executed_count = db.execute(
                "SELECT COUNT(*) FROM simulated_trades WHERE status IN ('EXECUTED','PARTIAL','ONE_LEG')"
            ).fetchone()[0]
            pnl = db.execute(
                "SELECT COALESCE(SUM(CAST(net_pnl AS REAL)),0) FROM simulated_trades WHERE status IN ('EXECUTED','PARTIAL','ONE_LEG')"
            ).fetchone()[0]
            costs = db.execute(
                "SELECT COALESCE(SUM(CAST(total_costs AS REAL)),0) FROM simulated_trades"
            ).fetchone()[0]
            wins = db.execute(
                "SELECT COUNT(*) FROM simulated_trades WHERE CAST(net_pnl AS REAL)>0"
            ).fetchone()[0]
            losses = db.execute(
                "SELECT COUNT(*) FROM simulated_trades WHERE CAST(net_pnl AS REAL)<0"
            ).fetchone()[0]
            by_ticker = [dict(row) for row in db.execute(
                """SELECT ticker,COUNT(*) AS trades,ROUND(SUM(CAST(net_pnl AS REAL)),2) AS pnl
                   FROM simulated_trades GROUP BY ticker ORDER BY pnl DESC LIMIT 10"""
            )]
            daily = [dict(row) for row in db.execute(
                """SELECT substr(executed_at,1,10) AS day,ROUND(SUM(CAST(net_pnl AS REAL)),2) AS pnl
                   FROM simulated_trades GROUP BY day ORDER BY day"""
            )]
        completed = wins + losses
        return {
            "opportunities": opportunity_count,
            "active_opportunities": active_count,
            "trades": trade_count,
            "executed_trades": executed_count,
            "net_pnl": round(float(pnl), 2),
            "costs": round(float(costs), 2),
            "win_rate": round((wins / completed * 100) if completed else 0, 2),
            "execution_rate": round((executed_count / trade_count * 100) if trade_count else 0, 2),
            "by_ticker": by_ticker,
            "daily": daily,
        }

    def export_rows(self, kind: str) -> tuple[list[str], list[dict[str, Any]]]:
        table_map = {
            "opportunities": "opportunities",
            "trades": "simulated_trades",
            "quotes": "quote_events",
        }
        table = table_map.get(kind)
        if table is None:
            raise ValueError("Unsupported export")
        with self.connection() as db:
            rows = [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid DESC LIMIT 50000")]
        return (list(rows[0].keys()) if rows else [], rows)
