"""Sites in sensitive categories are never named in the report (spec §4, §6)."""
SENSITIVE_TAGS = {"dating", "adult", "porn", "health", "medical", "religion", "politics", "lgbt", "xxx", "sex"}
SENSITIVE_NAMES = {
    "tinder", "okcupid", "badoo", "bumble", "hinge", "grindr", "match", "plentyoffish", "pof", "adultfriendfinder",
    "onlyfans", "pornhub", "xvideos", "xhamster", "fetlife", "ashleymadison", "chaturbate", "fansly", "zoosk",
    "eharmony", "hornet", "scruff", "jdate", "jswipe", "feeld", "her", "taimi", "romeo", "planetromeo", "manyvids",
}


def _base(name: str) -> str:
    n = str(name or "").strip().lower()
    for suffix in (".com", ".net", ".org", ".co.il", ".co", ".app"):
        n = n.removesuffix(suffix)
    return n.removeprefix("www.").replace(" ", "")


def is_sensitive(site_name: str, tags: list[str] | None = None) -> bool:
    if any(str(t).lower() in SENSITIVE_TAGS for t in (tags or [])):
        return True
    return _base(site_name) in SENSITIVE_NAMES


def split_sensitive(items: list[dict], name_key: str = "site", tags_key: str = "tags") -> tuple[list[dict], int]:
    safe, n = [], 0
    for it in items:
        if is_sensitive(it.get(name_key, ""), it.get(tags_key) or []):
            n += 1
        else:
            safe.append(it)
    return safe, n
