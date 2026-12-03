import math
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .config import settings
from .instrument_master import instrument_master, parse_expiry_date

IST = ZoneInfo("Asia/Kolkata")


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def compute_black_scholes_greeks(
    spot: float,
    strike: float,
    time_to_expiry_years: float,
    option_type: str,
    iv: float = 0.15,
    rate: float = 0.065,
) -> dict[str, float]:
    """
    Fallback analytical Black-Scholes Greeks when broker optionGreek endpoint
    is unavailable for an index/contract (marked clearly as computed).
    """
    t = max(time_to_expiry_years, 1.0 / (365.0 * 24.0))
    sigma = max(iv, 0.05)
    sqrt_t = math.sqrt(t)
    d1 = (math.log(spot / strike) + (rate + 0.5 * sigma * sigma) * t) / (sigma * sqrt_t)
    d2 = d1 - sigma * sqrt_t
    pdf_d1 = _norm_pdf(d1)

    if option_type == "CE":
        delta = _norm_cdf(d1)
        theta_annual = -(spot * pdf_d1 * sigma) / (2.0 * sqrt_t) - rate * strike * math.exp(-rate * t) * _norm_cdf(d2)
    else:
        delta = _norm_cdf(d1) - 1.0
        theta_annual = -(spot * pdf_d1 * sigma) / (2.0 * sqrt_t) + rate * strike * math.exp(-rate * t) * _norm_cdf(-d2)

    gamma = pdf_d1 / (spot * sigma * sqrt_t)
    vega = spot * pdf_d1 * sqrt_t / 100.0
    return {
        "delta": round(delta, 4),
        "gamma": round(gamma, 6),
        "theta": round(theta_annual / 365.0, 4),
        "vega": round(vega, 4),
        "iv": round(sigma * 100.0, 2),
        "greeks_source": "computed_bs",
    }


def estimate_implied_volatility(
    spot: float,
    strike: float,
    time_to_expiry_years: float,
    market_price: float,
    option_type: str,
    rate: float = 0.065,
) -> float | None:
    if spot <= 0 or strike <= 0 or market_price <= 0:
        return None
    t = max(time_to_expiry_years, 1.0 / (365.0 * 24.0))
    intrinsic = max(0.0, spot - strike) if option_type == "CE" else max(0.0, strike - spot)
    if market_price <= intrinsic:
        return None

    low, high = 0.03, 2.0
    for _ in range(30):
        mid = 0.5 * (low + high)
        sqrt_t = math.sqrt(t)
        d1 = (math.log(spot / strike) + (rate + 0.5 * mid * mid) * t) / (mid * sqrt_t)
        d2 = d1 - mid * sqrt_t
        if option_type == "CE":
            price = spot * _norm_cdf(d1) - strike * math.exp(-rate * t) * _norm_cdf(d2)
        else:
            price = strike * math.exp(-rate * t) * _norm_cdf(-d2) - spot * _norm_cdf(-d1)
        if abs(price - market_price) < 0.05:
            return mid
        if price > market_price:
            high = mid
        else:
            low = mid
    return 0.5 * (low + high)


