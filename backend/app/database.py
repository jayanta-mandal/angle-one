import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any
from zoneinfo import ZoneInfo

from .config import settings

IST = ZoneInfo("Asia/Kolkata")


def now_ist_iso() -> str:
    return datetime.now(IST).isoformat()


def today_ist_str() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d")


class TradingDatabase:
    """Thread-safe SQLite persistence for candles, signals, paper trades, risk state, and logs."""

    def __init__(self, db_path: str | None = None):
        self.db_path = Path(db_path or settings.sqlite_db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._init_schema()

    @contextmanager
    def _conn(self):
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=15.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS system_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    level TEXT NOT NULL,
                    component TEXT NOT NULL,
                    message TEXT NOT NULL,
                    details_json TEXT
                );

                CREATE TABLE IF NOT EXISTS candles (
                    symbol TEXT NOT NULL,
                    interval TEXT NOT NULL,
                    candle_time TEXT NOT NULL,
                    open REAL NOT NULL,
                    high REAL NOT NULL,
                    low REAL NOT NULL,
                    close REAL NOT NULL,
                    volume REAL NOT NULL DEFAULT 0,
                    PRIMARY KEY (symbol, interval, candle_time)
                );

                CREATE TABLE IF NOT EXISTS signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    signal_uid TEXT UNIQUE NOT NULL,
                    dedup_key TEXT NOT NULL,
                    index_name TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    option_symbol TEXT,
                    strike_price REAL,
                    expiry TEXT,
                    current_premium REAL,
                    suggested_entry REAL,
                    stop_loss REAL,
                    target_1 REAL,
                    target_2 REAL,
                    lot_size INTEGER,
                    total_investment REAL,
                    max_estimated_loss REAL,
                    potential_gross_profit REAL,
                    estimated_net_profit REAL,
                    risk_reward_ratio REAL,
                    confidence_score REAL,
                    signal_timestamp TEXT NOT NULL,
                    signal_expiry_time TEXT,
                    reason TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    session_date TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_signals_dedup ON signals(dedup_key, signal_timestamp);

                CREATE TABLE IF NOT EXISTS paper_trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    signal_uid TEXT,
                    mode TEXT NOT NULL DEFAULT 'paper',
                    index_name TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    option_symbol TEXT NOT NULL,
                    instrument_token TEXT,
                    strike_price REAL NOT NULL,
                    option_type TEXT NOT NULL,
                    expiry TEXT NOT NULL,
                    lot_size INTEGER NOT NULL,
                    entry_price REAL NOT NULL,
                    stop_loss REAL NOT NULL,
                    target_1 REAL NOT NULL,
                    target_2 REAL NOT NULL,
                    exit_price REAL,
                    status TEXT NOT NULL DEFAULT 'OPEN',
                    gross_pnl REAL NOT NULL DEFAULT 0,
                    charges REAL NOT NULL DEFAULT 0,
                    net_pnl REAL NOT NULL DEFAULT 0,
                    session_date TEXT NOT NULL,
                    opened_at TEXT NOT NULL,
                    closed_at TEXT,
                    exit_reason TEXT,
                    notes TEXT
                );

                CREATE TABLE IF NOT EXISTS daily_risk_state (
                    session_date TEXT PRIMARY KEY,
                    starting_capital REAL NOT NULL,
                    realised_pnl REAL NOT NULL DEFAULT 0,
                    unrealised_pnl REAL NOT NULL DEFAULT 0,
                    trades_taken INTEGER NOT NULL DEFAULT 0,
                    open_positions INTEGER NOT NULL DEFAULT 0,
                    locked_out INTEGER NOT NULL DEFAULT 0,
                    lock_reason TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS backtest_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    index_name TEXT NOT NULL,
                    regime TEXT NOT NULL,
                    candles_tested INTEGER NOT NULL,
                    total_trades INTEGER NOT NULL,
                    win_rate REAL NOT NULL,
                    profit_factor REAL NOT NULL,
                    max_drawdown REAL NOT NULL,
                    expectancy REAL NOT NULL,
                    net_pnl REAL NOT NULL,
                    result_json TEXT NOT NULL
                );
                """
            )

    def log_event(
        self, level: str, component: str, message: str, details: dict[str, Any] | None = None
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO system_events (created_at, level, component, message, details_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    now_ist_iso(),
                    level.upper(),
                    component,
                    message,
                    json.dumps(details) if details else None,
                ),
            )

    def get_recent_events(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, created_at, level, component, message, details_json "
                "FROM system_events ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        result = []
        for r in rows:
            item = dict(r)
            if item["details_json"]:
                try:
                    item["details"] = json.loads(item["details_json"])
                except json.JSONDecodeError:
                    item["details"] = None
            else:
                item["details"] = None
            item.pop("details_json", None)
            result.append(item)
        return result

    def upsert_candles(self, symbol: str, interval: str, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        with self._conn() as conn:
            conn.executemany(
                """
                INSERT INTO candles (symbol, interval, candle_time, open, high, low, close, volume)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol, interval, candle_time) DO UPDATE SET
                    open = excluded.open,
                    high = excluded.high,
                    low = excluded.low,
                    close = excluded.close,
                    volume = excluded.volume
                """,
                [
                    (
                        symbol.upper(),
                        interval,
                        str(r["time"]),
                        float(r["open"]),
                        float(r["high"]),
                        float(r["low"]),
                        float(r["close"]),
                        float(r.get("volume", 0.0)),
                    )
                    for r in rows
                ],
            )
        return len(rows)

    def get_candles(self, symbol: str, interval: str, limit: int = 300) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT candle_time AS time, open, high, low, close, volume
                FROM candles
                WHERE symbol = ? AND interval = ?
                ORDER BY candle_time DESC
                LIMIT ?
                """,
                (symbol.upper(), interval, limit),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def has_recent_signal(self, dedup_key: str, cooldown_seconds: int) -> bool:
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT signal_timestamp FROM signals
                WHERE dedup_key = ?
                ORDER BY id DESC LIMIT 1
                """,
                (dedup_key,),
            ).fetchone()
        if not row:
            return False
        try:
            prev_dt = datetime.fromisoformat(row["signal_timestamp"])
            now_dt = datetime.now(IST) if prev_dt.tzinfo else datetime.now(timezone.utc).replace(tzinfo=None)
            return (now_dt - prev_dt).total_seconds() < cooldown_seconds
        except Exception:
            return False

    def save_signal(self, signal_payload: dict[str, Any], dedup_key: str) -> None:
        session_date = signal_payload.get("signal_timestamp", now_ist_iso())[:10]
        with self._conn() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO signals (
                    signal_uid, dedup_key, index_name, decision, option_symbol,
                    strike_price, expiry, current_premium, suggested_entry, stop_loss,
                    target_1, target_2, lot_size, total_investment, max_estimated_loss,
                    potential_gross_profit, estimated_net_profit, risk_reward_ratio,
                    confidence_score, signal_timestamp, signal_expiry_time, reason,
                    payload_json, session_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    signal_payload["signal_uid"],
                    dedup_key,
                    signal_payload["index"],
                    signal_payload["decision"],
                    signal_payload.get("option_symbol"),
                    signal_payload.get("strike_price"),
                    signal_payload.get("expiry"),
                    signal_payload.get("current_premium"),
                    signal_payload.get("suggested_entry"),
                    signal_payload.get("stop_loss"),
                    signal_payload.get("target_1"),
                    signal_payload.get("target_2"),
                    signal_payload.get("lot_size"),
                    signal_payload.get("total_investment"),
                    signal_payload.get("max_estimated_loss"),
                    signal_payload.get("potential_gross_profit"),
                    signal_payload.get("estimated_net_profit"),
                    signal_payload.get("risk_reward_ratio"),
                    signal_payload.get("signal_confidence_score"),
                    signal_payload["signal_timestamp"],
                    signal_payload.get("signal_expiry_time"),
                    signal_payload["reason_for_signal"],
                    json.dumps(signal_payload),
                    session_date,
                ),
            )

    def get_signals(self, limit: int = 50, index_name: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT payload_json FROM signals"
        params: list[Any] = []
        if index_name:
            query += " WHERE index_name = ?"
            params.append(index_name.upper())
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with self._conn() as conn:
            rows = conn.execute(query, params).fetchall()
        out = []
        for r in rows:
            try:
                out.append(json.loads(r["payload_json"]))
            except json.JSONDecodeError:
                continue
        return out

    def get_or_init_daily_state(self, session_date: str | None = None) -> dict[str, Any]:
        sdate = session_date or today_ist_str()
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM daily_risk_state WHERE session_date = ?", (sdate,)
            ).fetchone()
            if row:
                return dict(row)
            now = now_ist_iso()
            conn.execute(
                """
                INSERT INTO daily_risk_state (
                    session_date, starting_capital, realised_pnl, unrealised_pnl,
                    trades_taken, open_positions, locked_out, lock_reason, updated_at
                ) VALUES (?, ?, 0, 0, 0, 0, 0, NULL, ?)
                """,
                (sdate, settings.initial_capital, now),
            )
            row = conn.execute(
                "SELECT * FROM daily_risk_state WHERE session_date = ?", (sdate,)
            ).fetchone()
            return dict(row)

    def update_daily_state(self, session_date: str, **fields: Any) -> dict[str, Any]:
        self.get_or_init_daily_state(session_date)
        allowed = {
            "starting_capital",
            "realised_pnl",
            "unrealised_pnl",
            "trades_taken",
            "open_positions",
            "locked_out",
            "lock_reason",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return self.get_or_init_daily_state(session_date)
        updates["updated_at"] = now_ist_iso()
        cols = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [session_date]
        with self._conn() as conn:
            conn.execute(f"UPDATE daily_risk_state SET {cols} WHERE session_date = ?", vals)
        return self.get_or_init_daily_state(session_date)

    def create_trade(self, trade: dict[str, Any]) -> dict[str, Any]:
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO paper_trades (
                    signal_uid, mode, index_name, decision, option_symbol, instrument_token,
                    strike_price, option_type, expiry, lot_size, entry_price, stop_loss,
                    target_1, target_2, status, session_date, opened_at, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?, ?, ?)
                """,
                (
                    trade.get("signal_uid"),
                    trade.get("mode", "paper"),
                    trade["index_name"],
                    trade["decision"],
                    trade["option_symbol"],
                    trade.get("instrument_token"),
                    float(trade["strike_price"]),
                    trade["option_type"],
                    trade["expiry"],
                    int(trade["lot_size"]),
                    float(trade["entry_price"]),
                    float(trade["stop_loss"]),
                    float(trade["target_1"]),
                    float(trade["target_2"]),
                    trade["session_date"],
                    trade.get("opened_at", now_ist_iso()),
                    trade.get("notes", ""),
                ),
            )
            row = conn.execute(
                "SELECT * FROM paper_trades WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
        return dict(row)

    def close_trade(
        self,
        trade_id: int,
        exit_price: float,
        gross_pnl: float,
        charges: float,
        net_pnl: float,
        exit_reason: str,
    ) -> dict[str, Any] | None:
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE paper_trades
                SET exit_price = ?, status = 'CLOSED', gross_pnl = ?, charges = ?,
                    net_pnl = ?, closed_at = ?, exit_reason = ?
                WHERE id = ? AND status = 'OPEN'
                """,
                (
                    float(exit_price),
                    float(gross_pnl),
                    float(charges),
                    float(net_pnl),
                    now_ist_iso(),
                    exit_reason,
                    trade_id,
                ),
            )
            row = conn.execute("SELECT * FROM paper_trades WHERE id = ?", (trade_id,)).fetchone()
        return dict(row) if row else None

    def get_open_trades(self, session_date: str | None = None) -> list[dict[str, Any]]:
        with self._conn() as conn:
            if session_date:
                rows = conn.execute(
                    "SELECT * FROM paper_trades WHERE status = 'OPEN' AND session_date = ? ORDER BY id DESC",
                    (session_date,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM paper_trades WHERE status = 'OPEN' ORDER BY id DESC"
                ).fetchall()
        return [dict(r) for r in rows]

    def get_trades(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM paper_trades ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def get_paper_session_summary(self) -> dict[str, Any]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT session_date, status, net_pnl, gross_pnl, charges FROM paper_trades"
            ).fetchall()
        sessions = sorted({r["session_date"] for r in rows})
        closed = [r for r in rows if r["status"] == "CLOSED"]
        wins = [r for r in closed if r["net_pnl"] > 0]
        losses = [r for r in closed if r["net_pnl"] <= 0]
        total_net = sum(r["net_pnl"] for r in closed)
        return {
            "completed_sessions": len(sessions),
            "target_sessions": 20,
            "ready_for_live_review": len(sessions) >= 20 and total_net > 0,
            "total_trades": len(rows),
            "closed_trades": len(closed),
            "open_trades": len(rows) - len(closed),
            "winning_trades": len(wins),
            "losing_trades": len(losses),
            "win_rate_pct": round((len(wins) / len(closed)) * 100, 2) if closed else 0.0,
            "total_net_pnl": round(total_net, 2),
        }

    def save_backtest_run(self, result: dict[str, Any]) -> int:
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO backtest_runs (
                    created_at, index_name, regime, candles_tested, total_trades,
                    win_rate, profit_factor, max_drawdown, expectancy, net_pnl, result_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now_ist_iso(),
                    result["index_name"],
                    result["regime"],
                    int(result["candles_tested"]),
                    int(result["total_trades"]),
                    float(result["win_rate_pct"]),
                    float(result["profit_factor"]),
                    float(result["max_drawdown"]),
                    float(result["expectancy"]),
                    float(result["net_pnl"]),
                    json.dumps(result),
                ),
            )
            return int(cur.lastrowid)

    def get_backtest_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, created_at, result_json FROM backtest_runs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            try:
                data = json.loads(r["result_json"])
                data["id"] = r["id"]
                data["created_at"] = r["created_at"]
                out.append(data)
            except json.JSONDecodeError:
                continue
        return out


db = TradingDatabase()
