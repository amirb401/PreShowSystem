"""'Which of these is you?' — find Instagram/Facebook profiles that may belong to the user, enrich them,
and score them. Nothing here is scraped beyond the public profile header; posts are only scraped
later for profiles the user confirms."""
import asyncio
import base64
import logging
import re
from urllib.parse import urlsplit

import httpx

from .config import Settings
from .evidence import profile_handle
from .inputs import ScanInput
from .matching import match
from .phone import local_formats
from .sources import google
from .sources.apify import run_actor
from .sources.linkedin import split_title

log = logging.getLogger(__name__)

MAX_CANDIDATES = 6
MAX_IMAGE_BYTES = 300_000
# Instagram/Facebook CDNs, plus where SerpAPI/Google serve result thumbnails.
IMAGE_DOMAINS = ("cdninstagram.com", "fbcdn.net", "gstatic.com", "serpapi.com")
IG_ACTOR = "apify~instagram-scraper"


def _host_ok(host: str) -> bool:
    host = host.lower()
    return any(host == d or host.endswith("." + d) for d in IMAGE_DOMAINS)


async def fetch_image(url: str, client: httpx.AsyncClient, max_bytes: int = MAX_IMAGE_BYTES) -> str:
    """Return the image as a data: URL, or "" if the host isn't allowed, it's too big, or not an image."""
    if url.startswith("data:image/") and len(url) < max_bytes:
        return url
    try:
        p = urlsplit(url)
        if p.scheme != "https" or not _host_ok(p.hostname or ""):
            return ""
        r = await client.get(url, timeout=8, follow_redirects=False)
        ctype = r.headers.get("content-type", "").split(";")[0].strip()
        if r.status_code != 200 or not ctype.startswith("image/") or len(r.content) > max_bytes:
            return ""
        return f"data:{ctype};base64,{base64.b64encode(r.content).decode()}"
    except (httpx.HTTPError, ValueError):
        return ""


def _name_from_title(title: str) -> str:
    t = re.split(r"\s+\(@|\s+[|•·–-]\s+", title or "", maxsplit=1)[0]
    return t.strip()[:80]


def _queries(inp: ScanInput) -> list[tuple[str, bool]]:
    """(query, strong) pairs. Strong = found through the phone or email."""
    q = []
    for n in inp.names():
        q += [(f'site:instagram.com "{n}"', False), (f'site:facebook.com "{n}"', False), (f'site:linkedin.com/in "{n}"', False)]
    if inp.email:
        local = inp.email.split("@")[0]
        if len(local) >= 3:
            q += [(f'site:instagram.com "{local}"', False), (f'site:facebook.com "{local}"', False)]
        q.append((f'"{inp.email}"', True))
    if inp.phone:
        a, b = local_formats(inp.phone)
        q.append((f'"{a}" OR "{b}"', True))
    return q


def _card(platform: str, url: str, handle: str, name: str = "", pic: str = "", strong: bool = False, entered: bool = False) -> dict:
    return {"platform": platform, "url": url, "handle": handle, "name": name, "bio": "", "followers": None,
            "private": None, "image": "", "entered": entered, "missing": False, "_pic": pic, "_strong": strong}


async def discover(inp: ScanInput, settings: Settings, client: httpx.AsyncClient) -> list[dict]:
    # Usernames the user typed are shown first (they are always scanned), marked "entered".
    # An exact Instagram handle overrides typed usernames and look-alikes: it is the only IG account scanned.
    entered = [] if inp.instagram else [_card("instagram", f"https://www.instagram.com/{u}/", u.lower(), entered=True) for u in inp.usernames]
    provided = {c["handle"] for c in entered}

    found: dict[tuple[str, str], dict] = {}
    queries = _queries(inp)
    if settings.serpapi_api_key and queries:
        results = await asyncio.gather(*(google._search(q, settings.serpapi_api_key, client) for q, _ in queries))
        for (_, strong), rows in zip(queries, results):
            for r in rows:
                url = str(r.get("link") or "")
                for platform in ("instagram", "facebook", "linkedin"):
                    handle = profile_handle(url, platform)
                    if not handle or (platform == "instagram" and handle in provided):
                        continue
                    title = str(r.get("title") or "")
                    if platform == "linkedin":
                        li_name, li_headline = split_title(title)
                        c = found.setdefault((platform, handle), _card(platform, url, handle, li_name, str(r.get("thumbnail") or "")))
                        c["headline"] = c.get("headline") or li_headline
                        c["bio"] = c["bio"] or str(r.get("snippet") or "")[:200]
                    else:
                        c = found.setdefault((platform, handle), _card(platform, url, handle, _name_from_title(title),
                                                                       str(r.get("thumbnail") or "")))
                    c["_strong"] = c["_strong"] or strong

    others = [c for c in found.values() if not (inp.instagram and c["platform"] == "instagram")]
    ig = entered + [c for c in others if c["platform"] == "instagram"][:MAX_CANDIDATES]
    if ig and settings.apify_token:
        try:
            details = await run_actor(IG_ACTOR, {"directUrls": [c["url"] for c in ig], "resultsType": "details",
                                                 "resultsLimit": 1}, settings.apify_token, client, timeout_s=60)
            by_handle = {str(d.get("username") or "").lower(): d for d in details}
            for c in ig:
                d = by_handle.get(c["handle"])
                if d:
                    c.update(name=str(d.get("fullName") or c["name"])[:80], bio=str(d.get("biography") or "")[:200],
                             followers=d.get("followersCount"), private=bool(d.get("private")),
                             _pic=str(d.get("profilePicUrl") or c["_pic"]))
                elif c["entered"]:
                    c["missing"] = True  # Apify answered, but no Instagram account has this name
        except (httpx.HTTPError, ValueError) as e:
            log.warning("candidate enrichment failed: %s", type(e).__name__)

    hints = list(inp.usernames) + ([inp.email.split("@")[0]] if inp.email else []) + inp.names()
    for c in others:  # score against each name version (Hebrew / English) and keep the best
        c["score"], c["reasons"] = max((match(n, hints, c["handle"], c["name"], c["bio"], c["_strong"]) for n in (inp.names() or [""])),
                                       key=lambda sr: sr[0])
    for c in entered:
        c["score"], c["reasons"] = 100, ["הזנת את שם המשתמש הזה, אז הוא ייסרק בכל מקרה"]
    others.sort(key=lambda c: -c["score"])
    cands = entered + others[:MAX_CANDIDATES]
    images = await asyncio.gather(*(fetch_image(c["_pic"], client) if c["_pic"] else asyncio.sleep(0, "") for c in cands))
    for c, img in zip(cands, images):
        c["image"] = img
        del c["_pic"], c["_strong"]
    return cands
