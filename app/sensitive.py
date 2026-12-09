"""Sites in sensitive categories: never named to the AI, shown by name only in the closed
"מידע רגיש" section of the page (D6)."""
import re

SENSITIVE_TAGS = {"dating", "adult", "porn", "health", "medical", "religion", "politics", "lgbt", "xxx", "sex"}
SENSITIVE_NAMES = {
    "tinder", "okcupid", "badoo", "bumble", "hinge", "grindr", "match", "plentyoffish", "pof", "adultfriendfinder",
    "onlyfans", "pornhub", "xvideos", "xhamster", "fetlife", "ashleymadison", "chaturbate", "fansly", "zoosk",
    "eharmony", "hornet", "scruff", "jdate", "jswipe", "feeld", "her", "taimi", "romeo", "planetromeo", "manyvids",
    "parler", "babeshows",
}
_TLD = re.compile(r"\.(co\.il|com|net|org|io|co|il|app)$")


def _base(name: str) -> str:
    n = _TLD.sub("", str(name or "").strip().lower()).removeprefix("www.")
    return re.sub(r"[^a-z0-9]", "", n)


def is_sensitive(site_name: str, tags: list[str] | str | None = None) -> bool:
    if isinstance(tags, str):
        tags = [tags]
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
