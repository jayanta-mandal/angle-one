import threading
import time
from datetime import datetime, timezone
from threading import RLock
from typing import Any, Callable

from .config import settings
from .database import db


def _paise_to_rupees(raw_val: Any) -> float | None:
    if raw_val is None:
        return None
    try:
        val = float(raw_val)
    except (TypeError, ValueError):
        return None
    if val <= 0:
        return None
    return round(val / 100.0, 2)


def normalize_ws_tick(raw: dict[str, Any]) -> dict[str, Any] | None:
    """
    Validate and normalize a SmartWebSocketV2 binary packet.
    Rejects missing, zero, or negative LTP and corrects paise scaling.
    """
    if not isinstance(raw, dict):
        return None
    token = str(raw.get("token") or "").strip()
    if not token:
        return None

    ltp = _paise_to_rupees(raw.get("last_traded_price"))
    if ltp is None or ltp <= 0:
        return None

    exch_ts_ms = raw.get("exchange_timestamp")
    try:
        exch_ts = int(exch_ts_ms)
    except (TypeError, ValueError):
        exch_ts = 0

    best_bid = None
    best_ask = None
    bid_qty = 0
    ask_qty = 0

    # Note: smartapi-python SmartWebSocketV2 swaps best_5_buy_data and best_5_sell_data in _parse_binary_data.
    # Check both arrays and enforce bid <= ask sanity before trusting top-of-book depth.
    raw_buy = raw.get("best_5_buy_data") or []
    raw_sell = raw.get("best_5_sell_data") or []
    cand_a = [(_paise_to_rupees(x.get("price")), int(x.get("quantity") or 0)) for x in raw_buy if _paise_to_rupees(x.get("price"))]
    cand_b = [(_paise_to_rupees(x.get("price")), int(x.get("quantity") or 0)) for x in raw_sell if _paise_to_rupees(x.get("price"))]

    if cand_a and cand_b:
        top_a_p, top_a_q = cand_a[0]
        top_b_p, top_b_q = cand_b[0]
        if top_a_p <= top_b_p:
            best_bid, bid_qty = top_a_p, top_a_q
            best_ask, ask_qty = top_b_p, top_b_q
        elif top_b_p < top_a_p:
            # Handle SDK buy/sell swap cleanly by selecting bid < ask
            best_bid, bid_qty = top_b_p, top_b_q
            best_ask, ask_qty = top_a_p, top_a_q

    volume = raw.get("volume_trade_for_the_day")
    oi = raw.get("open_interest")
    oi_chg_pct = raw.get("open_interest_change_percentage")

    return {
        "token": token,
        "exchange_type": raw.get("exchange_type"),
        "ltp": ltp,
        "volume": int(volume) if volume is not None and int(volume) >= 0 else None,
        "oi": int(oi) if oi is not None and int(oi) >= 0 else None,
        "oi_change_pct": float(oi_chg_pct) / 100.0 if oi_chg_pct is not None else None,
        "open": _paise_to_rupees(raw.get("open_price_of_the_day")),
        "high": _paise_to_rupees(raw.get("high_price_of_the_day")),
        "low": _paise_to_rupees(raw.get("low_price_of_the_day")),
        "prev_close": _paise_to_rupees(raw.get("closed_price")),
        "bid": best_bid,
        "ask": best_ask,
        "bid_qty": bid_qty,
        "ask_qty": ask_qty,
        "exchange_timestamp_ms": exch_ts,
        "received_at": datetime.now(timezone.utc).isoformat(),
        "received_monotonic": time.monotonic(),
    }


