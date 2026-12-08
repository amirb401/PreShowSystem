"""Reverse image search (Google Lens via SerpAPI) on the user's OWN confirmed profile pictures:
where else does that exact photo appear online? Image matching only, no face recognition."""
import asyncio
import logging
from urllib.parse import urlsplit

import httpx

from ..config import Settings
from ..evidence import Evidence
from ..sensitive import is_sensitive
from .base import SkipSource, SourceResult

log = logging.getLogger(__name__)
MAX_PHOTOS = 2
MAX_MATCHES = 30
_SELF_HOSTS = ("instagram.com", "cdninstagram.com", "fbcdn.net")  # the account itself / its CDN: not news


async def _lens(url: str, key: str, client: httpx.AsyncClient) -> list[dict]:
    try:
        r = await client.get("https://serpapi.com/search.json", timeout=45,
                             params={"engine": "google_lens", "url": url, "type": "exact_matches", "api_key": key})
        if r.status_code != 200:
            log.warning("google lens status %s", r.status_code)
            return []
        return r.json().get("exact_matches") or []
    except (httpx.HTTPError, ValueError) as e:
        log.warning("google lens failed: %s", type(e).__name__)
        return []


async def run(photos: list[str], settings: Settings, client: httpx.AsyncClient) -> SourceResult:
    if not settings.serpapi_api_key:
        raise SkipSource("לא הוגדר מפתח SerpAPI")
    if not photos:
        raise SkipSource("אין תמונת פרופיל של חשבון שאישרת")
    results = await asyncio.gather(*(_lens(u, settings.serpapi_api_key, client) for u in photos[:MAX_PHOTOS]))
    seen, found = set(), []
    for rows in results:
        for m in rows:
            link = str(m.get("link") or "")
            host = (urlsplit(link).hostname or "").lower().removeprefix("www.")
            if not link.startswith("https://") or link in seen:
                continue
            if any(host == h or host.endswith("." + h) for h in _SELF_HOSTS) or is_sensitive(host):
                continue
            seen.add(link)
            found.append({"title": str(m.get("title") or "")[:200], "url": link, "source": str(m.get("source") or host)[:80],
                          "thumbnail": str(m.get("thumbnail") or "")})
    found = found[:MAX_MATCHES]
    evidence = [Evidence(source="photos", title=f["title"], url=f["url"], via="photo_match",
                         text=f"The user's profile photo appears on {f['source']}: {f['title']}") for f in found]
    return SourceResult(key="photos", state="done", evidence=evidence, count=len(found), extra={"matches": found})
