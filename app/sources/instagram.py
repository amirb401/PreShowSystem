"""Instagram public profile + recent posts via Apify (places, captions, tagged users)."""
import asyncio
import logging
from urllib.parse import urlsplit

import httpx

from ..config import Settings
from ..evidence import Evidence
from .apify import run_actor
from .base import SkipSource, SourceResult

log = logging.getLogger(__name__)
ACTOR = "apify~instagram-scraper"
POSTS_PER_ACCOUNT = 30


async def _safe(coro) -> list[dict] | Exception:
    try:
        return await coro
    except (httpx.HTTPError, ValueError) as e:
        log.warning("Apify instagram call failed: %s", type(e).__name__)
        return e


def _handle(url: str) -> str:
    segs = [s for s in urlsplit(url).path.split("/") if s]
    return segs[0].lower() if segs else ""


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
    if isinstance(details, Exception) and isinstance(posts, Exception):
        raise details  # both calls failed (bad token, out of credit, timeout): report the source as failed
    details = [] if isinstance(details, Exception) else details
    posts = [] if isinstance(posts, Exception) else posts
    via_by_handle = {_handle(u): v for u, v in via.items()}

    def via_for(username: str) -> str:
        return via_by_handle.get(username.lower(), "provided")

    evidence, private, places = [], [], []
    for d in details:
        u = str(d.get("username") or "")
        if d.get("private"):
            private.append(u)
        text = (f"@{u} ({d.get('fullName') or ''}) bio: {d.get('biography') or ''} | followers: {d.get('followersCount')}"
                f" | following: {d.get('followsCount')} | private: {bool(d.get('private'))} | link: {d.get('externalUrl') or ''}")
        evidence.append(Evidence(source="instagram", title=f"פרופיל אינסטגרם @{u}",
                                 url=str(d.get("url") or f"https://www.instagram.com/{u}/"), text=text[:600],
                                 via=via_for(u), meta={"kind": "profile", "private": bool(d.get("private")),
                                       "name": str(d.get("fullName") or "")[:80], "bio": str(d.get("biography") or "")[:300],
                                       "followers": d.get("followersCount"), "pic": str(d.get("profilePicUrl") or "")}))
    for p in posts:
        url = str(p.get("url") or "")
        if not url.startswith("https://"):
            continue
        date = str(p.get("timestamp") or "")[:10]
        loc_obj = p.get("location") if isinstance(p.get("location"), dict) else {}
        loc = str(p.get("locationName") or loc_obj.get("name") or "")
        # Apify returns tagged users with a username and/or a display name (full_name)
        tagged = ", ".join(str(t.get("username") or t.get("full_name") or "")
                           for t in (p.get("taggedUsers") or []) if isinstance(t, dict))
        mentions = ", ".join("@" + str(m) for m in (p.get("mentions") or []) if m)
        text = (f"date: {date} | place: {loc} | tagged: {tagged} | mentions: {mentions}"
                f" | caption: {str(p.get('caption') or '')[:300]}")
        evidence.append(Evidence(source="instagram", title=f"פוסט באינסטגרם {date}", url=url, text=text,
                                 via=via_for(str(p.get("ownerUsername") or "")), meta={"kind": "post", "date": date, "place": loc,
                                       "caption": str(p.get("caption") or "")[:300], "tagged": tagged,
                                       "image": str(p.get("displayUrl") or "")}))
        if loc:
            places.append({"place": loc, "date": date, "url": url})
    note = ("חשבון פרטי: " + ", ".join("@" + u for u in private)) if private else ""
    return SourceResult(key="instagram", state="done", evidence=evidence, count=len(evidence), note=note,
                        extra={"places": places, "private": private})
