from typing import Any

from .config import settings
from .database import db, today_ist_str


def calculate_indian_options_charges(
    entry_price: float,
    exit_price: float,
    lot_size: int,
    exchange: str = "NFO",
    slippage_pct: float | None = None,
) -> dict[str, float]:
    """
    Calculate realistic Angel One intraday options buying round-trip statutory charges and slippage:
    - Brokerage: ₹20 per executed order (₹40 round-trip)
    - STT: 0.1% on sell value (options)
    - Exchange txn charges: ~0.03503% (NFO) / ~0.0325% (BFO) on total turnover
    - SEBI turnover charges: ₹10 per crore (0.0001%)
    - IPFT: 0.005% on NFO turnover
    - Stamp duty: 0.003% on buy value
    - GST: 18% on (Brokerage + Exchange txn + SEBI + IPFT)
    """
    qty = max(int(lot_size), 0)
    buy_value = max(entry_price, 0.0) * qty
    sell_value = max(exit_price, 0.0) * qty
    turnover = buy_value + sell_value

    brokerage = 40.0 if qty > 0 else 0.0
    stt = round(sell_value * 0.001, 2)
    exch_rate = 0.000325 if exchange.upper() in {"BFO", "BSE"} else 0.0003503
    exchange_charges = round(turnover * exch_rate, 2)
    sebi_charges = round(turnover * 0.000001, 2)
    ipft = round(turnover * 0.00005, 2) if exchange.upper() in {"NFO", "NSE"} else 0.0
    stamp_duty = round(buy_value * 0.00003, 2)
    gst = round(0.18 * (brokerage + exchange_charges + sebi_charges + ipft), 2)

    slip_rate = settings.estimated_slippage_pct if slippage_pct is None else slippage_pct
    estimated_slippage = round(turnover * slip_rate, 2)
    total_statutory = round(brokerage + stt + exchange_charges + sebi_charges + ipft + stamp_duty + gst, 2)

    return {
        "buy_value": round(buy_value, 2),
        "sell_value": round(sell_value, 2),
        "turnover": round(turnover, 2),
        "brokerage": round(brokerage, 2),
        "stt": stt,
        "exchange_charges": exchange_charges,
        "sebi_charges": sebi_charges,
        "ipft": ipft,
        "stamp_duty": stamp_duty,
        "gst": gst,
        "total_statutory_charges": total_statutory,
        "estimated_slippage": estimated_slippage,
        "total_cost_with_slippage": round(total_statutory + estimated_slippage, 2),
    }


