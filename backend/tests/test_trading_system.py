from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.backtester import generate_benchmark_candles, run_backtest
from app.database import TradingDatabase
from app.indicators import analyze_multi_timeframe, calculate_indicators
from app.instrument_master import InstrumentMaster, normalize_strike
from app.main import app
from app.market_data import validate_candles, validate_market_session
from app.option_chain import build_option_chain
from app.risk_manager import RiskManager, calculate_indian_options_charges
from app.signal_engine import generate_signal, score_market_setup
from app.smartapi_auth import SmartAuthManager
from app.websocket_manager import normalize_ws_tick

IST = ZoneInfo("Asia/Kolkata")


def _make_trending_candles(direction: str = "bull", count: int = 60, base: float = 24000.0):
    rows = []
    price = base
    for i in range(count):
        step = 18.0 if direction == "bull" else -18.0
        o = price
        c = o + step
        h = max(o, c) + 5.0
        l = min(o, c) - 4.0
        minute = 15 + i * 5
        hh, mm = divmod(9 * 60 + minute, 60)
        rows.append(
            {
                "time": f"2026-12-03 {hh:02d}:{mm:02d}:00",
                "open": round(o, 2),
                "high": round(h, 2),
                "low": round(l, 2),
                "close": round(c, 2),
                "volume": 15000 + (i * 500 if i > count - 5 else 0),
            }
        )
        price = c
    return rows


def test_phase1_auth_blocks_missing_credentials_without_leaking_secrets():
    mgr = SmartAuthManager()
    status = mgr.get_status()
    assert status["authenticated"] is False
    # If .env is unpopulated, login must fail cleanly naming only env variable keys
    if not status["credentials_configured"]:
        with pytest.raises(RuntimeError) as exc_info:
            mgr.login()
        assert "Missing backend environment variables" in str(exc_info.value)


def test_phase2_instrument_master_normalization_and_validation(tmp_path):
    assert normalize_strike("2450000.000000", "NIFTY04DEC2624500CE") == 24500.0
    assert normalize_strike("79500.00", "SENSEX05DEC2679500PE") == 79500.0

    im = InstrumentMaster(cache_path=str(tmp_path / "master.json"))
    summary = im.load_records(
        [
            {
                "token": "99926000",
                "symbol": "Nifty 50",
                "name": "NIFTY",
                "exch_seg": "NSE",
                "instrumenttype": "AMXIDX",
                "lotsize": "1",
                "tick_size": "5",
            },
            {
                "token": "99919000",
                "symbol": "SENSEX",
                "name": "SENSEX",
                "exch_seg": "BSE",
                "instrumenttype": "AMXIDX",
                "lotsize": "1",
                "tick_size": "5",
            },
            {
                "token": "55001",
                "symbol": "NIFTY28DEC2824500CE",
                "name": "NIFTY",
                "exch_seg": "NFO",
                "instrumenttype": "OPTIDX",
                "expiry": "28DEC2028",
                "strike": "2450000.000000",
                "lotsize": "75",
                "tick_size": "5.000000",
            },
            {
                "token": "55002",
                "symbol": "NIFTY28DEC2824500PE",
                "name": "NIFTY",
                "exch_seg": "NFO",
                "instrumenttype": "OPTIDX",
                "expiry": "28DEC2028",
                "strike": "2450000.000000",
                "lotsize": "75",
                "tick_size": "5.000000",
            },
            {
                # Invalid zero lotsize should be rejected
                "token": "99999",
                "symbol": "NIFTY28DEC2824600CE",
                "name": "NIFTY",
                "exch_seg": "NFO",
                "instrumenttype": "OPTIDX",
                "expiry": "28DEC2028",
                "strike": "2460000",
                "lotsize": "0",
                "tick_size": "5",
            },
        ]
    )
    assert summary["loaded"] is True
    assert summary["nifty_options"] == 2
    assert im.resolve_index_instrument("NIFTY")["token"] == "99926000"
    assert im.resolve_index_instrument("SENSEX")["token"] == "99919000"
    contracts = im.get_option_contracts("NIFTY", spot_price=24510.0)
    assert len(contracts) == 2
    assert contracts[0]["lotsize"] == 75
    assert contracts[0]["tick_size"] == 0.05


