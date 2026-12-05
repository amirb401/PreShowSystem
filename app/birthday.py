"""Infer the user's birthday from their OWN posts about their own birthday (not greetings to others).

Accuracy rules:
- Only posts from accounts the user said are theirs (via == "provided").
- Greetings to other people ("happy birthday to my mom", "יום הולדת שמח לאחותי", "my dad's 60th") are ignored.
- The same day (±2) recurring in different years -> high confidence; one post saying "today" -> medium; else low.
- Birth year only from an explicit age ("turned 30", "בת 30") on a dated post.
"""
import re
from datetime import date, timedelta

_BDAY = re.compile(r"birthday|b-?day|יום[\s-]הולדת|יומולדת|🎂", re.I)
_REJECT = [
    re.compile(r"happy\s+(?:birthday|b-?day)[\s,!]+(?!to\s+me\b)[^\s!🎂🎉]", re.I),      # "happy birthday mom/bro/@x"
    re.compile(r"\b(?:my|our|his|her)\s+\w+'s\b[^.!?]*\b(?:birthday|b-?day)", re.I),     # "my dad's 60th birthday"
    re.compile(r"\b(?:birthday|b-?day)\s+(?:to|of|for)\s+(?!me\b)\w", re.I),             # "birthday to my ..."
    re.compile(r"יום[\s-]הולדת\s+שמח\s+ל(?!י\b)"),
    re.compile(r"(?:יום[\s-]הולדת|יומולדת)\s+ל(?!י\b)\S"),
    re.compile(r"מזל\s+טוב\s+ל"),
]
_AGE = [
    re.compile(r"turned\s+(\d{1,2})\b", re.I),
    re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)\s+(?:birthday|b-?day)", re.I),
    re.compile(r"(?:^|\s)(?:בן|בת)\s+(\d{1,2})\b"),
    re.compile(r"(?:יום[\s-]הולדת|יומולדת)\s+(\d{1,2})\b"),
]
_TODAY = re.compile(r"\btoday\b|היום", re.I)
_YESTERDAY = re.compile(r"\byesterday\b|אתמול", re.I)
_AGE_HE_NEEDS_TODAY = re.compile(r"(?:^|\s)(?:בן|בת)\s+\d{1,2}\b")


def is_own_birthday_post(caption: str) -> bool:
    c = caption or ""
    if any(r.search(c) for r in _REJECT):
        return False
    if _BDAY.search(c) or re.search(r"turned\s+\d{1,2}\b", c, re.I):
        return True
    return bool(_AGE_HE_NEEDS_TODAY.search(c) and _TODAY.search(c))  # "היום אני בת 30"


def age_in(caption: str) -> int | None:
    for r in _AGE:
        m = r.search(caption or "")
        if m and 1 <= int(m.group(1)) <= 99:
            return int(m.group(1))
    return None


def _doy(d: date) -> int:
    return date(2001, d.month, d.day).timetuple().tm_yday if not (d.month == 2 and d.day == 29) else 59


def detect_birthday(store) -> dict | None:
    hits = []
    for e in store.all():
        if e.source not in ("instagram", "facebook") or e.via != "provided":
            continue
        caption = e.meta.get("caption") or e.meta.get("text") or ""
        try:
            d = date.fromisoformat(str(e.meta.get("date") or "")[:10])
        except ValueError:
            continue
        if not is_own_birthday_post(caption):
            continue
        if _YESTERDAY.search(caption):
            d -= timedelta(days=1)
        hits.append({"date": d, "url": e.url, "age": age_in(caption), "today": bool(_TODAY.search(caption) or _YESTERDAY.search(caption))})
    if not hits:
        return None

    # Cluster by day of year (±2 days, wrapping around New Year); prefer clusters seen in more years.
    def near(a, b):
        diff = abs(_doy(a) - _doy(b))
        return min(diff, 365 - diff) <= 2
    best = max((([h2 for h2 in hits if near(h["date"], h2["date"])]) for h in hits),
               key=lambda cl: (len({x["date"].year for x in cl}), len(cl)))
    best.sort(key=lambda x: x["date"])
    exact = [x for x in best if x["today"]] or best
    bday = min(exact, key=lambda x: _doy(x["date"]))["date"]
    years = sorted({x["date"].year for x in best})
    if len(years) >= 2:
        confidence = "high"
    elif any(x["today"] for x in best):
        confidence = "medium"
    else:
        confidence = "low"
    year = next((x["date"].year - x["age"] for x in best if x["age"]), None)
    return {"day": bday.day, "month": bday.month, "year": year, "confidence": confidence,
            "years_seen": years, "urls": [x["url"] for x in best]}
