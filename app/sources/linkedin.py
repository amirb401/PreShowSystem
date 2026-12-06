"""LinkedIn, without touching linkedin.com: what Google has publicly indexed about a profile the user
confirmed as theirs (headline, role, past jobs, education in the snippet) and pages that mention it."""
import asyncio
import re

import httpx

from ..config import Settings
from ..evidence import Evidence, profile_handle
from ..inputs import ScanInput
from .base import SkipSource, SourceResult
from .google import _search


def split_title(title: str) -> tuple[str, str]:
    """'Dana Levi - Product Manager - Wix | LinkedIn' -> ('Dana Levi', 'Product Manager - Wix')."""
    t = re.sub(r"\s*\|\s*LinkedIn.*$", "", title or "", flags=re.I).strip()
    name, _, headline = t.partition(" - ")
    return name.strip()[:80], headline.strip()[:160]


async def run(urls: list[str], inp: ScanInput, settings: Settings, client: httpx.AsyncClient) -> SourceResult:
    if not settings.serpapi_api_key:
        raise SkipSource("לא הוגדר מפתח SerpAPI")
    url = urls[0] if urls else ""
    handle = profile_handle(url, "linkedin")
    if not handle:
        raise SkipSource("לא נבחר פרופיל לינקדאין")
    queries = [f"site:linkedin.com/in/{handle}", f'"{handle}"']
    if inp.names():
        queries.append(f'site:linkedin.com "{inp.names()[-1]}"')  # posts/activity under the (English, if given) name
    results = await asyncio.gather(*(_search(q, settings.serpapi_api_key, client) for q in queries))

    profile, mentions, seen = None, [], set()
    for rows in results:
        for r in rows:
            link, title, snippet = str(r.get("link") or ""), str(r.get("title") or ""), str(r.get("snippet") or "")[:400]
            if not link.startswith("https://") or link in seen:
                continue
            seen.add(link)
            if profile is None and profile_handle(link, "linkedin") == handle:
                name, headline = split_title(title)
                profile = {"url": link, "name": name, "headline": headline, "snippet": snippet}
            elif profile_handle(link, "linkedin") is None:  # skip other people's profiles
                mentions.append({"title": title[:200], "url": link, "snippet": snippet})
    mentions = mentions[:10]
    evidence = []
    if profile:
        evidence.append(Evidence(source="linkedin", title=f"LinkedIn: {profile['name']}", url=profile["url"], via="provided",
                                 text=f"headline: {profile['headline']} | {profile['snippet']}"))
    evidence += [Evidence(source="linkedin", title=m["title"], url=m["url"], via="provided", text=m["snippet"]) for m in mentions]
    return SourceResult(key="linkedin", state="done", evidence=evidence, count=len(evidence),
                        extra={"profile": profile, "mentions": mentions})
