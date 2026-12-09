"""Where is the user's phone number exposed? Built only from data the scan already collected."""
import re

from .evidence import EvidenceStore
from .sources.numint_src import SITE_URLS

_SEP = r"[\s\-.]?"
# Any Israeli mobile number: 05X-XXXXXXX in its common written forms.
ANY_IL_MOBILE = re.compile(r"(?<!\d)(?:\+?972" + _SEP + r"|0)5\d(?:" + _SEP + r"\d){7}(?!\d)")
_TEXT_SOURCES = {"google", "instagram", "facebook"}


def phone_regex(e164: str) -> re.Pattern:
    """Matches this exact number written as 050-1234567, 0501234567, +972 50 123 4567, 972501234567, ..."""
    digits = e164[4:]  # 501234567
    body = _SEP.join(digits)
    return re.compile(r"(?<!\d)(?:\+?972" + _SEP + r"|0)" + body + r"(?!\d)")


def _mask(number: str) -> str:
    d = re.sub(r"\D", "", number)
    return "•" * max(0, len(d) - 3) + d[-3:]


def text_exposure(store: EvidenceStore, phone: str | None) -> list[dict]:
    exact = phone_regex(phone) if phone else None
    items = []
    for e in store.all():
        if e.source not in _TEXT_SOURCES:
            continue
        text = f"{e.title} {e.text}"
        if exact and exact.search(text):
            items.append({"kind": "exact", "where": e.title, "url": e.url,
                          "detail": "מספר הטלפון שלך מופיע כאן בגלוי"})
        elif e.via == "provided" and (m := ANY_IL_MOBILE.search(text)):
            items.append({"kind": "own_profile", "where": e.title, "url": e.url,
                          "detail": f"מופיע מספר טלפון בחשבון שלך ({_mask(m.group())})"})
    return items


def partial_items(phone_partial: list[dict]) -> list[dict]:
    return [{"kind": "partial", "where": p["domain"], "url": f"https://{p['domain']}",
             "detail": f"דף שחזור הסיסמה של {p['domain']} חושף חלק מהמספר שלך: {p['masked']}"} for p in phone_partial]


def breach_items(phone_breaches: list[dict]) -> list[dict]:
    return [{"kind": "breach", "where": b["name"], "url": "",
             "detail": f"מספר הטלפון שלך דלף בפריצה ל-{b['name']} ({b['date'][:4]})"} for b in phone_breaches]


def numint_items(numint: dict | None) -> list[dict]:
    """Sites where numint found the number registered ("yes") and sites it could not check."""
    items = []
    for s in (numint or {}).get("sites", []):
        site, state = s["site"], s["registered"]
        if state == "yes":
            items.append({"kind": "registered", "where": site, "url": SITE_URLS.get(site, ""),
                          "detail": f"המספר שלך מקושר לחשבון ב-{site}"})
        elif state in ("unknown", "rate_limited"):
            items.append({"kind": "unchecked", "where": site, "url": "",
                          "detail": f"לא הצלחנו לבדוק את {site}"})
    return items
