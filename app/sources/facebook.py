"""Facebook public posts via Apify. Best effort: logged-out Facebook usually shows little."""
import logging

import httpx

from ..config import Settings
from ..evidence import Evidence
from .apify import run_actor
from .base import SkipSource, SourceResult

log = logging.getLogger(__name__)
ACTOR = "apify~facebook-posts-scraper"
NOT_PUBLIC = "לא נראה פומבית"


async def run(urls: list[str], settings: Settings, client: httpx.AsyncClient, via: str = "username") -> SourceResult:
    if not settings.apify_token:
        raise SkipSource("לא הוגדר מפתח Apify")
    if not urls:
        raise SkipSource("לא נמצא חשבון פייסבוק")
    try:
        items = await run_actor(ACTOR, {"startUrls": [{"url": u} for u in urls], "resultsLimit": 20},
                                settings.apify_token, client)
    except (httpx.HTTPError, ValueError) as e:
        log.warning("Apify facebook failed: %s", type(e).__name__)
        items = []
    evidence, timestamps = [], []
    for p in items:
        url = str(p.get("url") or p.get("postUrl") or "")
        if not url.startswith("https://"):
            continue
        ts = str(p.get("time") or p.get("timestamp") or "")
        date = ts[:10]
        if ts:
            timestamps.append(ts)
        evidence.append(Evidence(source="facebook", title=f"פוסט בפייסבוק {date}", url=url,
                                 text=f"date: {date} | {str(p.get('text') or '')[:400]}", via=via,
                                 meta={"date": date, "timestamp": ts, "text": str(p.get("text") or "")[:400]}))
    return SourceResult(key="facebook", state="done", evidence=evidence, count=len(evidence),
                        note="" if evidence else NOT_PUBLIC, extra={"timestamps": timestamps})
