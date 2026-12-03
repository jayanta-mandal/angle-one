from typing import Any, Literal
from pydantic import BaseModel, Field


class Candle(BaseModel):
    time: str
    open: float
    high: float
    low: float
    close: float
    volume: float = 0


class OptionQuote(BaseModel):
    symbol: str
    strike: float
    option_type: Literal["CE", "PE"]
    expiry: str
    ltp: float | None = None
    volume: int | None = None
    oi: int | None = None
    bid: float | None = None
    ask: float | None = None


class MarketSnapshot(BaseModel):
    mode: str = "offline"
    updated_at: str | None = None
    indices: dict = Field(default_factory=dict)
    candles: dict[str, list[Candle]] = Field(default_factory=dict)
    options: list[OptionQuote] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class AnalysisRequest(BaseModel):
    symbol: Literal["NIFTY", "SENSEX"] = "NIFTY"
    snapshot: dict[str, Any]


class PaperTradeOpenRequest(BaseModel):
    signal_uid: str | None = None
    mode: Literal["paper", "manual_journal"] = "paper"
    index_name: Literal["NIFTY", "SENSEX"]
    decision: Literal["BUY CE", "BUY PE"]
    option_symbol: str
    instrument_token: str | None = None
    strike_price: float
    option_type: Literal["CE", "PE"]
    expiry: str
    lot_size: int = Field(gt=0)
    entry_price: float = Field(gt=0)
    stop_loss: float = Field(gt=0)
    target_1: float = Field(gt=0)
    target_2: float = Field(gt=0)
    notes: str = ""


class PaperTradeCloseRequest(BaseModel):
    exit_price: float = Field(gt=0)
    exit_reason: str = "MANUAL_EXIT"


class BacktestRequest(BaseModel):
    index_name: Literal["NIFTY", "SENSEX"] = "NIFTY"
    regime: Literal["mixed", "trending", "sideways", "volatile"] = "mixed"
    premium_base: float = Field(default=55.0, gt=1.0, le=5000.0)
    lot_size: int | None = Field(default=None, gt=0)
    enforce_strict_1pct_risk: bool = False


class BrokerageCalcRequest(BaseModel):
    entry_price: float = Field(gt=0)
    exit_price: float = Field(gt=0)
    lot_size: int = Field(gt=0)
    exchange: Literal["NFO", "BFO"] = "NFO"
    slippage_pct: float | None = Field(default=None, ge=0.0, le=0.1)
