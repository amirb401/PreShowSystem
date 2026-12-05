"""Instagram public profile + recent posts via Apify (places, captions, tagged users)."""
import asyncio
import logging

import httpx

from ..config import Settings
from ..evidence import Evidence
from .apify import run_actor
from .base import SkipSource, SourceResult

log = logging.getLogger(__name__)
ACTOR = "apify~instagram-scraper"
POSTS_PER_ACCOUNT = 30


async def _safe(coro) -> list[dict]:
    try:
        return await coro
    except (httpx.HTTPError, ValueError) as e:
        log.warning("Apify instagram call failed: %s", type(e).__name__)
        return []


async def run(urls: list[str], settings: Settings, client: httpx.AsyncClient, via: dict[str, str] | None = None) -> SourceResult:
    if not settings.apify_token:
        raise SkipSource("לא הוגדר מפתח Apify")
    if not urls:
        raise SkipSource("לא נמצא חשבון אינסטגרם")
    via = via or {}
    base = {"directUrls": urls, "addParentData": False}
    details, posts = await asyncio.gather(
        _safe(run_actor(ACTOR, {**base, "resultsType": "details", "resultsLimit": 1}, settings.apify_token, client)),
        _safe(run_actor(ACTOR, {**base, "resultsType": "posts", "resultsLimit": POSTS_PER_ACCOUNT}, settings.apify_token, client)),
    )

    def via_for(username: str) -> str:
        for u, v in via.items():
            if username and username.lower() in u.lower():
                return v
        return "provided"

    evidence, private, places = [], [], []
    for d in details:
        u = str(d.get("username") or "")
        if d.get("private"):
            private.append(u)
        text = (f"@{u} ({d.get('fullName') or ''}) bio: {d.get('biography') or ''} | followers: {d.get('followersCount')}"
                f" | following: {d.get('followsCount')} | private: {bool(d.get('private'))} | link: {d.get('externalUrl') or ''}")
        evidence.append(Evidence(source="instagram", title=f"פרופיל אינסטגרם @{u}",
                                 url=str(d.get("url") or f"https://www.instagram.com/{u}/"), text=text[:600],
                                 via=via_for(u), meta={"kind": "profile", "private": bool(d.get("private"))}))
    for p in posts:
        url = str(p.get("url") or "")
        if not url.startswith("https://"):
            continue
        date = str(p.get("timestamp") or "")[:10]
        loc = str(p.get("locationName") or "")
        tagged = ", ".join(t.get("username", "") for t in (p.get("taggedUsers") or []) if isinstance(t, dict))
        text = f"date: {date} | place: {loc} | tagged: {tagged} | caption: {str(p.get('caption') or '')[:300]}"
        evidence.append(Evidence(source="instagram", title=f"פוסט באינסטגרם {date}", url=url, text=text,
                                 via=via_for(str(p.get("ownerUsername") or "")), meta={"kind": "post", "date": date, "place": loc}))
        if loc:
            places.append({"place": loc, "date": date, "url": url})
    return SourceResult(key="instagram", state="done", evidence=evidence, count=len(evidence),
                        extra={"places": places, "private": private})
