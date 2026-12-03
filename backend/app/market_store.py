from datetime import datetime, timezone
from threading import RLock
from .schemas import MarketSnapshot

_lock = RLock()
_snapshot = MarketSnapshot(
    mode="offline",
    updated_at=datetime.now(timezone.utc).isoformat(),
    notes=["FEED OFFLINE: no live Angel One feed connected. No prices are fabricated."],
)


def get_snapshot() -> dict:
    with _lock:
        return _snapshot.model_dump()


def replace_snapshot(data: dict) -> None:
    global _snapshot
    with _lock:
        _snapshot = MarketSnapshot(**data)


def set_demo_mode_note(note: str) -> None:
    global _snapshot
    with _lock:
        current = _snapshot.model_dump()
        current["mode"] = "offline"
        current["notes"] = [note]
        current["updated_at"] = datetime.now(timezone.utc).isoformat()
        _snapshot = MarketSnapshot(**current)
