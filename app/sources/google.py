"""Google search through SerpAPI (as in the prototype)."""
import asyncio
import logging
from urllib.parse import urlsplit

import httpx

from ..config import Settings
from ..evidence import Evidence
from ..inputs import ScanInput
from ..phone import local_formats
from ..sensitive import is_sensitive
from .base import SkipSource, SourceResult

log = logging.getLogger(__name__)


def build_queries(inp: ScanInput) -> list[tuple[str, str]]:
    q = []
    for n in inp.names():
        q.append((f'"{n}"', "name"))
    if inp.phone:
        a, b = local_formats(inp.phone)
        q.append((f'"{a}" OR "{b}"', "phone"))
    if inp.email:
        q.append((f'"{inp.email}"', "email"))
    for u in inp.usernames:
        q.append((f'"{u}"', "username"))
    return q


async def _search(query: str, key: str, client: httpx.AsyncClient) -> list[dict]:
    params = {"engine": "google", "q": query, "google_domain": "google.co.il", "gl": "il",
              "hl": "iw", "num": "10", "api_key": key}
    try:
        res = await client.get("https://serpapi.com/search.json", params=params, timeout=15)
        if res.status_code != 200:
            log.warning("SerpAPI status %s", res.status_code)
            return []
        return res.json().get("organic_results", [])[:10]
    except (httpx.HTTPError, ValueError) as e:
        log.warning("SerpAPI failed: %s", type(e).__name__)
        return []


async def run(inp: ScanInput, settings: Settings, client: httpx.AsyncClient) -> SourceResult:
    queries = build_queries(inp)
    if not settings.serpapi_api_key:
        raise SkipSource("לא הוגדר מפתח SerpAPI")
    if not queries:
        raise SkipSource("אין פרטים לחיפוש")
    results = await asyncio.gather(*(_search(q, settings.serpapi_api_key, client) for q, _ in queries))
    evidence = []
    for (_, via), rows in zip(queries, results):
        for r in rows:
            link = str(r.get("link") or "")
            if not link.startswith(("http://", "https://")):
                continue
            if is_sensitive(urlsplit(link).hostname or ""):  # never surface dating/adult/health sites
                continue
            evidence.append(Evidence(source="google", title=str(r.get("title") or "")[:200], url=link,
                                     text=str(r.get("snippet") or "")[:400], via=via))
    return SourceResult(key="google", state="done", evidence=evidence, count=len(evidence))
