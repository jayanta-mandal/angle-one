import math
from typing import Any

import numpy as np

from .config import settings
from .database import db
from .indicators import calculate_indicators
from .risk_manager import calculate_indian_options_charges


def generate_benchmark_candles(
    index_name: str = "NIFTY",
    regime: str = "mixed",
    bars: int = 240,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """
    Generate deterministic synthetic OHLCV bars for offline strategy/threshold stress-testing
    across trending, sideways, volatile, and mixed market regimes.
    Strictly labeled as synthetic benchmark data — never live market data.
    """
    rng = np.random.default_rng(seed)
    base = 24000.0 if index_name.upper() == "NIFTY" else 79000.0
    step_scale = 12.0 if index_name.upper() == "NIFTY" else 38.0

    rows: list[dict[str, Any]] = []
    price = base
    day = 1
    bar_in_day = 0

    for i in range(bars):
        if bar_in_day >= 75:  # 75 x 5m bars per NSE/BSE session
            bar_in_day = 0
            day += 1
        minute_total = 9 * 60 + 15 + bar_in_day * 5
        hh, mm = divmod(minute_total, 60)
        ts = f"2026-11-{day:02d} {hh:02d}:{mm:02d}:00"

        if regime == "trending":
            drift = 0.38 * step_scale if (i // 80) % 2 == 0 else -0.35 * step_scale
            shock = rng.normal(0, 0.45 * step_scale)
        elif regime == "sideways":
            drift = -0.25 * (price - base) / max(step_scale, 1.0)
            shock = rng.normal(0, 0.35 * step_scale)
        elif regime == "volatile":
            drift = rng.choice([-0.5, 0.5]) * step_scale * 0.4
            shock = rng.normal(0, 1.15 * step_scale)
        else:  # mixed across all 3 regimes
            phase = (i // 80) % 3
            if phase == 0:
                drift, vol_s = 0.36 * step_scale, 0.45 * step_scale
            elif phase == 1:
                drift, vol_s = -0.15 * (price - base) / step_scale, 0.35 * step_scale
            else:
                drift, vol_s = -0.32 * step_scale, 0.9 * step_scale
            shock = rng.normal(0, vol_s)

        o = price
        c = max(o + drift + shock, base * 0.5)
        wick_up = abs(rng.normal(0, 0.35 * step_scale))
        wick_dn = abs(rng.normal(0, 0.35 * step_scale))
        h = max(o, c) + wick_up
        l = min(o, c) - wick_dn
        vol = int(max(5000, rng.normal(25000, 8000) + abs(c - o) * 300))

        rows.append(
            {
                "time": ts,
                "open": round(o, 2),
                "high": round(h, 2),
                "low": round(l, 2),
                "close": round(c, 2),
                "volume": vol,
            }
        )
        price = c
        bar_in_day += 1

    return rows


def _causal_signal_at_bar(window: list[dict[str, Any]]) -> str:
    """Evaluate strictly causal indicators on historical slice window (no future bars)."""
    ind = calculate_indicators(window)
    if ind.get("status") != "ok":
        return "NO TRADE"
    if ind.get("is_sideways"):
        return "NO TRADE"

    close = ind["last_close"]
    ema9 = ind["ema9"]
    ema21 = ind["ema21"]
    vwap = ind["vwap"]
    rsi = ind.get("rsi14")
    macd_hist = ind.get("macd_histogram") or 0.0
    st_dir = ind.get("supertrend_direction")

    if (
        st_dir == "BULLISH"
        and ema9 > ema21
        and close > vwap
        and macd_hist > 0
        and rsi is not None
        and 52 <= rsi <= 72
        and ind.get("false_breakout") != "FALSE_BULLISH_BREAKOUT"
    ):
        return "BUY CE"
    if (
        st_dir == "BEARISH"
        and ema9 < ema21
        and close < vwap
        and macd_hist < 0
        and rsi is not None
        and 28 <= rsi <= 48
        and ind.get("false_breakout") != "FALSE_BEARISH_BREAKDOWN"
    ):
        return "BUY PE"
    return "NO TRADE"


def _run_pass(
    candles: list[dict[str, Any]],
    index_name: str,
    initial_capital: float,
    lot_size: int,
    premium_base: float,
    enforce_strict_1pct_risk: bool,
) -> dict[str, Any]:
    if len(candles) < 40:
        return {
            "total_trades": 0,
            "winning_trades": 0,
            "losing_trades": 0,
            "win_rate_pct": 0.0,
            "average_profit": 0.0,
            "average_loss": 0.0,
            "max_drawdown": 0.0,
            "max_drawdown_pct": 0.0,
            "profit_factor": 0.0,
            "expectancy": 0.0,
            "gross_pnl": 0.0,
            "total_charges_and_slippage": 0.0,
            "net_pnl": 0.0,
            "ending_capital": initial_capital,
            "trades": [],
        }

    exch = "NFO" if index_name.upper() == "NIFTY" else "BFO"
    capital = float(initial_capital)
    peak_capital = capital
    max_drawdown = 0.0

    trades: list[dict[str, Any]] = []
    active_trade: dict[str, Any] | None = None
    trades_by_day: dict[str, int] = {}
    pnl_by_day: dict[str, float] = {}
    max_daily_loss = initial_capital * settings.max_daily_loss_pct
    max_trade_risk = initial_capital * settings.max_risk_per_trade_pct

    # Start after warmup of 30 bars; exit any open trade before end-of-day
    for i in range(30, len(candles) - 1):
        bar = candles[i]
        next_bar = candles[i + 1]
        bar_day = str(bar["time"])[:10]
        bar_hhmm = str(bar["time"])[11:16]

        if active_trade is not None:
            # Map underlying move to option price change (ATM delta ~ 0.52 minus mild theta decay)
            spot_move = float(bar["close"]) - active_trade["entry_spot"]
            signed_move = spot_move if active_trade["decision"] == "BUY CE" else -spot_move
            bars_held = i - active_trade["entry_bar_idx"]
            theta_drag = active_trade["entry_premium"] * 0.004 * bars_held
            est_premium = max(active_trade["entry_premium"] + 0.52 * signed_move - theta_drag, 0.5)

            exit_reason = None
            if est_premium <= active_trade["stop_loss"]:
                exit_premium = active_trade["stop_loss"]
                exit_reason = "STOP_LOSS"
            elif est_premium >= active_trade["target_1"]:
                exit_premium = active_trade["target_1"]
                exit_reason = "TARGET_1"
            elif bar_hhmm >= "15:15" or str(next_bar["time"])[:10] != active_trade["day"]:
                exit_premium = round(est_premium, 2)
                exit_reason = "EOD_SQUARE_OFF"

            if exit_reason:
                charges = calculate_indian_options_charges(
                    active_trade["entry_premium"], exit_premium, lot_size, exch
                )
                gross = round((exit_premium - active_trade["entry_premium"]) * lot_size, 2)
                cost = charges["total_cost_with_slippage"]
                net = round(gross - cost, 2)
                capital = round(capital + net, 2)
                peak_capital = max(peak_capital, capital)
                max_drawdown = max(max_drawdown, round(peak_capital - capital, 2))
                pnl_by_day[active_trade["day"]] = pnl_by_day.get(active_trade["day"], 0.0) + net

                trades.append(
                    {
                        "decision": active_trade["decision"],
                        "entry_time": active_trade["entry_time"],
                        "exit_time": bar["time"],
                        "entry_premium": active_trade["entry_premium"],
                        "exit_premium": exit_premium,
                        "lot_size": lot_size,
                        "gross_pnl": gross,
                        "charges_and_slippage": cost,
                        "net_pnl": net,
                        "exit_reason": exit_reason,
                    }
                )
                active_trade = None
            continue

        # Check daily risk limits before scanning new entry
        if trades_by_day.get(bar_day, 0) >= settings.max_trades_per_day:
            continue
        if pnl_by_day.get(bar_day, 0.0) <= -max_daily_loss:
            continue
        if bar_hhmm < "09:20" or bar_hhmm > "15:00":
            continue

        # Strictly causal window candles[: i + 1]
        decision = _causal_signal_at_bar(candles[: i + 1])
        if decision == "NO TRADE":
            continue

        entry_premium = round(premium_base, 2)
        if entry_premium * lot_size > capital:
            continue

        sl_pct = 0.12
        stop_loss = round(max(entry_premium * (1.0 - sl_pct), 0.5), 2)
        risk_pts = entry_premium - stop_loss
        target_1 = round(entry_premium + 2.2 * risk_pts, 2)

        sl_cost = calculate_indian_options_charges(entry_premium, stop_loss, lot_size, exch)["total_cost_with_slippage"]
        worst_loss = (entry_premium - stop_loss) * lot_size + sl_cost
        if enforce_strict_1pct_risk and worst_loss > max_trade_risk:
            continue

        # Enter on next bar open (zero lookahead)
        active_trade = {
            "decision": decision,
            "entry_bar_idx": i + 1,
            "entry_time": next_bar["time"],
            "entry_spot": float(next_bar["open"]),
            "entry_premium": entry_premium,
            "stop_loss": stop_loss,
            "target_1": target_1,
            "day": str(next_bar["time"])[:10],
        }
        trades_by_day[bar_day] = trades_by_day.get(bar_day, 0) + 1

    wins = [t["net_pnl"] for t in trades if t["net_pnl"] > 0]
    losses = [t["net_pnl"] for t in trades if t["net_pnl"] <= 0]
    gross_wins = sum(wins)
    gross_losses = abs(sum(losses))

    win_rate = (len(wins) / len(trades) * 100.0) if trades else 0.0
    avg_win = (gross_wins / len(wins)) if wins else 0.0
    avg_loss = (sum(losses) / len(losses)) if losses else 0.0
    profit_factor = (gross_wins / gross_losses) if gross_losses > 0 else (99.0 if gross_wins > 0 else 0.0)
    loss_rate = 1.0 - (win_rate / 100.0)
    expectancy = ((win_rate / 100.0) * avg_win) + (loss_rate * avg_loss)

    return {
        "total_trades": len(trades),
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "win_rate_pct": round(win_rate, 2),
        "average_profit": round(avg_win, 2),
        "average_loss": round(avg_loss, 2),
        "max_drawdown": round(max_drawdown, 2),
        "max_drawdown_pct": round((max_drawdown / initial_capital) * 100.0, 2) if initial_capital > 0 else 0.0,
        "profit_factor": round(profit_factor, 2),
        "expectancy": round(expectancy, 2),
        "gross_pnl": round(sum(t["gross_pnl"] for t in trades), 2),
        "total_charges_and_slippage": round(sum(t["charges_and_slippage"] for t in trades), 2),
        "net_pnl": round(sum(t["net_pnl"] for t in trades), 2),
        "ending_capital": round(capital, 2),
        "trades": trades[-25:],
    }


def run_backtest(
    index_name: str = "NIFTY",
    regime: str = "mixed",
    candles: list[dict[str, Any]] | None = None,
    initial_capital: float | None = None,
    lot_size: int | None = None,
    premium_base: float = 55.0,
    enforce_strict_1pct_risk: bool = False,
    persist: bool = True,
) -> dict[str, Any]:
    """
    Run causal intraday backtest with out-of-sample (60/40) and 3-fold walk-forward validation.
    """
    idx = index_name.strip().upper()
    cap = float(initial_capital or settings.initial_capital)
    # Default realistic exchange lot sizes if running offline benchmark without master loaded
    lots = int(lot_size or (75 if idx == "NIFTY" else 20))
    data_source = "supplied_historical" if candles else f"synthetic_benchmark_{regime}"
    bars = candles if candles else generate_benchmark_candles(idx, regime=regime, bars=300)

    overall = _run_pass(bars, idx, cap, lots, premium_base, enforce_strict_1pct_risk)
    split_idx = int(len(bars) * 0.6)
    in_sample = _run_pass(bars[:split_idx], idx, cap, lots, premium_base, enforce_strict_1pct_risk)
    out_of_sample = _run_pass(bars[split_idx:], idx, cap, lots, premium_base, enforce_strict_1pct_risk)

    fold_size = max(len(bars) // 3, 45)
    walk_forward = []
    for f in range(3):
        start = f * fold_size
        end = min(len(bars), start + fold_size)
        if end - start >= 45:
            fold_res = _run_pass(bars[start:end], idx, cap, lots, premium_base, enforce_strict_1pct_risk)
            walk_forward.append(
                {
                    "fold": f + 1,
                    "bars": end - start,
                    "trades": fold_res["total_trades"],
                    "win_rate_pct": fold_res["win_rate_pct"],
                    "net_pnl": fold_res["net_pnl"],
                    "profit_factor": fold_res["profit_factor"],
                }
            )

    result = {
        "index_name": idx,
        "regime": regime,
        "data_source": data_source,
        "is_live_data": False,
        "candles_tested": len(bars),
        "initial_capital": cap,
        "lot_size": lots,
        "premium_assumption": premium_base,
        "enforce_strict_1pct_risk": enforce_strict_1pct_risk,
        **overall,
        "in_sample": {k: v for k, v in in_sample.items() if k != "trades"},
        "out_of_sample": {k: v for k, v in out_of_sample.items() if k != "trades"},
        "walk_forward_folds": walk_forward,
        "note": (
            "Historical/benchmark simulation only. No future bars used. Includes brokerage, STT, "
            "exchange txn charges, SEBI fee, stamp duty, GST, and estimated slippage."
        ),
    }

    if persist:
        db.save_backtest_run(result)
    return result