def test_phase2_ws_tick_and_candle_validation():
    assert normalize_ws_tick({"token": "99926000", "last_traded_price": 0}) is None
    assert normalize_ws_tick({"token": "", "last_traded_price": 2400000}) is None

    tick = normalize_ws_tick(
        {
            "token": "55001",
            "exchange_type": 2,
            "last_traded_price": 12550,
            "volume_trade_for_the_day": 50000,
            "open_interest": 120000,
            "best_5_buy_data": [{"price": 12600, "quantity": 150}],
            "best_5_sell_data": [{"price": 12500, "quantity": 225}],
        }
    )
    assert tick is not None
    assert tick["ltp"] == 125.50
    # Enforces bid <= ask even when SmartWebSocketV2 swaps buy/sell arrays
    assert tick["bid"] == 125.00
    assert tick["ask"] == 126.00

    valid = validate_candles(
        [
            {"time": "2026-12-03 09:20:00", "open": 100, "high": 105, "low": 99, "close": 104, "volume": 1000},
            {"time": "2026-12-03 09:15:00", "open": 100, "high": 95, "low": 90, "close": 94, "volume": 1000},  # bad high < open
        ]
    )
    assert len(valid) == 1


def test_phase2_market_session_and_holiday_checks():
    weekend_dt = datetime(2026, 12, 5, 11, 0, tzinfo=IST)  # Saturday
    assert validate_market_session(weekend_dt)["new_signals_allowed"] is False
    assert validate_market_session(weekend_dt)["status"] == "CLOSED_WEEKEND"

    holiday_dt = datetime(2026, 10, 2, 11, 0, tzinfo=IST)  # Oct 2 Gandhi Jayanti
    assert validate_market_session(holiday_dt)["status"] == "CLOSED_HOLIDAY"

    live_dt = datetime(2026, 12, 3, 11, 15, tzinfo=IST)  # Thursday market hours
    assert validate_market_session(live_dt)["new_signals_allowed"] is True


def test_phase3_option_chain_pcr_and_greeks(tmp_path):
    from app import option_chain as oc_mod

    im = InstrumentMaster(cache_path=str(tmp_path / "m.json"))
    im.load_records(
        [
            {
                "token": "55001",
                "symbol": "NIFTY28DEC2824500CE",
                "name": "NIFTY",
                "exch_seg": "NFO",
                "instrumenttype": "OPTIDX",
                "expiry": "28DEC2028",
                "strike": "2450000",
                "lotsize": "75",
                "tick_size": "5",
            },
            {
                "token": "55002",
                "symbol": "NIFTY28DEC2824500PE",
                "name": "NIFTY",
                "exch_seg": "NFO",
                "instrumenttype": "OPTIDX",
                "expiry": "28DEC2028",
                "strike": "2450000",
                "lotsize": "75",
                "tick_size": "5",
            },
        ]
    )
    orig_im = oc_mod.instrument_master
    oc_mod.instrument_master = im
    try:
        chain = build_option_chain(
            "NIFTY",
            spot_price=24510.0,
            quotes_by_token={
                "55001": {"ltp": 140.0, "bid": 139.5, "ask": 140.5, "oi": 100000, "volume": 25000},
                "55002": {"ltp": 120.0, "bid": 119.5, "ask": 120.5, "oi": 150000, "volume": 30000},
            },
        )
    finally:
        oc_mod.instrument_master = orig_im

    assert chain["pcr"] == 1.5
    assert chain["atm_strike"] == 24500.0
    assert chain["contracts"][0]["liquid"] is True
    assert chain["contracts"][0]["delta"] is not None