def build_option_chain(
    index_name: str,
    spot_price: float | None,
    quotes_by_token: dict[str, dict[str, Any]],
    broker_greeks_by_symbol: dict[str, dict[str, Any]] | None = None,
    previous_oi_by_token: dict[str, int] | None = None,
    expiry: str | None = None,
    strikes_around_atm: int = 8,
) -> dict[str, Any]:
    """
    Construct validated option-chain rows and analytics (PCR, OI S/R, liquidity, spread, Greeks)
    from live broker quotes and the validated Angel One instrument master.
    """
    idx = index_name.strip().upper()
    if not spot_price or spot_price <= 0:
        return {
            "index": idx,
            "status": "FEED OFFLINE",
            "expiry": None,
            "expiries": [],
            "spot_price": None,
            "atm_strike": None,
            "pcr": None,
            "total_call_oi": 0,
            "total_put_oi": 0,
            "total_call_oi_change": 0,
            "total_put_oi_change": 0,
            "oi_resistance_strike": None,
            "oi_support_strike": None,
            "rows": [],
            "contracts": [],
        }

    expiries = instrument_master.get_expiries(idx)
    if not expiries:
        return {
            "index": idx,
            "status": "NO_EXPIRIES",
            "expiry": None,
            "expiries": [],
            "spot_price": spot_price,
            "atm_strike": None,
            "pcr": None,
            "total_call_oi": 0,
            "total_put_oi": 0,
            "total_call_oi_change": 0,
            "total_put_oi_change": 0,
            "oi_resistance_strike": None,
            "oi_support_strike": None,
            "rows": [],
            "contracts": [],
        }

    chosen_expiry = expiry.upper() if expiry and expiry.upper() in expiries else expiries[0]
    contracts = instrument_master.get_option_contracts(
        idx, spot_price=spot_price, expiry=chosen_expiry, strikes_around_atm=strikes_around_atm
    )

    exp_date = parse_expiry_date(chosen_expiry)
    now_ist = datetime.now(IST)
    if exp_date:
        exp_dt = datetime(exp_date.year, exp_date.month, exp_date.day, 15, 30, tzinfo=IST)
        tte_years = max((exp_dt - now_ist).total_seconds(), 3600.0) / (365.0 * 86400.0)
    else:
        tte_years = 3.0 / 365.0

    broker_greeks = broker_greeks_by_symbol or {}
    prev_oi_map = previous_oi_by_token or {}

    enriched_contracts: list[dict[str, Any]] = []
    strikes_map: dict[float, dict[str, Any]] = {}

    total_call_oi = 0
    total_put_oi = 0
    total_call_oi_chg = 0
    total_put_oi_chg = 0
    call_oi_by_strike: dict[float, int] = {}
    put_oi_by_strike: dict[float, int] = {}

    for c in contracts:
        token = c["token"]
        quote = quotes_by_token.get(token) or {}
        ltp = quote.get("ltp")
        bid = quote.get("bid")
        ask = quote.get("ask")
        volume = quote.get("volume")
        oi = quote.get("oi")

        oi_change = None
        if oi is not None and token in prev_oi_map:
            oi_change = int(oi) - int(prev_oi_map[token])
        elif quote.get("oi_change") is not None:
            oi_change = int(quote["oi_change"])
        elif oi is not None and quote.get("oi_change_pct") is not None:
            pct = float(quote["oi_change_pct"])
            if (100.0 + pct) > 0:
                oi_change = int(round(oi - (oi / (1.0 + pct / 100.0))))

        spread = None
        spread_pct = None
        if bid is not None and ask is not None and bid > 0 and ask >= bid:
            spread = round(ask - bid, 2)
            mid = 0.5 * (bid + ask)
            spread_pct = round(spread / mid, 4) if mid > 0 else None

        liquid = bool(
            ltp
            and ltp > 0
            and (volume or 0) >= settings.min_option_volume
            and (oi or 0) >= settings.min_option_oi
            and (spread_pct is None or spread_pct <= settings.max_bid_ask_spread_pct)
        )

        # Greeks: prefer broker optionGreek response, else compute Black-Scholes when LTP exists
        g_broker = broker_greeks.get(c["symbol"]) or broker_greeks.get(f"{c['strike']}_{c['option_type']}")
        if g_broker:
            greeks = {
                "delta": g_broker.get("delta"),
                "gamma": g_broker.get("gamma"),
                "theta": g_broker.get("theta"),
                "vega": g_broker.get("vega"),
                "iv": g_broker.get("impliedVolatility") or g_broker.get("iv"),
                "greeks_source": "angel_optionGreek",
            }
        elif ltp and ltp > 0:
            iv_est = estimate_implied_volatility(spot_price, c["strike"], tte_years, ltp, c["option_type"])
            if iv_est:
                greeks = compute_black_scholes_greeks(spot_price, c["strike"], tte_years, c["option_type"], iv=iv_est)
            else:
                greeks = {"delta": None, "gamma": None, "theta": None, "vega": None, "iv": None, "greeks_source": None}
        else:
            greeks = {"delta": None, "gamma": None, "theta": None, "vega": None, "iv": None, "greeks_source": None}

        item = {
            "index": idx,
            "symbol": c["symbol"],
            "token": token,
            "exch_seg": c["exch_seg"],
            "strike": c["strike"],
            "option_type": c["option_type"],
            "expiry": c["expiry"],
            "expiry_iso": c["expiry_iso"],
            "lot_size": c["lotsize"],
            "tick_size": c["tick_size"],
            "ltp": ltp,
            "bid": bid,
            "ask": ask,
            "spread": spread,
            "spread_pct": spread_pct,
            "oi": oi,
            "oi_change": oi_change,
            "volume": volume,
            "liquid": liquid,
            **greeks,
        }
        enriched_contracts.append(item)

        strike_row = strikes_map.setdefault(c["strike"], {"strike": c["strike"], "CE": None, "PE": None})
        strike_row[c["option_type"]] = item

        if c["option_type"] == "CE":
            if oi:
                total_call_oi += int(oi)
                call_oi_by_strike[c["strike"]] = int(oi)
            if oi_change is not None:
                total_call_oi_chg += int(oi_change)
        else:
            if oi:
                total_put_oi += int(oi)
                put_oi_by_strike[c["strike"]] = int(oi)
            if oi_change is not None:
                total_put_oi_chg += int(oi_change)

    rows = [strikes_map[k] for k in sorted(strikes_map.keys())]
    atm_strike = min(rows, key=lambda r: abs(r["strike"] - spot_price))["strike"] if rows else None
    pcr = round(total_put_oi / total_call_oi, 3) if total_call_oi > 0 else None
    oi_resistance = max(call_oi_by_strike, key=call_oi_by_strike.get) if call_oi_by_strike else None
    oi_support = max(put_oi_by_strike, key=put_oi_by_strike.get) if put_oi_by_strike else None

    return {
        "index": idx,
        "status": "LIVE" if any(c["ltp"] is not None for c in enriched_contracts) else "NO_QUOTES",
        "expiry": chosen_expiry,
        "expiries": expiries,
        "spot_price": spot_price,
        "atm_strike": atm_strike,
        "pcr": pcr,
        "total_call_oi": total_call_oi,
        "total_put_oi": total_put_oi,
        "total_call_oi_change": total_call_oi_chg,
        "total_put_oi_change": total_put_oi_chg,
        "oi_resistance_strike": oi_resistance,
        "oi_support_strike": oi_support,
        "rows": rows,
        "contracts": enriched_contracts,
    }
