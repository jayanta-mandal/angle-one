import uuid
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .config import settings
from .database import db
from .indicators import analyze_multi_timeframe
from .market_data import market_data_service, validate_market_session
from .risk_manager import risk_manager

IST = ZoneInfo("Asia/Kolkata")


def _build_no_trade_signal(
    index_name: str,
    reason: str,
    technical_confirmation: str = "INSUFFICIENT_OR_MIXED",
    market_sentiment: str = "NEUTRAL",
    confidence_score: float = 0.0,
    score_breakdown: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = datetime.now(IST)
    expiry_ts = now + timedelta(minutes=settings.signal_expiry_minutes)
    return {
        "signal_uid": f"SIG-{uuid.uuid4().hex[:12].upper()}",
        "index": index_name.upper(),
        "decision": "NO TRADE",
        "option_symbol": None,
        "strike_price": None,
        "expiry": None,
        "current_premium": None,
        "suggested_entry": None,
        "stop_loss": None,
        "target_1": None,
        "target_2": None,
        "lot_size": None,
        "total_investment": None,
        "max_estimated_loss": None,
        "potential_gross_profit": None,
        "estimated_net_profit": None,
        "risk_reward_ratio": None,
        "technical_confirmation": technical_confirmation,
        "market_sentiment": market_sentiment,
        "signal_confidence_score": round(confidence_score, 1),
        "signal_timestamp": now.isoformat(),
        "signal_expiry_time": expiry_ts.isoformat(),
        "reason_for_signal": reason,
        "score_breakdown": score_breakdown or {},
        "disclaimer": (
            "Informational signal only (manual execution). Options buying carries full premium loss risk; "
            "no profit or success probability is guaranteed."
        ),
    }


def score_market_setup(
    mtf: dict[str, Any],
    option_chain: dict[str, Any],
) -> dict[str, Any]:
    """
    Transparent weighted scoring model across 1m/5m/15m technicals, price action, and option chain OI.
    Returns directional bias ('BULLISH', 'BEARISH', or 'MIXED'), bullish/bearish scores (0-100),
    and explicit checklist flags for BUY CE / BUY PE gates.
    """
    tfs = mtf.get("timeframes") or {}
    tf5 = tfs.get("5m") or {}
    tf1 = tfs.get("1m") or {}
    tf15 = tfs.get("15m") or {}

    if tf5.get("status") != "ok":
        return {"bias": "INSUFFICIENT", "bull_score": 0.0, "bear_score": 0.0, "reasons": ["5m indicators unavailable"]}

    bull_score = 0.0
    bear_score = 0.0
    notes: list[str] = []

    close = float(tf5["last_close"])
    ema9 = float(tf5["ema9"])
    ema21 = float(tf5["ema21"])
    vwap = float(tf5["vwap"])
    rsi = tf5.get("rsi14")
    macd_hist = float(tf5.get("macd_histogram") or 0.0)
    st_dir = tf5.get("supertrend_direction")

    # 1. Trend & Multi-Timeframe Alignment (25 pts)
    if ema9 > ema21:
        bull_score += 10
    elif ema9 < ema21:
        bear_score += 10

    if st_dir == "BULLISH":
        bull_score += 8
    elif st_dir == "BEARISH":
        bear_score += 8

    alignment = mtf.get("alignment")
    if alignment in {"ALIGNED_BULLISH", "LEANING_BULLISH"}:
        bull_score += 7 if alignment == "ALIGNED_BULLISH" else 4
    elif alignment in {"ALIGNED_BEARISH", "LEANING_BEARISH"}:
        bear_score += 7 if alignment == "ALIGNED_BEARISH" else 4

    # 2. VWAP Position (15 pts)
    if close > vwap:
        bull_score += 15
    elif close < vwap:
        bear_score += 15

    # 3. Momentum: MACD + RSI (15 pts)
    if macd_hist > 0:
        bull_score += 8
    elif macd_hist < 0:
        bear_score += 8

    if rsi is not None:
        if 52 <= rsi <= 72:
            bull_score += 7
        elif 28 <= rsi <= 48:
            bear_score += 7
        elif rsi > 78:
            notes.append(f"RSI overbought ({rsi}) — avoiding late CE chase")
        elif rsi < 22:
            notes.append(f"RSI oversold ({rsi}) — avoiding late PE chase")

    # 4. Price Action, ORB, Volume & Candle Pattern (20 pts)
    if tf5.get("swing_structure") == "HH_HL":
        bull_score += 7
    elif tf5.get("swing_structure") == "LH_LL":
        bear_score += 7

    if tf5.get("orb_status") == "ABOVE_ORB_HIGH":
        bull_score += 6
    elif tf5.get("orb_status") == "BELOW_ORB_LOW":
        bear_score += 6

    pattern = tf5.get("candle_pattern")
    if pattern in {"BULLISH_ENGULFING", "HAMMER", "STRONG_BULL_BODY"}:
        bull_score += 4
    elif pattern in {"BEARISH_ENGULFING", "SHOOTING_STAR", "STRONG_BEAR_BODY"}:
        bear_score += 4

    if tf5.get("volume_confirmed") is True:
        if bull_score >= bear_score:
            bull_score += 3
        else:
            bear_score += 3

    # 5. Option Chain & OI Sentiment (25 pts)
    pcr = option_chain.get("pcr")
    call_oi_chg = option_chain.get("total_call_oi_change") or 0
    put_oi_chg = option_chain.get("total_put_oi_change") or 0
    if pcr is not None:
        if pcr >= 1.15:
            bull_score += 12
        elif pcr <= 0.85:
            bear_score += 12
    if put_oi_chg > call_oi_chg and put_oi_chg > 0:
        bull_score += 13
    elif call_oi_chg > put_oi_chg and call_oi_chg > 0:
        bear_score += 13

    # Mandatory condition checks
    ce_gates = {
        "trend_confirmed": st_dir == "BULLISH" and alignment in {"ALIGNED_BULLISH", "LEANING_BULLISH"},
        "above_vwap": close > vwap,
        "ema9_above_ema21": ema9 > ema21,
        "positive_momentum": macd_hist > 0,
        "rsi_confirmed": rsi is not None and 52 <= rsi <= 72,
        "volume_confirmed": True if not tf5.get("has_volume_data") else bool(tf5.get("volume_confirmed")),
        "not_sideways": not bool(tf5.get("is_sideways")),
        "no_false_breakout": tf5.get("false_breakout") != "FALSE_BULLISH_BREAKOUT",
    }

    pe_gates = {
        "trend_confirmed": st_dir == "BEARISH" and alignment in {"ALIGNED_BEARISH", "LEANING_BEARISH"},
        "below_vwap": close < vwap,
        "ema9_below_ema21": ema9 < ema21,
        "negative_momentum": macd_hist < 0,
        "rsi_confirmed": rsi is not None and 28 <= rsi <= 48,
        "volume_confirmed": True if not tf5.get("has_volume_data") else bool(tf5.get("volume_confirmed")),
        "not_sideways": not bool(tf5.get("is_sideways")),
        "no_false_breakout": tf5.get("false_breakout") != "FALSE_BEARISH_BREAKDOWN",
    }

    ce_ready = all(ce_gates.values()) and bull_score >= 65.0 and (bull_score - bear_score) >= 20.0
    pe_ready = all(pe_gates.values()) and bear_score >= 65.0 and (bear_score - bull_score) >= 20.0

    if ce_ready and not pe_ready:
        bias = "BULLISH"
    elif pe_ready and not ce_ready:
        bias = "BEARISH"
    else:
        bias = "MIXED"
        if tf5.get("is_sideways"):
            notes.append("Sideways/choppy regime detected (low ADX or tight EMAs)")
        if tf5.get("false_breakout"):
            notes.append(f"Detected {tf5['false_breakout']}")

    return {
        "bias": bias,
        "bull_score": round(bull_score, 1),
        "bear_score": round(bear_score, 1),
        "ce_gates": ce_gates,
        "pe_gates": pe_gates,
        "alignment": alignment,
        "tf1_trend": tf1.get("ema_trend"),
        "tf5_trend": tf5.get("ema_trend"),
        "tf15_trend": tf15.get("ema_trend"),
        "notes": notes,
    }


def select_option_contract(
    option_chain: dict[str, Any],
    option_type: str,
    spot_price: float,
    available_balance: float,
    max_risk_inr: float,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, list[str]]:
    """
    Select a liquid CE or PE contract meeting spread, OI, volume, capital, and 1% risk checks.
    Never selects a contract merely because its premium is cheap.
    """
    contracts = [
        c
        for c in (option_chain.get("contracts") or [])
        if c.get("option_type") == option_type and c.get("ltp") and float(c["ltp"]) > 0
    ]
    if not contracts:
        return None, None, [f"No live {option_type} option quotes available"]

    # Prefer ATM or 1-strike ITM (high delta/liquidity), sorted by proximity to ATM and liquidity
    contracts.sort(key=lambda c: (abs(float(c["strike"]) - spot_price), -(c.get("volume") or 0)))
    candidate_pool = contracts[:5]
    rejection_reasons: list[str] = []

    for c in candidate_pool:
        ltp = float(c["ltp"])
        vol = int(c.get("volume") or 0)
        oi = int(c.get("oi") or 0)
        spread_pct = c.get("spread_pct")

        if vol < settings.min_option_volume:
            rejection_reasons.append(f"{c['symbol']}: low volume ({vol} < {settings.min_option_volume})")
            continue
        if oi < settings.min_option_oi:
            rejection_reasons.append(f"{c['symbol']}: low OI ({oi} < {settings.min_option_oi})")
            continue
        if spread_pct is not None and spread_pct > settings.max_bid_ask_spread_pct:
            rejection_reasons.append(f"{c['symbol']}: wide bid/ask spread ({spread_pct*100:.2f}%)")
            continue

        ask = c.get("ask")
        entry = round(float(ask) if ask and float(ask) > 0 else ltp, 2)
        lot_size = int(c["lot_size"])
        tick = float(c.get("tick_size") or 0.05)

        # Conservative option-buyer SL (15% of premium or minimum meaningful stop, capped by risk manager)
        sl_distance = max(round(entry * 0.15 / tick) * tick, tick * 10)
        stop_loss = round(max(entry - sl_distance, tick), 2)
        risk_pts = round(entry - stop_loss, 2)
        target_1 = round(entry + 2.2 * risk_pts, 2)
        target_2 = round(entry + 3.2 * risk_pts, 2)

        eval_res = risk_manager.evaluate_trade_candidate(
            entry_price=entry,
            stop_loss=stop_loss,
            target_1=target_1,
            lot_size=lot_size,
            exchange=c["exch_seg"],
        )
        if eval_res["approved"]:
            eval_res["suggested_entry"] = entry
            eval_res["stop_loss"] = stop_loss
            eval_res["target_1"] = target_1
            eval_res["target_2"] = target_2
            return c, eval_res, []

        rejection_reasons.append(f"{c['symbol']}: " + "; ".join(eval_res["reasons"]))

    return None, None, rejection_reasons or ["No option contract satisfied liquidity and capital risk criteria"]


def generate_signal(index_name: str, persist: bool = True) -> dict[str, Any]:
    """
    Generate BUY CE, BUY PE, or NO TRADE for NIFTY or SENSEX.
    Strictly blocks BUY signals if feed is offline, stale, outside market hours, or risk-rejected.
    """
    idx = index_name.strip().upper()
    feed_state = market_data_service.get_feed_state()
    if not feed_state["is_live"]:
        sig = _build_no_trade_signal(
            idx,
            reason="FEED OFFLINE: Live Angel One market feed is disconnected or stale. Live signals disabled.",
            technical_confirmation="FEED_OFFLINE",
            market_sentiment="UNVERIFIED",
        )
        return sig

    session = validate_market_session()
    if not session["new_signals_allowed"]:
        sig = _build_no_trade_signal(
            idx,
            reason=f"Market session gate: {session['reason']}",
            technical_confirmation="SESSION_CLOSED",
            market_sentiment="OUTSIDE_TRADING_HOURS",
        )
        return sig

    candles_by_tf = {
        tf: market_data_service.get_candles(idx, tf)
        for tf in ("1m", "5m", "15m")
    }
    mtf = analyze_multi_timeframe(candles_by_tf)
    option_chain = market_data_service.get_option_chain(idx)

    scoring = score_market_setup(mtf, option_chain)
    tf5 = (mtf.get("timeframes") or {}).get("5m") or {}

    if scoring["bias"] not in {"BULLISH", "BEARISH"}:
        failed_ce = [k for k, v in (scoring.get("ce_gates") or {}).items() if not v]
        failed_pe = [k for k, v in (scoring.get("pe_gates") or {}).items() if not v]
        detail_msg = (
            f"Mixed/unconfirmed setup (Bull {scoring['bull_score']}/100, Bear {scoring['bear_score']}/100). "
            + (" ".join(scoring.get("notes") or []) + " ").strip()
            + f" | Unmet CE: {', '.join(failed_ce[:4])}; Unmet PE: {', '.join(failed_pe[:4])}"
        )
        sig = _build_no_trade_signal(
            idx,
            reason=detail_msg,
            technical_confirmation=f"MIXED ({mtf.get('alignment')})",
            market_sentiment=f"PCR {option_chain.get('pcr') or 'N/A'} | {tf5.get('swing_structure') or 'MIXED'}",
            confidence_score=max(scoring["bull_score"], scoring["bear_score"]),
            score_breakdown=scoring,
        )
        return sig

    decision = "BUY CE" if scoring["bias"] == "BULLISH" else "BUY PE"
    option_type = "CE" if decision == "BUY CE" else "PE"
    spot_price = float(option_chain.get("spot_price") or tf5.get("last_close") or 0.0)
    risk_status = risk_manager.get_account_risk_status()

    if not risk_status["can_open_new_trade"]:
        sig = _build_no_trade_signal(
            idx,
            reason="Risk limit lock: " + "; ".join(risk_status["lock_reasons"]),
            technical_confirmation=f"{decision} setup aligned ({mtf.get('alignment')})",
            market_sentiment=f"Bull {scoring['bull_score']} / Bear {scoring['bear_score']}",
            confidence_score=scoring["bull_score"] if option_type == "CE" else scoring["bear_score"],
            score_breakdown=scoring,
        )
        return sig

    contract, trade_eval, rejections = select_option_contract(
        option_chain=option_chain,
        option_type=option_type,
        spot_price=spot_price,
        available_balance=float(risk_status["available_balance"]),
        max_risk_inr=float(risk_status["max_risk_per_trade_inr"]),
    )
    if not contract or not trade_eval:
        sig = _build_no_trade_signal(
            idx,
            reason="Contract/Risk filter rejected trade: " + " | ".join(rejections[:3]),
            technical_confirmation=f"{decision} technicals met, no compliant contract",
            market_sentiment=f"PCR {option_chain.get('pcr') or 'N/A'}",
            confidence_score=scoring["bull_score"] if option_type == "CE" else scoring["bear_score"],
            score_breakdown=scoring,
        )
        return sig

    dedup_key = f"{idx}:{decision}:{contract['symbol']}"
    if persist and db.has_recent_signal(dedup_key, settings.signal_cooldown_seconds):
        return _build_no_trade_signal(
            idx,
            reason=f"Duplicate signal cooldown active for {contract['symbol']} ({settings.signal_cooldown_seconds}s)",
            technical_confirmation=f"{decision} active",
            market_sentiment=f"PCR {option_chain.get('pcr') or 'N/A'}",
            confidence_score=scoring["bull_score"] if option_type == "CE" else scoring["bear_score"],
            score_breakdown=scoring,
        )

    now = datetime.now(IST)
    expiry_ts = now + timedelta(minutes=settings.signal_expiry_minutes)
    conf_score = scoring["bull_score"] if option_type == "CE" else scoring["bear_score"]

    payload = {
        "signal_uid": f"SIG-{uuid.uuid4().hex[:12].upper()}",
        "index": idx,
        "decision": decision,
        "option_symbol": contract["symbol"],
        "instrument_token": contract["token"],
        "strike_price": contract["strike"],
        "expiry": contract["expiry"],
        "current_premium": contract["ltp"],
        "suggested_entry": trade_eval["suggested_entry"],
        "stop_loss": trade_eval["stop_loss"],
        "target_1": trade_eval["target_1"],
        "target_2": trade_eval["target_2"],
        "lot_size": contract["lot_size"],
        "total_investment": trade_eval["total_investment"],
        "max_estimated_loss": trade_eval["max_estimated_loss"],
        "potential_gross_profit": trade_eval["potential_gross_profit"],
        "estimated_net_profit": trade_eval["estimated_net_profit"],
        "risk_reward_ratio": f"1:{trade_eval['risk_reward_ratio']:.2f}",
        "technical_confirmation": (
            f"{mtf.get('alignment')} | EMA9/21 {tf5.get('ema_trend')} | VWAP {tf5.get('vwap')} | "
            f"RSI {tf5.get('rsi14')} | Supertrend {tf5.get('supertrend_direction')}"
        ),
        "market_sentiment": (
            f"Structure {tf5.get('swing_structure')} | PCR {option_chain.get('pcr')} | "
            f"Call ΔOI {option_chain.get('total_call_oi_change')} vs Put ΔOI {option_chain.get('total_put_oi_change')}"
        ),
        "signal_confidence_score": conf_score,
        "signal_timestamp": now.isoformat(),
        "signal_expiry_time": expiry_ts.isoformat(),
        "reason_for_signal": (
            f"Weighted model scored {conf_score}/100 for {decision}; all trend, VWAP, momentum, RSI, "
            f"liquidity, and ₹{risk_status['max_risk_per_trade_inr']:.2f} risk gates passed."
        ),
        "score_breakdown": scoring,
        "charges_breakdown": trade_eval["charges_at_target_1"],
        "disclaimer": (
            "Manual execution only. Confidence score reflects indicator alignment, NOT a guaranteed probability. "
            "Option buyers can lose 100% of premium."
        ),
    }

    if persist:
        db.save_signal(payload, dedup_key)
        db.log_event("INFO", "signal_engine", f"Generated {decision} for {contract['symbol']}", {"uid": payload["signal_uid"]})

    return payload
