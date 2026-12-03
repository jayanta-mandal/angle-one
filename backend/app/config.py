from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application configuration loaded from backend/.env without exposing secrets."""

    app_mode: str = "demo"
    host: str = "127.0.0.1"
    port: int = 8000
    frontend_origin: str = "http://localhost:5173"

    # Angel One SmartAPI credentials (server-side only)
    angel_api_key: str = ""
    angel_client_code: str = ""
    angel_pin: str = ""
    angel_totp_secret: str = ""

    # Optional OpenAI API settings
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"

    # Capital & Hard Risk Limits
    initial_capital: float = 5000.0
    daily_profit_aspiration: float = 700.0  # Aspirational only; never guaranteed
    max_risk_per_trade_pct: float = 0.01  # 1% max risk per trade
    max_daily_loss_pct: float = 0.02  # 2% max daily loss
    max_simultaneous_positions: int = 1
    max_trades_per_day: int = 2
    min_risk_reward: float = 2.0  # At least 1:2 R:R

    # Reliability, Liquidity & Signal Guards
    stale_feed_seconds: int = 15
    signal_expiry_minutes: int = 15
    signal_cooldown_seconds: int = 180
    max_bid_ask_spread_pct: float = 0.03
    min_option_volume: int = 1000
    min_option_oi: int = 5000
    estimated_slippage_pct: float = 0.005

    # Storage & Instrument Master
    instrument_master_url: str = (
        "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
    )
    instrument_cache_path: str = str(BACKEND_DIR / "data" / "OpenAPIScripMaster.json")
    sqlite_db_path: str = str(BACKEND_DIR / "data" / "trading_system.db")
    exchange_holidays_path: str = str(BACKEND_DIR / "data" / "exchange_holidays.json")

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def has_angel_credentials(self) -> bool:
        return all(
            bool(v and v.strip())
            for v in (
                self.angel_api_key,
                self.angel_client_code,
                self.angel_pin,
                self.angel_totp_secret,
            )
        )

    def missing_angel_credentials(self) -> list[str]:
        mapping = {
            "ANGEL_API_KEY": self.angel_api_key,
            "ANGEL_CLIENT_CODE": self.angel_client_code,
            "ANGEL_PIN": self.angel_pin,
            "ANGEL_TOTP_SECRET": self.angel_totp_secret,
        }
        return [k for k, v in mapping.items() if not (v and v.strip())]

    def public_summary(self) -> dict:
        """Return safe non-secret configuration metadata for UI/API."""
        return {
            "app_mode": self.app_mode,
            "read_only": True,
            "manual_execution_only": True,
            "angel_credentials_configured": self.has_angel_credentials(),
            "missing_angel_credentials": self.missing_angel_credentials(),
            "openai_configured": bool(self.openai_api_key and self.openai_api_key.strip()),
            "initial_capital": self.initial_capital,
            "daily_profit_aspiration": self.daily_profit_aspiration,
            "max_risk_per_trade_pct": self.max_risk_per_trade_pct,
            "max_daily_loss_pct": self.max_daily_loss_pct,
            "max_simultaneous_positions": self.max_simultaneous_positions,
            "max_trades_per_day": self.max_trades_per_day,
            "min_risk_reward": self.min_risk_reward,
            "stale_feed_seconds": self.stale_feed_seconds,
        }


settings = Settings()
