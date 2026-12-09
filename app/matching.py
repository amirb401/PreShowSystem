"""Explainable 'is this profile you?' scoring. Handles Hebrew names vs. English profile names by
comparing consonant skeletons (Hebrew is written mostly without vowels)."""
import itertools
import re
from difflib import SequenceMatcher

_READABLE = {"א": "a", "ב": "v", "ג": "g", "ד": "d", "ה": "h", "ו": "o", "ז": "z", "ח": "ch", "ט": "t", "י": "i",
             "כ": "k", "ך": "k", "ל": "l", "מ": "m", "ם": "m", "נ": "n", "ן": "n", "ס": "s", "ע": "a", "פ": "p",
             "ף": "f", "צ": "tz", "ץ": "tz", "ק": "k", "ר": "r", "ש": "sh", "ת": "t"}
# Consonant skeleton per Hebrew letter. ו can be a vowel (o/u) or 'v', so it has two options.
_SKEL_HE = {"א": [""], "ב": ["b"], "ג": ["g"], "ד": ["d"], "ה": [""], "ו": ["", "b"], "ז": ["z"], "ח": [""],
            "ט": ["t"], "י": [""], "כ": ["k"], "ך": ["k"], "ל": ["l"], "מ": ["m"], "ם": ["m"], "נ": ["n"], "ן": ["n"],
            "ס": ["s"], "ע": [""], "פ": ["p"], "ף": ["p"], "צ": ["s"], "ץ": ["s"], "ק": ["k"], "ר": ["r"], "ש": ["s"],
            "ת": ["t"]}
_HEB = re.compile(r"[֐-׿]")
_ISRAEL = ("israel", "ישראל", "🇮🇱", "tel aviv", "תל אביב", "jerusalem", "ירושלים", "haifa", "חיפה", "idf", "צה\"ל")


def translit(s: str) -> str:
    """Readable Latin approximation of Hebrew text (for display/debugging)."""
    out = []
    for i, ch in enumerate(s):
        if ch == "ה" and (i + 1 == len(s) or not _HEB.match(s[i + 1])):
            out.append("a")  # final ה is usually a vowel
        else:
            out.append(_READABLE.get(ch, ch))
    return "".join(out).lower()


def _collapse(s: str) -> str:
    return re.sub(r"(.)\1+", r"\1", s)


def _latin_skeleton(tok: str) -> str:
    t = tok.lower()
    for a, b in (("ph", "p"), ("ck", "k"), ("tz", "s"), ("ts", "s"), ("x", "ks")):
        t = t.replace(a, b)
    t = t.translate(str.maketrans({"f": "p", "v": "b", "w": "b", "c": "k", "q": "k"}))
    t = re.sub(r"[^a-z]", "", t)
    t = re.sub(r"[aeiouyh]", "", t)
    return _collapse(t)


def _skeletons(tok: str) -> set[str]:
    if not _HEB.search(tok):
        return {_latin_skeleton(tok)}
    options = [_SKEL_HE.get(ch, [""]) for ch in tok if _HEB.match(ch)]
    return {_collapse("".join(p)) for p in itertools.islice(itertools.product(*options), 16)}


def _tokens(name: str) -> list[str]:
    return [t for t in re.split(r"[\s\-_.,|·]+", name or "") if t]


def _tok_sim(a: str, b: str) -> float:
    best = 0.0
    if not _HEB.search(a) and not _HEB.search(b):
        best = SequenceMatcher(None, a.lower(), b.lower()).ratio()
    for sa in _skeletons(a):
        for sb in _skeletons(b):
            if sa and sb:
                best = max(best, SequenceMatcher(None, sa, sb).ratio())
    return max(0.0, (best - 0.5) / 0.5)  # only close matches count


def name_score(entered: str, profile_name: str) -> float:
    ea, pb = _tokens(entered), _tokens(profile_name)
    if not ea or not pb:
        return 0.0
    recall = sum(max(_tok_sim(a, b) for b in pb) for a in ea) / len(ea)      # entered words found in the profile
    precision = sum(max(_tok_sim(b, a) for a in ea) for b in pb) / len(pb)   # profile words that are yours
    return 0.75 * recall + 0.25 * precision  # extra words ("... Africa") lower the score a little


def _norm_handle(s: str) -> str:
    return re.sub(r"[^a-z]", "", (s or "").lower())


def username_score(handle: str, hints: list[str]) -> float:
    h = _norm_handle(handle)
    best = 0.0
    for hint in hints:
        x = _norm_handle(hint)
        if not h or not x:
            continue
        r = SequenceMatcher(None, h, x).ratio()
        if len(x) >= 4 and len(h) >= 4 and (x in h or h in x):
            r = max(r, 0.85)
        best = max(best, r)
    return best


def match(entered_name: str, hints: list[str], handle: str, profile_name: str, bio: str,
          strong: bool) -> tuple[int, list[str]]:
    n = name_score(entered_name, profile_name)
    u = username_score(handle, hints)
    israel = any(k in (bio or "").lower() for k in _ISRAEL) or bool(_HEB.search(bio or ""))
    score = min(99, round(55 * n + 25 * u + (20 if strong else 0) + (5 if israel else 0)))
    reasons = []
    if n >= 0.6:
        reasons.append("השם בפרופיל דומה לשם שהזנת")
    if u >= 0.6:
        reasons.append("שם המשתמש דומה לשם המשתמש או למייל שהזנת")
    if strong:
        reasons.append("נמצא בחיפוש לפי הטלפון או המייל שלך")
    if israel:
        reasons.append("יש סימנים לישראל בביו")
    return score, reasons


def _word_tokens(s: str) -> set[str]:
    return {t for t in re.split(r"\W+", str(s or "").casefold()) if t}


def name_matches(fullname: str, names: list[str]) -> bool:
    """Strict match (D5): every word of one entered name (Hebrew or English) appears in the profile name.
    Used for anything that can trigger scraping or archiving; name_score is only for the badge."""
    full = _word_tokens(fullname)
    return any((t := _word_tokens(n)) and t <= full for n in names)