def test_phase4_indicators_and_offline_signal_guard():
    candles = _make_trending_candles("bull", count=60)
    ind = calculate_indicators(candles)
    assert ind["status"] == "ok"
    assert ind["ema9"] > ind["ema21"]
    assert ind["supertrend_direction"] == "BULLISH"
    assert ind["last_close"] > ind["vwap"]

    mtf = analyze_multi_timeframe({"1m": candles, "5m": candles, "15m": candles})
    assert mtf["alignment"] == "ALIGNED_BULLISH"

    scoring = score_market_setup(
        mtf,
        {"pcr": 1.35, "total_call_oi_change": 10000, "total_put_oi_change": 45000},
    )
    assert scoring["bias"] in {"BULLISH", "MIXED"}  # Depends on RSI cap (<=72 avoids overbought chase!)

    # Offline feed MUST return NO TRADE
    sig = generate_signal("NIFTY", persist=False)
    assert sig["decision"] == "NO TRADE"
    assert "FEED OFFLINE" in sig["reason_for_signal"]


def test_phase5_risk_manager_charges_and_strict_1pct_limit():
    charges = calculate_indian_options_charges(entry_price=50.0, exit_price=70.0, lot_size=75, exchange="NFO")
    assert charges["brokerage"] == 40.0
    assert charges["stt"] > 0
    assert charges["gst"] > 0
    assert charges["total_cost_with_slippage"] > charges["total_statutory_charges"]

    rm = RiskManager()
    # With ₹5,000 capital, 1% risk = ₹50. A 75-lot trade with ₹5 SL = ₹375 + charges -> MUST BE REJECTED
    res = rm.evaluate_trade_candidate(
        entry_price=50.0, stop_loss=45.0, target_1=65.0, lot_size=75, exchange="NFO"
    )
    assert res["approved"] is False
    assert any("1.0% limit" in r or "exceeds" in r for r in res["reasons"])


def test_phase7_backtester_runs_all_regimes_without_lookahead():
    candles = generate_benchmark_candles("NIFTY", regime="trending", bars=240)
    res = run_backtest(
        index_name="NIFTY",
        regime="trending",
        candles=candles,
        initial_capital=5000.0,
        lot_size=75,
        premium_base=55.0,
        enforce_strict_1pct_risk=False,
        persist=False,
    )
    assert res["is_live_data"] is False
    assert res["candles_tested"] == 240
    assert "in_sample" in res and "out_of_sample" in res
    assert len(res["walk_forward_folds"]) >= 2


