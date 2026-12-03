from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from .ai_analyzer import analyze
from .backtester import run_backtest
from .config import settings
from .database import db, today_ist_str
from .indicators import analyze_multi_timeframe, calculate_indicators
from .instrument_master import instrument_master
from .market_data import market_data_service, validate_market_session
from .market_store import get_snapshot
from .risk_manager import calculate_indian_options_charges, risk_manager
from .schemas import (
    AnalysisRequest,
    BacktestRequest,
    BrokerageCalcRequest,
    PaperTradeCloseRequest,
    PaperTradeOpenRequest,
)
from .signal_engine import generate_signal
from .smartapi_auth import auth_manager

app = FastAPI(
    title="Angel One AI NIFTY & SENSEX Options Signal Terminal",
    version="1.0.0",
    description="Read-only intraday options signal, risk management, paper trading & backtesting API.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin, "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.get("/api/health")
def health():
    feed = market_data_service.get_feed_state()
    return {
        "status": "online",
        "mode": "live" if feed["is_live"] else "offline",
        "feed_status": feed["feed_status"],
        "read_only": True,
        "manual_execution_only": True,
        "config": settings.public_summary(),
    }


@app.get("/api/market")
def market():
    return get_snapshot()


@app.get("/api/feed/status")
def feed_status():
    return market_data_service.get_feed_state()


@app.get("/api/candles/{symbol}")
def candles(
    symbol: str,
    interval: str = Query(default="5m", pattern="^(1m|5m|15m)$"),
):
    sym = symbol.strip().upper()
    if sym not in {"NIFTY", "SENSEX"}:
        raise HTTPException(status_code=400, detail="Symbol must be NIFTY or SENSEX")
    rows = market_data_service.get_candles(sym, interval)
    return {"symbol": sym, "interval": interval, "candles": rows, "count": len(rows)}


@app.get("/api/indicators/{symbol}")
def indicators(
    symbol: str,
    interval: str = Query(default="5m", pattern="^(1m|5m|15m)$"),
):
    sym = symbol.strip().upper()
    rows = market_data_service.get_candles(sym, interval)
    if not rows:
        rows = get_snapshot().get("candles", {}).get(sym, [])
    return calculate_indicators(rows)


@app.get("/api/indicators/{symbol}/mtf")
def indicators_mtf(symbol: str):
    sym = symbol.strip().upper()
    if sym not in {"NIFTY", "SENSEX"}:
        raise HTTPException(status_code=400, detail="Symbol must be NIFTY or SENSEX")
    return analyze_multi_timeframe(
        {tf: market_data_service.get_candles(sym, tf) for tf in ("1m", "5m", "15m")}
    )


@app.get("/api/option-chain/{symbol}")
def option_chain(symbol: str):
    sym = symbol.strip().upper()
    if sym not in {"NIFTY", "SENSEX"}:
        raise HTTPException(status_code=400, detail="Symbol must be NIFTY or SENSEX")
    return market_data_service.get_option_chain(sym)


@app.post("/api/angel/connect")
def angel_connect():
    try:
        auth_res = auth_manager.login()
        feed_res = market_data_service.start_live_pipeline()
        return {
            "status": "authenticated",
            "client_code_masked": auth_res["client_code_masked"],
            "exchanges": auth_res["exchanges"],
            "feed_state": feed_res,
            "message": "SmartAPI authenticated and live feed pipeline started.",
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/angel/disconnect")
def angel_disconnect():
    market_data_service.stop()
    auth_manager.logout()
    return {"status": "disconnected", "feed_status": "FEED OFFLINE"}


@app.post("/api/instruments/refresh")
def refresh_instruments(force: bool = False):
    try:
        return instrument_master.refresh(force=force)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.get("/api/signals/current")
def current_signals():
    nifty_sig = generate_signal("NIFTY", persist=True)
    sensex_sig = generate_signal("SENSEX", persist=True)
    return {
        "feed_status": market_data_service.get_feed_state()["feed_status"],
        "session": validate_market_session(),
        "signals": {"NIFTY": nifty_sig, "SENSEX": sensex_sig},
    }


@app.get("/api/signals/history")
def signal_history(limit: int = Query(default=50, ge=1, le=200), symbol: str | None = None):
    return {"signals": db.get_signals(limit=limit, index_name=symbol)}


@app.get("/api/risk/status")
def risk_status():
    return risk_manager.get_account_risk_status()


@app.post("/api/charges/calculate")
def charges_calculate(req: BrokerageCalcRequest):
    charges = calculate_indian_options_charges(
        entry_price=req.entry_price,
        exit_price=req.exit_price,
        lot_size=req.lot_size,
        exchange=req.exchange,
        slippage_pct=req.slippage_pct,
    )
    gross_pnl = round((req.exit_price - req.entry_price) * req.lot_size, 2)
    net_pnl = round(gross_pnl - charges["total_cost_with_slippage"], 2)
    return {**charges, "gross_pnl": gross_pnl, "estimated_net_pnl": net_pnl}


@app.get("/api/trades")
def list_trades(limit: int = Query(default=100, ge=1, le=300)):
    return {
        "trades": db.get_trades(limit=limit),
        "paper_summary": db.get_paper_session_summary(),
    }


@app.post("/api/trades/paper-open")
def open_paper_trade(req: PaperTradeOpenRequest):
    exch = "NFO" if req.index_name == "NIFTY" else "BFO"
    evaluation = risk_manager.evaluate_trade_candidate(
        entry_price=req.entry_price,
        stop_loss=req.stop_loss,
        target_1=req.target_1,
        lot_size=req.lot_size,
        exchange=exch,
    )
    if not evaluation["approved"]:
        raise HTTPException(
            status_code=400,
            detail="Risk manager rejected trade: " + "; ".join(evaluation["reasons"]),
        )
    sdate = today_ist_str()
    trade = db.create_trade(
        {
            **req.model_dump(),
            "session_date": sdate,
        }
    )
    state = db.get_or_init_daily_state(sdate)
    db.update_daily_state(
        sdate,
        trades_taken=int(state["trades_taken"]) + 1,
        open_positions=len(db.get_open_trades(sdate)),
    )
    db.log_event("INFO", "paper_trading", f"Opened {req.mode} trade {req.option_symbol}")
    return {"trade": trade, "risk_evaluation": evaluation}


@app.post("/api/trades/{trade_id}/close")
def close_paper_trade(trade_id: int, req: PaperTradeCloseRequest):
    existing = [t for t in db.get_trades(limit=200) if t["id"] == trade_id]
    if not existing:
        raise HTTPException(status_code=404, detail="Trade not found")
    t = existing[0]
    if t["status"] != "OPEN":
        raise HTTPException(status_code=400, detail="Trade is already closed")

    exch = "NFO" if t["index_name"] == "NIFTY" else "BFO"
    charges = calculate_indian_options_charges(
        entry_price=float(t["entry_price"]),
        exit_price=req.exit_price,
        lot_size=int(t["lot_size"]),
        exchange=exch,
    )
    gross_pnl = round((req.exit_price - float(t["entry_price"])) * int(t["lot_size"]), 2)
    cost = charges["total_cost_with_slippage"]
    net_pnl = round(gross_pnl - cost, 2)

    closed = db.close_trade(trade_id, req.exit_price, gross_pnl, cost, net_pnl, req.exit_reason)
    sdate = t["session_date"]
    state = db.get_or_init_daily_state(sdate)
    new_realised = round(float(state["realised_pnl"]) + net_pnl, 2)
    max_daily_loss = float(state["starting_capital"]) * settings.max_daily_loss_pct
    locked = 1 if new_realised <= -max_daily_loss else int(state["locked_out"])
    lock_reason = (
        f"Daily loss limit reached ({new_realised:.2f} <= -{max_daily_loss:.2f})"
        if locked
        else state.get("lock_reason")
    )
    db.update_daily_state(
        sdate,
        realised_pnl=new_realised,
        open_positions=len(db.get_open_trades(sdate)),
        locked_out=locked,
        lock_reason=lock_reason,
    )
    return {"trade": closed, "charges": charges}


@app.post("/api/backtest/run")
def backtest_run(req: BacktestRequest):
    return run_backtest(
        index_name=req.index_name,
        regime=req.regime,
        premium_base=req.premium_base,
        lot_size=req.lot_size,
        enforce_strict_1pct_risk=req.enforce_strict_1pct_risk,
        persist=True,
    )


@app.get("/api/backtest/history")
def backtest_history(limit: int = Query(default=15, ge=1, le=50)):
    return {"runs": db.get_backtest_runs(limit=limit)}


@app.get("/api/logs/events")
def system_events(limit: int = Query(default=40, ge=1, le=200)):
    return {"events": db.get_recent_events(limit=limit)}


@app.post("/api/ai/analyze")
def ai_analyze(req: AnalysisRequest):
    if req.snapshot.get("mode") != "live":
        return {
            "status": "blocked",
            "decision": "NO_TRADE",
            "message": "AI analysis blocked: snapshot is not marked as validated live data.",
        }
    try:
        return analyze(req.snapshot, req.symbol)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"AI analysis unavailable: {type(exc).__name__}")


# Read-only and manual-execution only: NO order placement, modification, cancellation or funds-transfer routes.
