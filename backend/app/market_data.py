import json
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from threading import RLock
from typing import Any
from zoneinfo import ZoneInfo

from .config import settings
from .database import db
from .instrument_master import instrument_master
from .market_store import replace_snapshot, set_demo_mode_note
from .option_chain import build_option_chain
from .smartapi_auth import auth_manager
from .websocket_manager import ws_manager

IST = ZoneInfo("Asia/Kolkata")

# Default NSE/BSE market holidays (YYYY-MM-DD); extensible via backend/data/exchange_holidays.json
DEFAULT_EXCHANGE_HOLIDAYS = {
    "2025-01-26", "2025-02-26", "2025-03-14", "2025-03-31", "2025-04-10",
    "2025-04-14", "2025-04-18", "2025-05-01", "2025-08-15", "2025-08-27",
    "2025-10-02", "2025-10-21", "2025-10-22", "2025-11-05", "2025-12-25",
    "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31", "2026-04-03",
    "2026-04-14", "2026-05-01", "2026-05-28", "2026-06-26", "2026-09-14",
    "2026-10-02", "2026-10-20", "2026-11-08", "2026-11-10", "2026-11-24",
    "2026-12-25",
}


class RateLimiter:
    """Thread-safe minimum-interval rate limiter for SmartAPI REST calls."""

    def __init__(self, min_interval_seconds: float = 0.4) -> None:
        self.min_interval = min_interval_seconds
        self._lock = RLock()
        self._last_call = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_call
            if elapsed < self.min_interval:
                time.sleep(self.min_interval - elapsed)
            self._last_call = time.monotonic()


def load_exchange_holidays() -> set[str]:
    holidays = set(DEFAULT_EXCHANGE_HOLIDAYS)
    path = Path(settings.exchange_holidays_path)
    if path.exists():
        try:
            extra = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(extra, list):
                holidays.update(str(d).strip() for d in extra)
        except Exception:
            pass
    return holidays


def validate_market_session(now_dt: datetime | None = None) -> dict[str, Any]:
    """Validate whether NSE/BSE intraday trading session is open in IST."""
    now = now_dt.astimezone(IST) if now_dt else datetime.now(IST)
    date_str = now.strftime("%Y-%m-%d")
    holidays = load_exchange_holidays()

    is_weekend = now.weekday() >= 5
    is_holiday = date_str in holidays
    hm = now.hour * 60 + now.minute

    market_open_min = 9 * 60 + 15
    signal_start_min = 9 * 60 + 20  # Wait for initial 5m opening candle
    new_entry_cutoff_min = 15 * 60 + 0  # Avoid late-day theta traps
    square_off_min = 15 * 60 + 15
    market_close_min = 15 * 60 + 30

    if is_weekend:
        status = "CLOSED_WEEKEND"
        tradable = False
        reason = "Exchange closed (weekend)"
    elif is_holiday:
        status = "CLOSED_HOLIDAY"
        tradable = False
        reason = f"Exchange holiday ({date_str})"
    elif hm < market_open_min:
        status = "PRE_MARKET"
        tradable = False
        reason = "Market has not opened yet (opens 09:15 IST)"
    elif hm < signal_start_min:
        status = "OPENING_RANGE_FORMING"
        tradable = False
        reason = "Opening 5-minute range forming (signals begin 09:20 IST)"
    elif hm <= new_entry_cutoff_min:
        status = "LIVE_SESSION"
        tradable = True
        reason = "Regular intraday option-buying session active"
    elif hm <= market_close_min:
        status = "NO_NEW_ENTRIES_NEAR_CLOSE"
        tradable = False
        reason = "Past 15:00 IST new-entry cutoff; intraday square-off window active"
    else:
        status = "POST_MARKET"
        tradable = False
        reason = "Exchange closed (post 15:30 IST)"

    return {
        "session_date": date_str,
        "ist_time": now.strftime("%H:%M:%S IST"),
        "is_weekend": is_weekend,
        "is_holiday": is_holiday,
        "status": status,
        "new_signals_allowed": tradable,
        "square_off_warning": hm >= square_off_min and hm <= market_close_min and not is_weekend and not is_holiday,
        "reason": reason,
    }