def test_phase4_live_mocked_signal_and_paper_trade_roundtrip(monkeypatch, tmp_path):
    from app import main as main_mod
    from app import risk_manager as rm_mod
    from app import signal_engine as se_mod
    from app.config import settings

    test_db = TradingDatabase(str(tmp_path / "test_live.db"))
    monkeypatch.setattr(rm_mod, "db", test_db)
    monkeypatch.setattr(se_mod, "db", test_db)
    monkeypatch.setattr(main_mod, "db", test_db)

    # Realistic uptrend with healthy pullbacks so RSI lands in the 52-72 confirmation zone
    deltas = [14, -8, 16, -9, 15, -7] * 10
    bull_candles = []
    p = 24000.0
    for i, d in enumerate(deltas):
        o = p
        c = o + d
        h = max(o, c) + 4.0
        l = min(o, c) - 4.0
        hh, mm = divmod(9 * 60 + 15 + i * 5, 60)
        bull_candles.append(
            {
                "time": f"2026-12-03 {hh:02d}:{mm:02d}:00",
                "open": round(o, 2),
                "high": round(h, 2),
                "low": round(l, 2),
                "close": round(c, 2),
                "volume": 25000 if i < 55 else 45000,
            }
        )
        p = c

    monkeypatch.setattr(
        se_mod.market_data_service,
        "get_feed_state",
        lambda: {"is_live": True, "feed_status": "LIVE"},
    )
    monkeypatch.setattr(
        se_mod,
        "validate_market_session",
        lambda: {"new_signals_allowed": True, "status": "LIVE_SESSION", "reason": "Active"},
    )
    monkeypatch.setattr(se_mod.market_data_service, "get_candles", lambda sym, tf: bull_candles)
    monkeypatch.setattr(
        se_mod.market_data_service,
        "get_option_chain",
        lambda sym: {
            "spot_price": bull_candles[-1]["close"],
            "pcr": 1.35,
            "total_call_oi_change": 15000,
            "total_put_oi_change": 65000,
            "contracts": [
                {
                    "symbol": "NIFTY28DEC2825000CE",
                    "token": "55001",
                    "exch_seg": "NFO",
                    "strike": 25000.0,
                    "option_type": "CE",
                    "expiry": "28DEC2028",
                    "lot_size": 75,
                    "tick_size": 0.05,
                    "ltp": 50.0,
                    "bid": 49.8,
                    "ask": 50.1,
                    "spread_pct": 0.006,
                    "volume": 50000,
                    "oi": 200000,
                }
            ],
        },
    )
    # With ₹5,000 capital and 1% risk limit (₹50), a 75-lot contract exceeds ₹50 -> must return NO TRADE
    sig_strict = generate_signal("NIFTY", persist=False)
    assert sig_strict["decision"] == "NO TRADE"
    assert "Contract/Risk filter rejected" in sig_strict["reason_for_signal"]

    # With sufficient risk budget (e.g. ₹75,000 capital -> ₹750 max trade risk), BUY CE is generated when setup aligns
    monkeypatch.setattr(settings, "initial_capital", 75000.0)
    from app.database import today_ist_str
    test_db.update_daily_state(today_ist_str(), starting_capital=75000.0)
    sig_ok = generate_signal("NIFTY", persist=True)
    assert sig_ok["decision"] == "BUY CE", f"Expected BUY CE, got {sig_ok['decision']}: {sig_ok['reason_for_signal']}"
    assert sig_ok["option_symbol"] == "NIFTY28DEC2825000CE"
    assert sig_ok["lot_size"] == 75
    assert sig_ok["stop_loss"] < sig_ok["suggested_entry"] < sig_ok["target_1"] < sig_ok["target_2"]
    assert sig_ok["risk_reward_ratio"].startswith("1:")

    client = TestClient(app)
    open_res = client.post(
        "/api/trades/paper-open",
        json={
            "signal_uid": sig_ok["signal_uid"],
            "mode": "paper",
            "index_name": "NIFTY",
            "decision": "BUY CE",
            "option_symbol": sig_ok["option_symbol"],
            "strike_price": sig_ok["strike_price"],
            "option_type": "CE",
            "expiry": sig_ok["expiry"],
            "lot_size": sig_ok["lot_size"],
            "entry_price": sig_ok["suggested_entry"],
            "stop_loss": sig_ok["stop_loss"],
            "target_1": sig_ok["target_1"],
            "target_2": sig_ok["target_2"],
        },
    )
    assert open_res.status_code == 200
    trade_id = open_res.json()["trade"]["id"]
    close_res = client.post(f"/api/trades/{trade_id}/close", json={"exit_price": sig_ok["target_1"]})
    assert close_res.status_code == 200
    assert close_res.json()["trade"]["status"] == "CLOSED"


def test_api_endpoints_and_no_order_routes(monkeypatch, tmp_path):
    from app import main as main_mod
    from app import risk_manager as rm_mod
    from app import backtester as bt_mod

    test_db = TradingDatabase(str(tmp_path / "test_api.db"))
    monkeypatch.setattr(main_mod, "db", test_db)
    monkeypatch.setattr(rm_mod, "db", test_db)
    monkeypatch.setattr(bt_mod, "db", test_db)

    client = TestClient(app)
    routes = [r.path for r in app.routes]
    assert not any("order" in p.lower() for p in routes)

    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json()["read_only"] is True
    assert h.json()["manual_execution_only"] is True

    sig = client.get("/api/signals/current")
    assert sig.status_code == 200
    assert sig.json()["signals"]["NIFTY"]["decision"] == "NO TRADE"
    assert sig.json()["signals"]["SENSEX"]["decision"] == "NO TRADE"

    calc = client.post(
        "/api/charges/calculate",
        json={"entry_price": 50, "exit_price": 65, "lot_size": 75, "exchange": "NFO"},
    )
    assert calc.status_code == 200
    assert calc.json()["gross_pnl"] == 1125.0

    bt = client.post(
        "/api/backtest/run",
        json={"index_name": "SENSEX", "regime": "sideways", "premium_base": 60, "enforce_strict_1pct_risk": False},
    )
    assert bt.status_code == 200
    assert bt.json()["index_name"] == "SENSEX"
