from dataclasses import dataclass
from datetime import datetime, timezone
from threading import RLock
from typing import Any

from .config import settings
from .database import db


@dataclass
class SmartSession:
    client: Any
    jwt_token: str
    refresh_token: str
    feed_token: str
    client_code_masked: str
    exchanges: list[str]
    authenticated_at: str


def _mask_client_code(code: str) -> str:
    clean = (code or "").strip()
    if len(clean) <= 3:
        return "***"
    return f"{clean[:2]}***{clean[-2:]}"


class SmartAuthManager:
    """Thread-safe server-side Angel One SmartAPI authentication manager."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._session: SmartSession | None = None
        self._last_error: str | None = None

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "authenticated": self._session is not None,
                "credentials_configured": settings.has_angel_credentials(),
                "missing_credentials": settings.missing_angel_credentials(),
                "client_code_masked": self._session.client_code_masked if self._session else None,
                "exchanges": self._session.exchanges if self._session else [],
                "authenticated_at": self._session.authenticated_at if self._session else None,
                "last_error": self._last_error,
            }

    def get_session(self) -> SmartSession | None:
        with self._lock:
            return self._session

    def login(self) -> dict[str, Any]:
        """Authenticate using TOTP and server-side .env credentials only."""
        missing = settings.missing_angel_credentials()
        if missing:
            msg = "Missing backend environment variables: " + ", ".join(missing)
            with self._lock:
                self._last_error = msg
            db.log_event("WARNING", "smartapi_auth", msg)
            raise RuntimeError(msg)

        import pyotp
        from SmartApi import SmartConnect

        with self._lock:
            try:
                client = SmartConnect(api_key=settings.angel_api_key.strip())
                totp = pyotp.TOTP(settings.angel_totp_secret.strip()).now()
                response = client.generateSession(
                    settings.angel_client_code.strip(),
                    settings.angel_pin.strip(),
                    totp,
                )
                if not response or not response.get("status"):
                    err_msg = (
                        response.get("message")
                        if isinstance(response, dict)
                        else "SmartAPI authentication failed"
                    )
                    self._last_error = str(err_msg)
                    db.log_event("ERROR", "smartapi_auth", f"Login rejected: {err_msg}")
                    raise RuntimeError(f"SmartAPI authentication failed: {err_msg}")

                data = response.get("data") or {}
                raw_jwt = str(data.get("jwtToken") or getattr(client, "access_token", "") or "")
                # generateSession prepends "Bearer " inside response['data']['jwtToken'],
                # while SmartConnect.access_token stores the raw token and SmartWebSocketV2
                # expects raw jwt or "Bearer ..." depending on SDK; SmartConnect keeps raw in client.access_token.
                jwt_token = raw_jwt.replace("Bearer ", "").strip()
                refresh_token = str(data.get("refreshToken") or getattr(client, "refresh_token", "") or "")
                feed_token = str(data.get("feedToken") or client.getfeedToken() or "")
                exchanges = list(data.get("exchanges") or [])

                if not jwt_token or not feed_token:
                    raise RuntimeError("SmartAPI session missing jwtToken or feedToken")

                self._session = SmartSession(
                    client=client,
                    jwt_token=jwt_token,
                    refresh_token=refresh_token,
                    feed_token=feed_token,
                    client_code_masked=_mask_client_code(settings.angel_client_code),
                    exchanges=exchanges,
                    authenticated_at=datetime.now(timezone.utc).isoformat(),
                )
                self._last_error = None
                db.log_event(
                    "INFO",
                    "smartapi_auth",
                    "SmartAPI authentication succeeded",
                    {"exchanges": exchanges, "client": self._session.client_code_masked},
                )
                return {
                    "client": client,
                    "jwt_token": jwt_token,
                    "refresh_token": refresh_token,
                    "feed_token": feed_token,
                    "exchanges": exchanges,
                    "client_code_masked": self._session.client_code_masked,
                }
            except Exception as exc:
                self._last_error = str(exc)
                raise

    def refresh_session(self) -> bool:
        with self._lock:
            if not self._session or not self._session.refresh_token:
                return False
            try:
                res = self._session.client.generateToken(self._session.refresh_token)
                if res and res.get("status"):
                    data = res.get("data") or {}
                    self._session.jwt_token = str(data.get("jwtToken") or self._session.jwt_token)
                    self._session.feed_token = str(data.get("feedToken") or self._session.feed_token)
                    self._session.authenticated_at = datetime.now(timezone.utc).isoformat()
                    db.log_event("INFO", "smartapi_auth", "SmartAPI session token refreshed")
                    return True
            except Exception as exc:
                self._last_error = str(exc)
                db.log_event("ERROR", "smartapi_auth", f"Token refresh failed: {type(exc).__name__}")
            return False

    def logout(self) -> None:
        with self._lock:
            if self._session:
                try:
                    self._session.client.terminateSession(settings.angel_client_code.strip())
                except Exception:
                    pass
                self._session = None
                db.log_event("INFO", "smartapi_auth", "SmartAPI session terminated")


auth_manager = SmartAuthManager()


def login() -> dict[str, Any]:
    """Backward-compatible wrapper returning authenticated SmartAPI session details."""
    return auth_manager.login()