def validate_candles(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reject malformed, NaN, negative, or out-of-range OHLCV candles and sort chronologically."""
    valid: list[dict[str, Any]] = []
    for r in rows:
        try:
            o = float(r["open"])
            h = float(r["high"])
            l = float(r["low"])
            c = float(r["close"])
            v = float(r.get("volume") or 0.0)
            t = str(r["time"]).strip()
        except (KeyError, TypeError, ValueError):
            continue
        if not t or min(o, h, l, c) <= 0 or v < 0:
            continue
        if h < max(o, c) or l > min(o, c) or h < l:
            continue
        valid.append({"time": t, "open": o, "high": h, "low": l, "close": c, "volume": v})
    valid.sort(key=lambda x: x["time"])
    return valid


class MarketDataService:
    """
    Coordinates live SmartAPI quotes, WebSocket V2 ticks, historical OHLCV candles,
    and option chain snapshots for NIFTY and SENSEX.
    Never fabricates live prices or simulates a live feed when SmartAPI is offline.
    """

    INTERVAL_MAP = {
        "1m": "ONE_MINUTE",
        "5m": "FIVE_MINUTE",
        "15m": "FIFTEEN_MINUTE",
    }

    def __init__(self) -> None:
        self._lock = RLock()
        self._rate_limiter = RateLimiter(min_interval_seconds=0.45)
        self._poll_thread: threading.Thread | None = None
        self._polling = False
        self._candles: dict[str, dict[str, list[dict[str, Any]]]] = {
            "NIFTY": {"1m": [], "5m": [], "15m": []},
            "SENSEX": {"1m": [], "5m": [], "15m": []},
        }
        self._option_chains: dict[str, dict[str, Any]] = {}
        self._previous_oi: dict[str, int] = {}
        self._last_sync_at: str | None = None
        self._last_error: str | None = None

    def get_feed_state(self) -> dict[str, Any]:
        auth_state = auth_manager.get_status()
        ws_state = ws_manager.status()
        session = validate_market_session()
        is_live = bool(auth_state["authenticated"] and ws_state["feed_live"])
        return {
            "feed_status": "LIVE" if is_live else "FEED OFFLINE",
            "is_live": is_live,
            "authenticated": auth_state["authenticated"],
            "websocket": ws_state,
            "market_session": session,
            "instrument_master": instrument_master.status(),
            "last_sync_at": self._last_sync_at,
            "last_error": self._last_error,
        }

    def start_live_pipeline(self) -> dict[str, Any]:
        """
        Phase 1 -> 2 -> 3 startup:
        1. Ensure SmartAPI session is authenticated.
        2. Download/validate Angel One instrument master.
        3. Resolve NIFTY & SENSEX spot tokens + ATM option tokens.
        4. Fetch initial historical candles (1m, 5m, 15m) & REST quote baseline.
        5. Start SmartWebSocketV2 live stream and background option-chain sync.
        """
        sess = auth_manager.get_session()
        if not sess:
            auth_manager.login()
            sess = auth_manager.get_session()
        if not sess:
            raise RuntimeError("SmartAPI session unavailable")

        master_status = instrument_master.refresh(force=False)
        nifty_idx = instrument_master.resolve_index_instrument("NIFTY")
        sensex_idx = instrument_master.resolve_index_instrument("SENSEX")
        if not nifty_idx or not sensex_idx:
            raise RuntimeError("Could not resolve NIFTY or SENSEX spot token from official instrument master")

        # Baseline REST quote for spots so we know ATM strikes before subscribing options
        self._refresh_spot_quotes_rest(sess.client, nifty_idx, sensex_idx)
        self._refresh_historical_candles(sess.client, nifty_idx, sensex_idx)

        nifty_spot = self._get_spot_ltp("NIFTY", nifty_idx["token"])
        sensex_spot = self._get_spot_ltp("SENSEX", sensex_idx["token"])

        nifty_opts = instrument_master.get_option_contracts("NIFTY", spot_price=nifty_spot, strikes_around_atm=6)
        sensex_opts = instrument_master.get_option_contracts("SENSEX", spot_price=sensex_spot, strikes_around_atm=6)

        # Build WebSocket subscriptions grouped by exchangeType (max 50 tokens per SNAP_QUOTE safety)
        subs: list[dict[str, Any]] = [
            {"exchangeType": nifty_idx["exchange_type"], "tokens": [nifty_idx["token"]]},
            {"exchangeType": sensex_idx["exchange_type"], "tokens": [sensex_idx["token"]]},
        ]
        nfo_tokens = [c["token"] for c in nifty_opts][:20]
        bfo_tokens = [c["token"] for c in sensex_opts][:20]
        if nfo_tokens:
            subs.append({"exchangeType": 2, "tokens": nfo_tokens})
        if bfo_tokens:
            subs.append({"exchangeType": 4, "tokens": bfo_tokens})

        ws_manager.start(
            auth_token=sess.jwt_token,
            api_key=settings.angel_api_key.strip(),
            client_code=settings.angel_client_code.strip(),
            feed_token=sess.feed_token,
            subscriptions=subs,
        )

        self._refresh_option_chains(sess.client, nifty_idx, sensex_idx)
        self._start_background_sync(nifty_idx, sensex_idx)
        self._sync_snapshot_store()
        return self.get_feed_state()

    def _start_background_sync(self, nifty_idx: dict[str, Any], sensex_idx: dict[str, Any]) -> None:
        if self._polling and self._poll_thread and self._poll_thread.is_alive():
            return
        self._polling = True

        def _loop() -> None:
            tick_counter = 0
            while self._polling:
                time.sleep(5)
                sess = auth_manager.get_session()
                if not sess:
                    continue
                try:
                    tick_counter += 1
                    self._refresh_option_chains(sess.client, nifty_idx, sensex_idx)
                    if tick_counter % 6 == 0:  # Every ~30s refresh rolling historical candles
                        self._refresh_historical_candles(sess.client, nifty_idx, sensex_idx)
                    self._sync_snapshot_store()
                except Exception as exc:
                    with self._lock:
                        self._last_error = str(exc)
                    db.log_event("WARNING", "market_data", f"Background sync warning: {exc}")

        self._poll_thread = threading.Thread(target=_loop, name="market-data-sync", daemon=True)
        self._poll_thread.start()

    def stop(self) -> None:
        self._polling = False
        ws_manager.stop()
        set_demo_mode_note("FEED OFFLINE: live feed stopped.")

    def _refresh_spot_quotes_rest(
        self, client: Any, nifty_idx: dict[str, Any], sensex_idx: dict[str, Any]
    ) -> None:
        self._rate_limiter.wait()
        res = client.getMarketData(
            "FULL",
            {
                nifty_idx["exch_seg"]: [nifty_idx["token"]],
                sensex_idx["exch_seg"]: [sensex_idx["token"]],
            },
        )
        if not res or not res.get("status"):
            return
        for row in (res.get("data") or {}).get("fetched") or []:
            tok = str(row.get("symbolToken") or "")
            ltp = float(row.get("ltp") or 0)
            if tok and ltp > 0:
                ws_manager.inject_verified_quote_tick(
                    {
                        "token": tok,
                        "ltp": ltp,
                        "open": row.get("open"),
                        "high": row.get("high"),
                        "low": row.get("low"),
                        "prev_close": row.get("close"),
                        "volume": row.get("tradeVolume"),
                    }
                )

    def _refresh_historical_candles(
        self, client: Any, nifty_idx: dict[str, Any], sensex_idx: dict[str, Any]
    ) -> None:
        now_ist = datetime.now(IST)
        for index_name, inst in (("NIFTY", nifty_idx), ("SENSEX", sensex_idx)):
            for tf, api_interval in self.INTERVAL_MAP.items():
                lookback_days = 3 if tf == "1m" else (7 if tf == "5m" else 15)
                from_dt = (now_ist - timedelta(days=lookback_days)).strftime("%Y-%m-%d 09:15")
                to_dt = now_ist.strftime("%Y-%m-%d %H:%M")
                self._rate_limiter.wait()
                try:
                    resp = client.getCandleData(
                        {
                            "exchange": inst["exch_seg"],
                            "symboltoken": inst["token"],
                            "interval": api_interval,
                            "fromdate": from_dt,
                            "todate": to_dt,
                        }
                    )
                    raw_rows = (resp or {}).get("data") or []
                    parsed = [
                        {
                            "time": row[0],
                            "open": row[1],
                            "high": row[2],
                            "low": row[3],
                            "close": row[4],
                            "volume": row[5] if len(row) > 5 else 0,
                        }
                        for row in raw_rows
                        if isinstance(row, (list, tuple)) and len(row) >= 5
                    ]
                    clean = validate_candles(parsed)
                    if clean:
                        with self._lock:
                            self._candles[index_name][tf] = clean[-300:]
                        db.upsert_candles(index_name, tf, clean[-300:])
                except Exception as exc:
                    db.log_event("WARNING", "market_data", f"Candle fetch failed {index_name} {tf}: {exc}")

    def _refresh_option_chains(
        self, client: Any, nifty_idx: dict[str, Any], sensex_idx: dict[str, Any]
    ) -> None:
        for index_name, idx_inst in (("NIFTY", nifty_idx), ("SENSEX", sensex_idx)):
            spot = self._get_spot_ltp(index_name, idx_inst["token"])
            if not spot:
                continue
            contracts = instrument_master.get_option_contracts(index_name, spot_price=spot, strikes_around_atm=6)
            if not contracts:
                continue
            exch_seg = contracts[0]["exch_seg"]
            tokens = [c["token"] for c in contracts]

            quotes_by_token: dict[str, dict[str, Any]] = {}
            # First merge fresh WebSocket ticks
            for c in contracts:
                tick = ws_manager.get_tick(c["token"])
                if tick and not tick["is_stale"]:
                    quotes_by_token[c["token"]] = tick

            # Fetch REST FULL quotes in chunks of 50 to get verified depth/OI/volume
            for i in range(0, len(tokens), 45):
                chunk = tokens[i : i + 45]
                self._rate_limiter.wait()
                try:
                    resp = client.getMarketData("FULL", {exch_seg: chunk})
                    for row in ((resp or {}).get("data") or {}).get("fetched") or []:
                        tok = str(row.get("symbolToken") or "")
                        ltp = float(row.get("ltp") or 0)
                        if not tok or ltp <= 0:
                            continue
                        depth = row.get("depth") or {}
                        buys = depth.get("buy") or []
                        sells = depth.get("sell") or []
                        bid = float(buys[0]["price"]) if buys and float(buys[0].get("price") or 0) > 0 else None
                        ask = float(sells[0]["price"]) if sells and float(sells[0].get("price") or 0) > 0 else None
                        oi = int(row.get("opnInterest") or 0) if row.get("opnInterest") is not None else None
                        vol = int(row.get("tradeVolume") or 0) if row.get("tradeVolume") is not None else None
                        quote = {
                            "token": tok,
                            "ltp": ltp,
                            "bid": bid,
                            "ask": ask,
                            "oi": oi,
                            "volume": vol,
                        }
                        if tok not in self._previous_oi and oi is not None:
                            self._previous_oi[tok] = oi
                        quotes_by_token[tok] = quote
                        ws_manager.inject_verified_quote_tick(quote)
                except Exception as exc:
                    db.log_event("WARNING", "option_chain", f"REST quote error {index_name}: {exc}")

            # Try Angel One optionGreek API
            broker_greeks: dict[str, dict[str, Any]] = {}
            expiry = contracts[0]["expiry"]
            try:
                self._rate_limiter.wait()
                g_res = client.optionGreek({"name": index_name, "expirydate": expiry})
                for g in (g_res or {}).get("data") or []:
                    key = f"{float(g.get('strikePrice', 0))}_{g.get('optionType', '')}"
                    broker_greeks[key] = g
            except Exception:
                pass

            chain = build_option_chain(
                index_name=index_name,
                spot_price=spot,
                quotes_by_token=quotes_by_token,
                broker_greeks_by_symbol=broker_greeks,
                previous_oi_by_token=self._previous_oi,
                expiry=expiry,
                strikes_around_atm=6,
            )
            with self._lock:
                self._option_chains[index_name] = chain
                self._last_sync_at = datetime.now(IST).isoformat()

    def _get_spot_ltp(self, index_name: str, token: str) -> float | None:
        tick = ws_manager.get_tick(token)
        if tick and not tick["is_stale"] and tick.get("ltp"):
            return float(tick["ltp"])
        with self._lock:
            candles = self._candles.get(index_name, {}).get("5m") or []
            if candles:
                return float(candles[-1]["close"])
        return None

    def get_candles(self, symbol: str, interval: str = "5m") -> list[dict[str, Any]]:
        sym = symbol.strip().upper()
        with self._lock:
            rows = list(self._candles.get(sym, {}).get(interval, []))
        if rows:
            return rows
        return db.get_candles(sym, interval, limit=300)

    def get_option_chain(self, symbol: str) -> dict[str, Any]:
        sym = symbol.strip().upper()
        with self._lock:
            chain = self._option_chains.get(sym)
        if chain:
            return chain
        return build_option_chain(sym, spot_price=None, quotes_by_token={})

    def _sync_snapshot_store(self) -> None:
        feed = self.get_feed_state()
        nifty_inst = instrument_master.resolve_index_instrument("NIFTY") if instrument_master.status()["loaded"] else None
        sensex_inst = instrument_master.resolve_index_instrument("SENSEX") if instrument_master.status()["loaded"] else None

        nifty_tick = ws_manager.get_tick(nifty_inst["token"]) if nifty_inst else None
        sensex_tick = ws_manager.get_tick(sensex_inst["token"]) if sensex_inst else None

        indices = {}
        if nifty_tick:
            indices["NIFTY"] = {
                "ltp": nifty_tick["ltp"],
                "open": nifty_tick.get("open"),
                "high": nifty_tick.get("high"),
                "low": nifty_tick.get("low"),
                "prev_close": nifty_tick.get("prev_close"),
                "stale": nifty_tick["is_stale"],
            }
        if sensex_tick:
            indices["SENSEX"] = {
                "ltp": sensex_tick["ltp"],
                "open": sensex_tick.get("open"),
                "high": sensex_tick.get("high"),
                "low": sensex_tick.get("low"),
                "prev_close": sensex_tick.get("prev_close"),
                "stale": sensex_tick["is_stale"],
            }

        combined_options: list[dict[str, Any]] = []
        for idx in ("NIFTY", "SENSEX"):
            chain = self.get_option_chain(idx)
            for c in chain.get("contracts", []):
                combined_options.append(
                    {
                        "symbol": c["symbol"],
                        "strike": c["strike"],
                        "option_type": c["option_type"],
                        "expiry": c["expiry"],
                        "ltp": c["ltp"],
                        "volume": c["volume"],
                        "oi": c["oi"],
                        "bid": c["bid"],
                        "ask": c["ask"],
                    }
                )

        candles_5m = {
            "NIFTY": self.get_candles("NIFTY", "5m")[-120:],
            "SENSEX": self.get_candles("SENSEX", "5m")[-120:],
        }

        notes = []
        if not feed["is_live"]:
            notes.append("FEED OFFLINE: Connect and verify live Angel One SmartAPI stream before live signals.")
        if not feed["market_session"]["new_signals_allowed"]:
            notes.append(f"Session status: {feed['market_session']['reason']}")

        replace_snapshot(
            {
                "mode": "live" if feed["is_live"] else "offline",
                "updated_at": datetime.now(IST).isoformat(),
                "indices": indices,
                "candles": candles_5m,
                "options": combined_options,
                "notes": notes,
            }
        )


market_data_service = MarketDataService()
