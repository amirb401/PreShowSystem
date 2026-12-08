"""Parsing and validation of what the user typed. All identifiers optional, at least one required."""
import re
from dataclasses import dataclass, field

from .phone import normalize_israeli_phone

MAX_USERNAMES = 3
_USERNAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,39}")  # no leading - or . (CLI options, paths)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass
class ScanInput:
    name: str = ""
    phone: str | None = None
    email: str | None = None
    usernames: list[str] = field(default_factory=list)
    name_en: str = ""
    instagram: str = ""  # exact handle; when set it is the only Instagram account scraped

    def names(self) -> list[str]:
        """Every name version the user gave (Hebrew and/or English), without duplicates."""
        out = []
        for n in (self.name, self.name_en):
            if n and n.lower() not in {o.lower() for o in out}:
                out.append(n)
        return out


def normalize_handle(raw) -> str:
    """One Instagram handle from a handle, @handle or profile URL. "" when invalid."""
    found = normalize_usernames([raw]) if raw else []
    return found[0] if found else ""


def normalize_usernames(raw) -> list[str]:
    parts = raw if isinstance(raw, list) else str(raw or "").split(",")
    out: list[str] = []
    for p in parts:
        p = str(p).strip()
        if "/" in p:  # a profile URL: take the last path segment
            p = [seg for seg in p.split("?")[0].split("/") if seg][-1] if p.strip("/") else ""
        p = p.lstrip("@")
        if _USERNAME_RE.fullmatch(p) and p.lower() not in {o.lower() for o in out}:
            out.append(p)
    return out[:MAX_USERNAMES]


def parse_scan_input(body: dict) -> ScanInput:
    if body.get("consent") is not True:
        raise ValueError("יש לסמן את תיבת האישור")
    name = str(body.get("name") or "").strip()[:80]
    name_en = str(body.get("name_en") or "").strip()[:80]
    name_en = name_en if len(name_en) >= 2 else ""
    phone = None
    if str(body.get("phone") or "").strip():
        phone = normalize_israeli_phone(body["phone"])
        if not phone:
            raise ValueError("מספר נייד לא תקין (למשל 050-1234567)")
    email = None
    if str(body.get("email") or "").strip():
        email = str(body["email"]).strip().lower()
        if not _EMAIL_RE.match(email) or len(email) > 254:
            raise ValueError("כתובת מייל לא תקינה")
    usernames = normalize_usernames(body.get("usernames") or "")
    instagram = normalize_handle(body.get("instagram"))
    if len(name) < 2 and not name_en and not phone and not email and not usernames and not instagram:
        raise ValueError("יש למלא לפחות פרט אחד: שם, טלפון, מייל או שם משתמש")
    return ScanInput(name=name if len(name) >= 2 else "", phone=phone, email=email, usernames=usernames, name_en=name_en,
                     instagram=instagram)
