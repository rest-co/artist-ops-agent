from datetime import datetime, timedelta
from threading import Lock

from app.timezone import as_kst, now_kst


COOLDOWN = timedelta(minutes=30)
_locks = {
    name: Lock()
    for name in (
        "news",
        "youtube_active",
        "youtube_historical",
        "youtube_active_video",
        "youtube_active_shorts",
        "youtube_historical_video",
        "youtube_historical_shorts",
        "wiki",
    )
}


def lock_for(name: str) -> Lock:
    return _locks[name]


def remaining_until(last_at: datetime | None, *, now: datetime | None = None) -> int:
    if last_at is None:
        return 0
    now = now or now_kst()
    if last_at.tzinfo is None:
        last_at = as_kst(last_at)
    return max(0, int((last_at + COOLDOWN - now).total_seconds()))


def control_payload(
    *, last_at: datetime | None, running: bool, cooldown: bool
) -> dict:
    remaining = remaining_until(last_at) if cooldown else 0
    return {
        "running": running,
        "cooldown": remaining > 0,
        "remaining_seconds": remaining,
        "can_collect": not running and remaining == 0,
    }