class WebSocketManager:
    """
    Manages Angel One SmartWebSocketV2 connection, heartbeats, automatic reconnection,
    stale-feed detection, and validated tick storage.
    """

    def __init__(self) -> None:
        self._lock = RLock()
        self._sws: Any = None
        self._thread: threading.Thread | None = None
        self._connected = False
        self._running = False
        self._reconnect_attempts = 0
        self._last_tick_mono: float | None = None
        self._last_tick_iso: str | None = None
        self._last_error: str | None = None
        self._subscriptions: list[dict[str, Any]] = []
        self._ticks: dict[str, dict[str, Any]] = {}
        self._on_tick_callback: Callable[[dict[str, Any]], None] | None = None

    def set_on_tick(self, callback: Callable[[dict[str, Any]], None]) -> None:
        self._on_tick_callback = callback

    def start(
        self,
        auth_token: str,
        api_key: str,
        client_code: str,
        feed_token: str,
        subscriptions: list[dict[str, Any]],
    ) -> None:
        if not subscriptions:
            raise ValueError("Cannot start WebSocket feed without verified instrument subscriptions")

        from SmartApi.smartWebSocketV2 import SmartWebSocketV2

        with self._lock:
            self.stop()
            self._subscriptions = subscriptions
            self._running = True
            self._connected = False
            self._last_error = None
            self._reconnect_attempts = 0

        def _run_loop() -> None:
            backoff = 2
            while self._running:
                try:
                    sws = SmartWebSocketV2(
                        auth_token=auth_token,
                        api_key=api_key,
                        client_code=client_code,
                        feed_token=feed_token,
                        max_retry_attempt=3,
                        retry_strategy=1,
                        retry_delay=5,
                    )

                    def on_open(wsapp: Any) -> None:
                        with self._lock:
                            self._connected = True
                            self._reconnect_attempts = 0
                            self._last_error = None
                        try:
                            # Mode 3 = SNAP_QUOTE (includes LTP, OHLC, Volume, OI, Best-5 Bid/Ask)
                            sws.subscribe("ai_signal01", SmartWebSocketV2.SNAP_QUOTE, self._subscriptions)
                            db.log_event("INFO", "websocket", "SmartWebSocketV2 connected & subscribed")
                        except Exception as sub_exc:
                            with self._lock:
                                self._last_error = str(sub_exc)
                            db.log_event("ERROR", "websocket", f"Subscription failed: {sub_exc}")

                    def on_data(wsapp: Any, message: Any) -> None:
                        normalized = normalize_ws_tick(message)
                        if not normalized:
                            return
                        with self._lock:
                            self._ticks[normalized["token"]] = normalized
                            self._last_tick_mono = normalized["received_monotonic"]
                            self._last_tick_iso = normalized["received_at"]
                        if self._on_tick_callback:
                            try:
                                self._on_tick_callback(normalized)
                            except Exception:
                                pass

                    def on_error(*args: Any) -> None:
                        err_text = " | ".join(str(a) for a in args if a)
                        with self._lock:
                            self._connected = False
                            self._last_error = err_text or "WebSocket error"
                        db.log_event("WARNING", "websocket", f"WebSocket error: {self._last_error}")

                    def on_close(wsapp: Any, *args: Any) -> None:
                        with self._lock:
                            self._connected = False
                        db.log_event("WARNING", "websocket", "WebSocket connection closed")

                    sws.on_open = on_open
                    sws.on_data = on_data
                    sws.on_error = on_error
                    sws.on_close = on_close

                    with self._lock:
                        self._sws = sws

                    sws.connect()
                except Exception as exc:
                    with self._lock:
                        self._connected = False
                        self._last_error = str(exc)
                        self._reconnect_attempts += 1
                    db.log_event("ERROR", "websocket", f"WebSocket loop exception: {exc}")

                if not self._running:
                    break
                time.sleep(backoff)
                backoff = min(backoff * 2, 30)

        self._thread = threading.Thread(target=_run_loop, name="smartapi-ws-v2", daemon=True)
        self._thread.start()

    def update_subscriptions(self, subscriptions: list[dict[str, Any]]) -> None:
        with self._lock:
            self._subscriptions = subscriptions
            if self._sws and self._connected:
                try:
                    self._sws.subscribe("ai_signal02", 3, subscriptions)
                except Exception as exc:
                    db.log_event("WARNING", "websocket", f"Dynamic subscribe failed: {exc}")

    def stop(self) -> None:
        with self._lock:
            self._running = False
            self._connected = False
            if self._sws:
                try:
                    self._sws.close_connection()
                except Exception:
                    pass
                self._sws = None

    def get_tick(self, token: str) -> dict[str, Any] | None:
        with self._lock:
            t = self._ticks.get(str(token))
            if not t:
                return None
            age = time.monotonic() - t["received_monotonic"]
            copy = dict(t)
            copy["age_seconds"] = round(age, 2)
            copy["is_stale"] = age > settings.stale_feed_seconds
            return copy

    def inject_verified_quote_tick(self, tick: dict[str, Any]) -> None:
        """Store a verified REST market quote tick when WebSocket packet hasn't arrived yet."""
        if not tick.get("token") or not tick.get("ltp") or float(tick["ltp"]) <= 0:
            return
        with self._lock:
            now_mono = time.monotonic()
            now_iso = datetime.now(timezone.utc).isoformat()
            tick_copy = dict(tick)
            tick_copy["received_monotonic"] = now_mono
            tick_copy["received_at"] = tick_copy.get("received_at") or now_iso
            self._ticks[str(tick_copy["token"])] = tick_copy
            self._last_tick_mono = now_mono
            self._last_tick_iso = now_iso

    def status(self) -> dict[str, Any]:
        with self._lock:
            age = (
                round(time.monotonic() - self._last_tick_mono, 2)
                if self._last_tick_mono is not None
                else None
            )
            stale = age is None or age > settings.stale_feed_seconds
            return {
                "running": self._running,
                "connected": self._connected,
                "feed_live": bool(self._running and not stale),
                "stale": stale,
                "heartbeat_age_seconds": age,
                "last_tick_at": self._last_tick_iso,
                "reconnect_attempts": self._reconnect_attempts,
                "subscribed_tokens": sum(len(x.get("tokens", [])) for x in self._subscriptions),
                "last_error": self._last_error,
            }


ws_manager = WebSocketManager()
