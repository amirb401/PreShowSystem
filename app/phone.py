"""Israeli mobile phone helpers (port of the prototype's lib.js)."""
import re


def normalize_israeli_phone(raw: str) -> str | None:
    """Accepts 05X-XXXXXXX, 5XXXXXXXX, +9725XXXXXXXX, 9725XXXXXXXX. Returns +9725XXXXXXXX or None."""
    d = re.sub(r"[^\d+]", "", str(raw or ""))
    if d.startswith("+972"):
        d = d[4:]
    elif d.startswith("972"):
        d = d[3:]
    if d.startswith("0"):
        d = d[1:]
    if not re.fullmatch(r"5\d{8}", d):
        return None
    return "+972" + d


def mask_phone(e164: str | None) -> str:
    return e164[:6] + "****" + e164[-3:] if e164 else ""


def local_formats(e164: str) -> list[str]:
    local = "0" + e164[4:]
    return [local, local[:3] + "-" + local[3:]]