class RiskManager:
    """
    Hard capital protection & intraday risk guardrails.
    Limits are hard restrictions, not suggestions.
    """

    def get_account_risk_status(self, session_date: str | None = None) -> dict[str, Any]:
        sdate = session_date or today_ist_str()
        state = db.get_or_init_daily_state(sdate)
        open_trades = db.get_open_trades(sdate)
        starting_capital = float(state["starting_capital"])
        realised_pnl = float(state["realised_pnl"])
        unrealised_pnl = float(state["unrealised_pnl"])

        max_risk_per_trade = round(starting_capital * settings.max_risk_per_trade_pct, 2)
        max_daily_loss = round(starting_capital * settings.max_daily_loss_pct, 2)
        locked_Capital_in_open = sum(float(t["entry_price"]) * int(t["lot_size"]) for t in open_trades)
        available_balance = round(starting_capital + realised_pnl - locked_Capital_in_open, 2)

        daily_loss_reached = realised_pnl <= -max_daily_loss
        max_trades_reached = int(state["trades_taken"]) >= settings.max_trades_per_day
        max_open_reached = len(open_trades) >= settings.max_simultaneous_positions

        lock_reasons: list[str] = []
        if daily_loss_reached:
            lock_reasons.append(f"Daily loss limit reached ({realised_pnl:.2f} <= -{max_daily_loss:.2f})")
        if max_trades_reached:
            lock_reasons.append(f"Max trades/day reached ({state['trades_taken']}/{settings.max_trades_per_day})")
        if max_open_reached:
            lock_reasons.append(f"Max simultaneous positions open ({len(open_trades)}/{settings.max_simultaneous_positions})")
        if state["locked_out"] and state.get("lock_reason"):
            lock_reasons.append(str(state["lock_reason"]))

        return {
            "session_date": sdate,
            "initial_capital": starting_capital,
            "available_balance": available_balance,
            "realised_pnl": round(realised_pnl, 2),
            "unrealised_pnl": round(unrealised_pnl, 2),
            "daily_profit_aspiration": settings.daily_profit_aspiration,
            "daily_profit_aspiration_note": "Aspirational only — profits are uncertain and never guaranteed.",
            "max_risk_per_trade_pct": round(settings.max_risk_per_trade_pct * 100, 2),
            "max_risk_per_trade_inr": max_risk_per_trade,
            "max_daily_loss_pct": round(settings.max_daily_loss_pct * 100, 2),
            "max_daily_loss_inr": max_daily_loss,
            "trades_taken_today": int(state["trades_taken"]),
            "max_trades_per_day": settings.max_trades_per_day,
            "open_positions_count": len(open_trades),
            "max_simultaneous_positions": settings.max_simultaneous_positions,
            "can_open_new_trade": len(lock_reasons) == 0,
            "lock_reasons": lock_reasons,
            "rules": {
                "no_averaging_down": True,
                "no_martingale": True,
                "no_revenge_trading": True,
                "no_forced_trades": True,
                "no_overnight_positions": True,
                "read_only_manual_execution": True,
            },
        }

    def evaluate_trade_candidate(
        self,
        entry_price: float,
        stop_loss: float,
        target_1: float,
        lot_size: int,
        exchange: str,
        session_date: str | None = None,
    ) -> dict[str, Any]:
        """
        Validate a candidate option trade against all capital, charges, slippage,
        risk/reward (>=1:2), 1% max trade risk, and 2% max daily loss limits.
        """
        risk_status = self.get_account_risk_status(session_date)
        reasons: list[str] = list(risk_status["lock_reasons"])

        if entry_price <= 0 or stop_loss <= 0 or target_1 <= entry_price or stop_loss >= entry_price:
            reasons.append("Invalid entry, stop-loss, or target price geometry")
            return {"approved": False, "reasons": reasons, "risk_status": risk_status}

        risk_per_unit = entry_price - stop_loss
        reward_per_unit = target_1 - entry_price
        rr_ratio = round(reward_per_unit / risk_per_unit, 2) if risk_per_unit > 0 else 0.0
        if rr_ratio < settings.min_risk_reward:
            reasons.append(f"Risk/reward {rr_ratio:.2f} below required 1:{settings.min_risk_reward:.1f}")

        sl_charges = calculate_indian_options_charges(entry_price, stop_loss, lot_size, exchange)
        t1_charges = calculate_indian_options_charges(entry_price, target_1, lot_size, exchange)

        total_investment = round(entry_price * lot_size, 2)
        safety_buffer = round(total_investment * 0.02 + sl_charges["total_cost_with_slippage"], 2)
        required_capital = round(total_investment + safety_buffer, 2)

        available = float(risk_status["available_balance"])
        if required_capital > available:
            reasons.append(
                f"Insufficient capital for 1 lot: needs ₹{required_capital:.2f} (premium + charges/buffer) > available ₹{available:.2f}"
            )

        max_estimated_loss = round(
            (entry_price - stop_loss) * lot_size + sl_charges["total_cost_with_slippage"], 2
        )
        max_allowed_trade_loss = float(risk_status["max_risk_per_trade_inr"])
        if max_estimated_loss > max_allowed_trade_loss:
            reasons.append(
                f"Single-lot max loss ₹{max_estimated_loss:.2f} (incl. charges/slippage) exceeds {risk_status['max_risk_per_trade_pct']}% limit ₹{max_allowed_trade_loss:.2f}"
            )

        potential_gross_profit = round((target_1 - entry_price) * lot_size, 2)
        estimated_net_profit = round(potential_gross_profit - t1_charges["total_cost_with_slippage"], 2)
        if estimated_net_profit <= 0:
            reasons.append(
                f"Net profit at Target 1 after charges/slippage is non-positive (₹{estimated_net_profit:.2f})"
            )

        remaining_daily_loss_budget = round(
            float(risk_status["max_daily_loss_inr"]) + float(risk_status["realised_pnl"]), 2
        )
        if max_estimated_loss > remaining_daily_loss_budget:
            reasons.append(
                f"Trade risk ₹{max_estimated_loss:.2f} exceeds remaining daily loss budget ₹{remaining_daily_loss_budget:.2f}"
            )

        return {
            "approved": len(reasons) == 0,
            "reasons": reasons,
            "lot_size": lot_size,
            "total_investment": total_investment,
            "required_capital_with_buffer": required_capital,
            "max_estimated_loss": max_estimated_loss,
            "potential_gross_profit": potential_gross_profit,
            "estimated_net_profit": estimated_net_profit,
            "risk_reward_ratio": rr_ratio,
            "charges_at_target_1": t1_charges,
            "charges_at_stop_loss": sl_charges,
            "risk_status": risk_status,
        }


risk_manager = RiskManager()
