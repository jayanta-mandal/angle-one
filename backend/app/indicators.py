from typing import Any

import numpy as np
import pandas as pd


def _compute_supertrend(df: pd.DataFrame, period: int = 10, multiplier: float = 3.0) -> tuple[float | None, str | None, float | None]:
    if len(df) < period + 2:
        return None, None, None

    high = df["high"].astype(float)
    low = df["low"].astype(float)
    close = df["close"].astype(float)
    prev_close = close.shift(1)

    tr = pd.concat(
        [
            (high - low).abs(),
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr = tr.ewm(alpha=1.0 / period, adjust=False).mean()

    hl2 = (high + low) / 2.0
    upper_basic = hl2 + multiplier * atr
    lower_basic = hl2 - multiplier * atr

    upper_band = upper_basic.copy()
    lower_band = lower_basic.copy()
    direction = [1] * len(df)  # 1 = bullish, -1 = bearish

    for i in range(1, len(df)):
        if upper_basic.iloc[i] < upper_band.iloc[i - 1] or close.iloc[i - 1] > upper_band.iloc[i - 1]:
            upper_band.iloc[i] = upper_basic.iloc[i]
        else:
            upper_band.iloc[i] = upper_band.iloc[i - 1]

        if lower_basic.iloc[i] > lower_band.iloc[i - 1] or close.iloc[i - 1] < lower_band.iloc[i - 1]:
            lower_band.iloc[i] = lower_basic.iloc[i]
        else:
            lower_band.iloc[i] = lower_band.iloc[i - 1]

        prev_dir = direction[i - 1]
        if prev_dir == 1:
            direction[i] = -1 if close.iloc[i] < lower_band.iloc[i] else 1
        else:
            direction[i] = 1 if close.iloc[i] > upper_band.iloc[i] else -1

    last_dir = "BULLISH" if direction[-1] == 1 else "BEARISH"
    st_val = float(lower_band.iloc[-1]) if direction[-1] == 1 else float(upper_band.iloc[-1])
    last_atr = float(atr.iloc[-1]) if not pd.isna(atr.iloc[-1]) else None
    return round(st_val, 2), last_dir, (round(last_atr, 2) if last_atr is not None else None)


def _compute_adx(df: pd.DataFrame, period: int = 14) -> float | None:
    if len(df) < period * 2:
        return None
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    close = df["close"].astype(float)

    up_move = high.diff()
    down_move = -low.diff()

    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    tr = pd.concat(
        [
            (high - low).abs(),
            (high - close.shift(1)).abs(),
            (low - close.shift(1)).abs(),
        ],
        axis=1,
    ).max(axis=1)

    atr = tr.ewm(alpha=1.0 / period, adjust=False).mean().replace(0, np.nan)
    plus_di = 100.0 * pd.Series(plus_dm, index=df.index).ewm(alpha=1.0 / period, adjust=False).mean() / atr
    minus_di = 100.0 * pd.Series(minus_dm, index=df.index).ewm(alpha=1.0 / period, adjust=False).mean() / atr
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    adx = dx.ewm(alpha=1.0 / period, adjust=False).mean()
    val = adx.iloc[-1]
    return None if pd.isna(val) else round(float(val), 2)


def _detect_swing_structure(df: pd.DataFrame) -> dict[str, Any]:
    if len(df) < 12:
        return {
            "structure": "INSUFFICIENT_DATA",
            "support": None,
            "resistance": None,
        }
    recent = df.tail(30)
    highs = recent["high"].astype(float).tolist()
    lows = recent["low"].astype(float).tolist()

    swing_highs = [
        highs[i]
        for i in range(1, len(highs) - 1)
        if highs[i] >= highs[i - 1] and highs[i] >= highs[i + 1]
    ]
    swing_lows = [
        lows[i]
        for i in range(1, len(lows) - 1)
        if lows[i] <= lows[i - 1] and lows[i] <= lows[i + 1]
    ]

    structure = "MIXED"
    if len(swing_highs) >= 2 and len(swing_lows) >= 2:
        hh = swing_highs[-1] > swing_highs[-2]
        hl = swing_lows[-1] > swing_lows[-2]
        lh = swing_highs[-1] < swing_highs[-2]
        ll = swing_lows[-1] < swing_lows[-2]
        if hh and hl:
            structure = "HH_HL"
        elif lh and ll:
            structure = "LH_LL"

    resistance = round(max(swing_highs[-3:]), 2) if swing_highs else round(float(recent["high"].max()), 2)
    support = round(min(swing_lows[-3:]), 2) if swing_lows else round(float(recent["low"].min()), 2)
    return {
        "structure": structure,
        "support": support,
        "resistance": resistance,
    }


def _detect_candle_pattern(df: pd.DataFrame) -> str:
    if len(df) < 2:
        return "NONE"
    prev = df.iloc[-2]
    curr = df.iloc[-1]
    o1, c1 = float(prev["open"]), float(prev["close"])
    o2, h2, l2, c2 = float(curr["open"]), float(curr["high"]), float(curr["low"]), float(curr["close"])
    body = abs(c2 - o2)
    rng = max(h2 - l2, 1e-6)
    upper_wick = h2 - max(o2, c2)
    lower_wick = min(o2, c2) - l2

    if c1 < o1 and c2 > o2 and o2 <= c1 and c2 >= o1:
        return "BULLISH_ENGULFING"
    if c1 > o1 and c2 < o2 and o2 >= c1 and c2 <= o1:
        return "BEARISH_ENGULFING"
    if lower_wick >= 2.0 * max(body, 0.01) and upper_wick <= 0.3 * rng and c2 >= o2:
        return "HAMMER"
    if upper_wick >= 2.0 * max(body, 0.01) and lower_wick <= 0.3 * rng and c2 <= o2:
        return "SHOOTING_STAR"
    if body / rng <= 0.15:
        return "DOJI"
    if c2 > o2 and body / rng >= 0.6:
        return "STRONG_BULL_BODY"
    if c2 < o2 and body / rng >= 0.6:
        return "STRONG_BEAR_BODY"
    return "NEUTRAL"


def _compute_session_levels(df: pd.DataFrame) -> dict[str, Any]:
    if "time" not in df.columns or df.empty:
        return {
            "pdh": None,
            "pdl": None,
            "orb_high": None,
            "orb_low": None,
            "orb_status": "UNAVAILABLE",
        }
    times = df["time"].astype(str)
    dates = times.str.slice(0, 10)
    unique_dates = sorted(dates.unique())
    today = unique_dates[-1]
    prev_day = unique_dates[-2] if len(unique_dates) >= 2 else None

    pdh = pdl = None
    if prev_day:
        prev_df = df[dates == prev_day]
        if not prev_df.empty:
            pdh = round(float(prev_df["high"].max()), 2)
            pdl = round(float(prev_df["low"].min()), 2)

    today_df = df[dates == today]
    # Opening range = candles from 09:15 up to 09:29 (first 15m)
    hhmm = today_df["time"].astype(str).str.slice(11, 16)
    orb_df = today_df[(hhmm >= "09:15") & (hhmm < "09:30")]
    if orb_df.empty and len(today_df) >= 3:
        orb_df = today_df.iloc[:3]

    orb_high = orb_low = None
    orb_status = "UNAVAILABLE"
    if not orb_df.empty:
        orb_high = round(float(orb_df["high"].max()), 2)
        orb_low = round(float(orb_df["low"].min()), 2)
        last_close = float(df["close"].iloc[-1])
        if last_close > orb_high:
            orb_status = "ABOVE_ORB_HIGH"
        elif last_close < orb_low:
            orb_status = "BELOW_ORB_LOW"
        else:
            orb_status = "INSIDE_ORB"

    return {
        "pdh": pdh,
        "pdl": pdl,
        "orb_high": orb_high,
        "orb_low": orb_low,
        "orb_status": orb_status,
    }


def calculate_indicators(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Calculate comprehensive intraday technical indicators & price-action metrics from OHLCV candles."""
    if not rows:
        return {"status": "insufficient_data"}
    df = pd.DataFrame(rows).copy()
    required = {"open", "high", "low", "close", "volume"}
    if not required.issubset(df.columns):
        return {"status": "invalid_candle_schema"}

    for col in ("open", "high", "low", "close", "volume"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    if df[["open", "high", "low", "close"]].isna().any().any():
        return {"status": "invalid_prices"}
    df["volume"] = df["volume"].fillna(0.0)

    close = df["close"]
    ema9 = close.ewm(span=9, adjust=False).mean()
    ema21 = close.ewm(span=21, adjust=False).mean()

    # RSI 14
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1.0 / 14.0, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1.0 / 14.0, adjust=False).mean()
    rs = gain / loss.replace(0, float("nan"))
    rsi = 100.0 - (100.0 / (1.0 + rs))
    rsi_val = None if pd.isna(rsi.iloc[-1]) else round(float(rsi.iloc[-1]), 2)

    # MACD (12, 26, 9)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd_line = ema12 - ema26
    macd_signal = macd_line.ewm(span=9, adjust=False).mean()
    macd_hist = macd_line - macd_signal

    # Intraday VWAP (anchored to latest session date if timestamps exist)
    typical = (df["high"] + df["low"] + df["close"]) / 3.0
    if "time" in df.columns:
        latest_date = str(df["time"].iloc[-1])[:10]
        session_mask = df["time"].astype(str).str.startswith(latest_date)
        vwap_df = df[session_mask] if session_mask.any() else df
        vwap_tp = typical[session_mask] if session_mask.any() else typical
    else:
        vwap_df = df
        vwap_tp = typical

    vol_sum = float(vwap_df["volume"].sum())
    if vol_sum > 0:
        vwap = float((vwap_tp * vwap_df["volume"]).sum() / vol_sum)
        vwap_source = "volume_vwap"
    else:
        # Cash index spot feeds on NSE/BSE carry volume=0; use intraday TWAP proxy cleanly labeled
        vwap = float(vwap_tp.mean())
        vwap_source = "intraday_typical_mean_proxy"

    supertrend_val, supertrend_dir, atr14 = _compute_supertrend(df)
    adx14 = _compute_adx(df)

    # Volume analysis
    last_vol = float(df["volume"].iloc[-1])
    vol_sma20 = float(df["volume"].tail(20).mean()) if len(df) >= 5 else last_vol
    vol_ratio = round(last_vol / vol_sma20, 2) if vol_sma20 > 0 else None
    has_volume_data = float(df["volume"].sum()) > 0

    swing = _detect_swing_structure(df)
    candle_pattern = _detect_candle_pattern(df)
    session_levels = _compute_session_levels(df)

    last_close = float(close.iloc[-1])
    ema9_val = float(ema9.iloc[-1])
    ema21_val = float(ema21.iloc[-1])
    ema_spread_pct = abs(ema9_val - ema21_val) / last_close * 100.0 if last_close > 0 else 0.0

    # Breakout & False Breakout detection against resistance/support or ORB
    last_high = float(df["high"].iloc[-1])
    last_low = float(df["low"].iloc[-1])
    breakout_status = "NONE"
    false_breakout = None
    res = swing["resistance"] or session_levels["orb_high"]
    sup = swing["support"] or session_levels["orb_low"]
    if res and last_close > res:
        breakout_status = "BULLISH_BREAKOUT"
    elif sup and last_close < sup:
        breakout_status = "BEARISH_BREAKDOWN"
    elif res and last_high > res and last_close <= res:
        false_breakout = "FALSE_BULLISH_BREAKOUT"
    elif sup and last_low < sup and last_close >= sup:
        false_breakout = "FALSE_BEARISH_BREAKDOWN"

    # Sideways market detection
    is_sideways = bool(
        (adx14 is not None and adx14 < 18.0)
        or (ema_spread_pct < 0.035 and swing["structure"] == "MIXED")
    )
    if adx14 is not None and adx14 >= 25.0:
        trend_strength = "STRONG"
    elif adx14 is not None and adx14 >= 18.0:
        trend_strength = "MODERATE"
    else:
        trend_strength = "WEAK_SIDEWAYS"

    return {
        "status": "ok",
        "last_close": round(last_close, 2),
        "ema9": round(ema9_val, 2),
        "ema21": round(ema21_val, 2),
        "ema_trend": "BULLISH" if ema9_val > ema21_val else ("BEARISH" if ema9_val < ema21_val else "FLAT"),
        "rsi14": rsi_val,
        "vwap": round(vwap, 2),
        "vwap_source": vwap_source,
        "macd_line": round(float(macd_line.iloc[-1]), 3),
        "macd_signal": round(float(macd_signal.iloc[-1]), 3),
        "macd_histogram": round(float(macd_hist.iloc[-1]), 3),
        "supertrend_value": supertrend_val,
        "supertrend_direction": supertrend_dir,
        "atr14": atr14,
        "adx14": adx14,
        "trend_strength": trend_strength,
        "is_sideways": is_sideways,
        "has_volume_data": has_volume_data,
        "volume_ratio": vol_ratio,
        "volume_confirmed": (vol_ratio is not None and vol_ratio >= 1.1) if has_volume_data else None,
        "swing_structure": swing["structure"],
        "support": swing["support"],
        "resistance": swing["resistance"],
        "candle_pattern": candle_pattern,
        "breakout_status": breakout_status,
        "false_breakout": false_breakout,
        **session_levels,
        "candle_count": len(df),
    }


def analyze_multi_timeframe(candles_by_tf: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Compute indicators across 1m, 5m, and 15m timeframes and derive alignment summary."""
    tf_results = {
        tf: calculate_indicators(candles_by_tf.get(tf) or [])
        for tf in ("1m", "5m", "15m")
    }
    valid_tfs = [tf for tf, res in tf_results.items() if res.get("status") == "ok"]
    bull_count = sum(1 for tf in valid_tfs if tf_results[tf].get("ema_trend") == "BULLISH")
    bear_count = sum(1 for tf in valid_tfs if tf_results[tf].get("ema_trend") == "BEARISH")

    if len(valid_tfs) >= 2 and bull_count == len(valid_tfs):
        alignment = "ALIGNED_BULLISH"
    elif len(valid_tfs) >= 2 and bear_count == len(valid_tfs):
        alignment = "ALIGNED_BEARISH"
    elif bull_count >= 2:
        alignment = "LEANING_BULLISH"
    elif bear_count >= 2:
        alignment = "LEANING_BEARISH"
    else:
        alignment = "MIXED"

    return {
        "timeframes": tf_results,
        "alignment": alignment,
        "valid_timeframes": valid_tfs,
    }
