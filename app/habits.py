from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Jerusalem")
MIN_POSTS = 10
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _top(counter: Counter, n: int = 2) -> list[int]:
    return [k for k, _ in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]


def compute_habits(timestamps: list[str]) -> dict | None:
    local = []
    for ts in timestamps:
        try:
            dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        except ValueError:
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo("UTC"))
        local.append(dt.astimezone(TZ))
    if len(local) < MIN_POSTS:
        return None
    days = Counter(d.weekday() for d in local)
    hours = Counter(d.hour for d in local)
    top_days = _top(days)
    return {
        "n_posts": len(local),
        "top_days": [DAYS[i] for i in top_days],
        "top_hours": [f"{h:02d}:00" for h in _top(hours)],
        "share": round(sum(days[i] for i in top_days) / len(local), 2),
    }
