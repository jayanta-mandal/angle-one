"""
SmartAPI WebSocket V2 feed entrypoint preserving starter compatibility.
Delegates to WebSocketManager and MarketDataService using validated instrument master tokens.
"""
from .market_data import market_data_service
from .market_store import set_demo_mode_note
from .websocket_manager import ws_manager


def start_feed(session: dict, subscriptions: list[dict]) -> None:
    if not subscriptions:
        set_demo_mode_note("FEED OFFLINE: Authenticated, waiting for verified instrument subscriptions.")
        market_data_service.start_live_pipeline()
        return

    from .config import settings

    ws_manager.start(
        auth_token=session["jwt_token"],
        api_key=settings.angel_api_key.strip(),
        client_code=settings.angel_client_code.strip(),
        feed_token=session["feed_token"],
        subscriptions=subscriptions,
    )
