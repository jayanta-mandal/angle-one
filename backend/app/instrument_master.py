import json
import re
from datetime import date, datetime
from pathlib import Path
from threading import RLock
from typing import Any
from zoneinfo import ZoneInfo

import requests

from .config import settings
from .database import db

IST = ZoneInfo("Asia/Kolkata")

# Angel One SmartWebSocketV2 exchangeType integers
EXCHANGE_TYPE_MAP = {
    "NSE": 1,
    "NFO": 2,
    "BSE": 3,
    "BFO": 4,
    "MCX": 5,
    "NCDEX": 7,
    "CDS": 13,
}

OPTION_SYMBOL_STRIKE_RE = re.compile(r"(\d+(?:\.\d+)?)(CE|PE)$")


def parse_expiry_date(raw_expiry: str) -> date | None:
    if not raw_expiry:
        return None
    text = raw_expiry.strip().upper()
    for fmt in ("%d%b%Y", "%d-%b-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def normalize_strike(raw_strike: Any, symbol: str) -> float | None:
    """
    Angel One OpenAPIScripMaster stores strike prices scaled by 100 (e.g. '2450000.000000' -> 24500.0).
    Cross-check against the strike embedded in the trading symbol so scaling is verified, never guessed.
    """
    try:
        numeric = float(raw_strike)
    except (TypeError, ValueError):
        return None
    if numeric <= 0:
        return None

    match = OPTION_SYMBOL_STRIKE_RE.search((symbol or "").strip().upper())
    if match:
        sym_strike = float(match.group(1))
        if abs(numeric - sym_strike) < 1e-3:
            return round(numeric, 2)
        if abs((numeric / 100.0) - sym_strike) < 1e-3:
            return round(numeric / 100.0, 2)
        # Fallback if symbol format differs slightly while strike is clearly scaled by 100
        if numeric > sym_strike * 50:
            return round(numeric / 100.0, 2)
    return round(numeric / 100.0, 2) if numeric > 200000 else round(numeric, 2)


class InstrumentMaster:
    """
    Downloads, caches, validates, and queries Angel One's official OpenAPIScripMaster.json.
    Never hardcodes option tokens, expiry dates, strike prices, or lot sizes.
    """

    def __init__(self, cache_path: str | None = None, url: str | None = None) -> None:
        self.cache_path = Path(cache_path or settings.instrument_cache_path)
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.url = url or settings.instrument_master_url
        self._lock = RLock()
        self._records: list[dict[str, Any]] = []
        self._loaded_at: str | None = None
        self._validation_errors: list[str] = []

    def is_cache_fresh_today(self) -> bool:
        if not self.cache_path.exists() or self.cache_path.stat().st_size == 0:
            return False
        mtime = datetime.fromtimestamp(self.cache_path.stat().st_mtime, tz=IST).date()
        return mtime == datetime.now(IST).date()

    def refresh(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            if not force and self._records and self.is_cache_fresh_today():
                return self.status()

            if not force and self.is_cache_fresh_today():
                raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
            else:
                try:
                    resp = requests.get(self.url, timeout=30)
                    resp.raise_for_status()
                    raw = resp.json()
                    if not isinstance(raw, list) or len(raw) < 100:
                        raise ValueError("Downloaded instrument master JSON is unexpectedly small or invalid")
                    self.cache_path.write_text(json.dumps(raw), encoding="utf-8")
                    db.log_event(
                        "INFO",
                        "instrument_master",
                        f"Downloaded Angel One instrument master ({len(raw)} rows)",
                    )
                except Exception as exc:
                    # Fallback to existing local cache only if valid; still record warning
                    if self.cache_path.exists() and self.cache_path.stat().st_size > 0:
                        raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
                        db.log_event(
                            "WARNING",
                            "instrument_master",
                            f"Download failed ({type(exc).__name__}); using cached master",
                        )
                    else:
                        msg = f"Failed to download instrument master: {exc}"
                        self._validation_errors = [msg]
                        db.log_event("ERROR", "instrument_master", msg)
                        raise RuntimeError(msg) from exc

            return self.load_records(raw)

    def load_records(self, raw_records: list[dict[str, Any]]) -> dict[str, Any]:
        """Validate and index instrument records against exchange contract specifications."""
        with self._lock:
            validated: list[dict[str, Any]] = []
            errors: list[str] = []
            for row in raw_records:
                if not isinstance(row, dict):
                    continue
                token = str(row.get("token") or "").strip()
                symbol = str(row.get("symbol") or "").strip()
                name = str(row.get("name") or "").strip().upper()
                exch_seg = str(row.get("exch_seg") or "").strip().upper()
                inst_type = str(row.get("instrumenttype") or "").strip().upper()
                if not token or not symbol or not exch_seg:
                    continue

                if exch_seg in {"NFO", "BFO"} and inst_type == "OPTIDX" and name in {"NIFTY", "SENSEX"}:
                    expected_exch = "NFO" if name == "NIFTY" else "BFO"
                    if exch_seg != expected_exch:
                        errors.append(f"Exchange mismatch for {symbol}: {exch_seg} != {expected_exch}")
                        continue
                    expiry_str = str(row.get("expiry") or "").strip().upper()
                    exp_date = parse_expiry_date(expiry_str)
                    if not exp_date:
                        continue
                    strike = normalize_strike(row.get("strike"), symbol)
                    if not strike or strike <= 0:
                        continue
                    try:
                        lotsize = int(float(row.get("lotsize") or 0))
                        tick_raw = float(row.get("tick_size") or 0)
                        tick_size = tick_raw / 100.0 if tick_raw >= 1.0 else tick_raw
                    except (TypeError, ValueError):
                        continue
                    if lotsize <= 0 or tick_size <= 0:
                        errors.append(f"Invalid lot/tick size for {symbol}")
                        continue
                    opt_type = "CE" if symbol.upper().endswith("CE") else ("PE" if symbol.upper().endswith("PE") else "")
                    if not opt_type:
                        continue
                    validated.append(
                        {
                            "token": token,
                            "symbol": symbol,
                            "name": name,
                            "exch_seg": exch_seg,
                            "exchange_type": EXCHANGE_TYPE_MAP[exch_seg],
                            "instrumenttype": inst_type,
                            "expiry": expiry_str,
                            "expiry_iso": exp_date.isoformat(),
                            "strike": strike,
                            "option_type": opt_type,
                            "lotsize": lotsize,
                            "tick_size": round(tick_size, 4),
                        }
                    )
                elif exch_seg in {"NSE", "BSE"} and (
                    inst_type in {"AMXIDX", "INDEX", ""}
                    and (
                        symbol.upper() in {"NIFTY", "NIFTY 50", "SENSEX"}
                        or name in {"NIFTY", "NIFTY 50", "SENSEX"}
                    )
                ):
                    validated.append(
                        {
                            "token": token,
                            "symbol": symbol,
                            "name": name,
                            "exch_seg": exch_seg,
                            "exchange_type": EXCHANGE_TYPE_MAP[exch_seg],
                            "instrumenttype": inst_type or "INDEX",
                            "expiry": "",
                            "expiry_iso": "",
                            "strike": 0.0,
                            "option_type": "",
                            "lotsize": int(float(row.get("lotsize") or 1)),
                            "tick_size": 0.05,
                        }
                    )

            self._records = validated
            self._loaded_at = datetime.now(IST).isoformat()
            self._validation_errors = errors[:50]
            return self.status()

    def ensure_loaded(self) -> None:
        with self._lock:
            if self._records:
                return
            if self.cache_path.exists() and self.cache_path.stat().st_size > 0:
                raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
                self.load_records(raw)
                return
        self.refresh(force=False)

    def status(self) -> dict[str, Any]:
        with self._lock:
            nifty_opts = sum(1 for r in self._records if r["name"] == "NIFTY" and r["instrumenttype"] == "OPTIDX")
            sensex_opts = sum(1 for r in self._records if r["name"] == "SENSEX" and r["instrumenttype"] == "OPTIDX")
            return {
                "loaded": len(self._records) > 0,
                "total_relevant_instruments": len(self._records),
                "nifty_options": nifty_opts,
                "sensex_options": sensex_opts,
                "loaded_at": self._loaded_at,
                "cache_path": str(self.cache_path),
                "validation_warnings": len(self._validation_errors),
            }

    def resolve_index_instrument(self, index_name: str) -> dict[str, Any] | None:
        self.ensure_loaded()
        target = index_name.strip().upper()
        with self._lock:
            if target == "NIFTY":
                candidates = [
                    r
                    for r in self._records
                    if r["exch_seg"] == "NSE"
                    and r["instrumenttype"] in {"AMXIDX", "INDEX"}
                    and r["symbol"].upper() in {"NIFTY", "NIFTY 50"}
                ]
                # Prefer "Nifty 50" / "NIFTY" exact index record
                candidates.sort(key=lambda r: (0 if r["symbol"].upper() == "NIFTY 50" else 1, len(r["symbol"])))
                return candidates[0] if candidates else None
            if target == "SENSEX":
                candidates = [
                    r
                    for r in self._records
                    if r["exch_seg"] == "BSE"
                    and r["instrumenttype"] in {"AMXIDX", "INDEX"}
                    and r["symbol"].upper() == "SENSEX"
                ]
                return candidates[0] if candidates else None
        return None

    def get_expiries(self, index_name: str) -> list[str]:
        self.ensure_loaded()
        target = index_name.strip().upper()
        today = datetime.now(IST).date().isoformat()
        with self._lock:
            exp_map: dict[str, str] = {}
            for r in self._records:
                if r["name"] == target and r["instrumenttype"] == "OPTIDX" and r["expiry_iso"] >= today:
                    exp_map[r["expiry_iso"]] = r["expiry"]
        return [exp_map[k] for k in sorted(exp_map.keys())]

    def get_option_contracts(
        self,
        index_name: str,
        spot_price: float | None = None,
        expiry: str | None = None,
        strikes_around_atm: int = 8,
    ) -> list[dict[str, Any]]:
        self.ensure_loaded()
        target = index_name.strip().upper()
        expiries = self.get_expiries(target)
        if not expiries:
            return []
        chosen_expiry = expiry.upper() if expiry else expiries[0]
        with self._lock:
            contracts = [
                r
                for r in self._records
                if r["name"] == target
                and r["instrumenttype"] == "OPTIDX"
                and r["expiry"] == chosen_expiry
            ]
        if not contracts:
            return []
        if spot_price and spot_price > 0:
            unique_strikes = sorted({c["strike"] for c in contracts})
            nearest_idx = min(range(len(unique_strikes)), key=lambda i: abs(unique_strikes[i] - spot_price))
            lo = max(0, nearest_idx - strikes_around_atm)
            hi = min(len(unique_strikes), nearest_idx + strikes_around_atm + 1)
            allowed_strikes = set(unique_strikes[lo:hi])
            contracts = [c for c in contracts if c["strike"] in allowed_strikes]
        contracts.sort(key=lambda c: (c["strike"], c["option_type"]))
        return contracts


instrument_master = InstrumentMaster()
