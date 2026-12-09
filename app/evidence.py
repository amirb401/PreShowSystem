"""Evidence items collected by sources, with stable IDs the AI cites (G1, A1, ...)."""
from dataclasses import dataclass, field
from urllib.parse import urlsplit

PREFIX = {"google": "G", "accounts": "A", "email": "E", "breaches": "B",
          "instagram": "I", "facebook": "F", "screenshot": "S", "photos": "R", "linkedin": "L",
          "phone": "N", "gravatar": "V", "wayback": "W", "google_account": "H"}
STRONG_VIA = {"phone", "email", "username", "provided"}
# Weak vias: "derived" (Maigret recursive hit), "photo_match" (Lens match), "mention" (page mentioning the user).
# These are third-party pages: never strong, so never scrape or archive targets.
_VIA_RANK = {"name": 0, "screenshot": 0, "derived": 0, "photo_match": 0, "mention": 0,
             "username": 1, "email": 2, "phone": 2, "provided": 3}

_DOMAINS = {"instagram": ("instagram.com",), "facebook": ("facebook.com", "fb.com")}
_NON_PROFILE = {"instagram": {"p", "reel", "reels", "explore", "stories", "tv", "accounts", "about", "legal"},
                "facebook": {"groups", "events", "watch", "pages", "marketplace", "login", "photo", "photo.php",
                             "story.php", "permalink.php", "share", "sharer", "hashtag", "help", "policies"}}
_CAPS = {"instagram": 2, "facebook": 1}


@dataclass
class Evidence:
    source: str
    title: str
    url: str
    text: str
    via: str
    meta: dict = field(default_factory=dict)
    id: str = ""


def norm_url(url: str) -> str:
    if not url:
        return ""
    p = urlsplit(url.strip())
    host = p.netloc.lower().removeprefix("www.").removeprefix("m.")
    return host + p.path.rstrip("/").lower()


class EvidenceStore:
    def __init__(self):
        self._items: list[Evidence] = []
        self._by_url: dict[str, Evidence] = {}
        self._by_id: dict[str, Evidence] = {}
        self._counters: dict[str, int] = {}

    def add(self, items: list[Evidence]) -> list[Evidence]:
        added = []
        for e in items:
            key = norm_url(e.url)
            if key and key in self._by_url:
                old = self._by_url[key]
                if _VIA_RANK.get(e.via, 0) > _VIA_RANK.get(old.via, 0):
                    old.via = e.via
                if e.text and e.text not in old.text:  # keep richer content (e.g. Instagram bio after a Google hit)
                    old.text = f"{old.text} | {e.text}" if old.text else e.text
                likely = bool(old.meta.get("likely_you") or e.meta.get("likely_you"))
                old.meta = {**old.meta, **e.meta}
                if "likely_you" in old.meta:
                    old.meta["likely_you"] = likely
                if _VIA_RANK.get(old.via, 0) > _VIA_RANK["derived"]:  # now a strong item, not "via username X"
                    old.meta.pop("via_username", None)
                continue
            prefix = PREFIX[e.source]
            self._counters[prefix] = self._counters.get(prefix, 0) + 1
            e.id = f"{prefix}{self._counters[prefix]}"
            self._items.append(e)
            self._by_id[e.id] = e
            if key:
                self._by_url[key] = e
            added.append(e)
        return added

    def get(self, id: str) -> Evidence | None:
        return self._by_id.get(str(id or "").strip().upper())

    def all(self) -> list[Evidence]:
        return list(self._items)

    def has_strong_url(self, url: str) -> bool:
        item = self._by_url.get(norm_url(url)) if url else None
        return item is not None and item.via in STRONG_VIA


def profile_handle(url: str, platform: str) -> str | None:
    """Return the profile handle if url is a profile page on the platform, else None."""
    p = urlsplit(url)
    host = p.netloc.lower().removeprefix("www.").removeprefix("m.")
    if platform == "linkedin":  # public profiles live at (xx.)linkedin.com/in/<handle>
        segs = [s for s in p.path.split("/") if s]
        ok = host == "linkedin.com" or host.endswith(".linkedin.com")
        return segs[1].lower() if ok and len(segs) >= 2 and segs[0].lower() == "in" else None
    if host not in _DOMAINS[platform]:
        return None
    segs = [s for s in p.path.split("/") if s]
    if not segs or segs[0].lower() in _NON_PROFILE[platform]:
        return None
    if platform == "facebook" and segs[0] == "profile.php":
        return None  # numeric id profiles need the query; skip for simplicity
    return segs[0].lower()


def social_candidates(store: EvidenceStore, platform: str, provided: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    if platform == "instagram":
        for u in provided:
            if u.lower() not in seen:
                seen.add(u.lower())
                out.append(f"https://www.instagram.com/{u}/")
    for e in store.all():
        if e.via not in STRONG_VIA or not e.url:
            continue
        handle = profile_handle(e.url, platform)
        if handle and handle not in seen:
            seen.add(handle)
            out.append(e.url)
    return out[:_CAPS[platform]]


ARCHIVE_CAP = 5


def _is_ig(url: str) -> bool:
    return norm_url(url).startswith("instagram.com")


def archive_candidates(store: EvidenceStore, inp, confirmed: list[str]) -> list[str]:
    """The user's own pages to look up in the Internet Archive. Never third-party pages
    (Lens matches, LinkedIn mentions, Maigret recursive hits, name-only results), and a Maigret
    hit only with a strict name match (likely_you)."""
    own = [u for u in confirmed if any(profile_handle(u, p) for p in ("instagram", "facebook", "linkedin"))]
    typed = [f"https://www.instagram.com/{u}/" for u in inp.usernames]
    items = [e for e in store.all() if e.url and e.via in STRONG_VIA and e.via != "derived"]
    urls = own + typed
    urls += [e.url for e in items if e.source == "accounts" and e.meta.get("likely_you")]
    urls += [e.url for e in items if e.source == "gravatar"]
    # A Maigret hit without likely_you may be a namesake's page: never archived on username alone (D5).
    if inp.instagram:  # D1: the exact handle is the only Instagram page
        urls = [f"https://www.instagram.com/{inp.instagram}/"] + [u for u in urls if not _is_ig(u)]
    out, seen = [], set()
    for u in urls:
        k = norm_url(u)
        if k and k not in seen:
            seen.add(k)
            out.append(u)
    return out[:ARCHIVE_CAP]
