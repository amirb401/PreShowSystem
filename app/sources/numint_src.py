# Active backend: numint (tools/numint). The ignorant fallback is not needed.
from .. import tools
from ..config import Settings
from ..evidence import Evidence
from ..inputs import ScanInput
from .base import SkipSource, SourceResult

SOURCE_TIMEOUT_S = 40  # the tool; the pipeline's source timeout (45 s) leaves room for parsing
SITE_URLS = {
    "instagram": "https://www.instagram.com/",
    "amazon": "https://www.amazon.com/",
    "snapchat": "https://www.snapchat.com/",
    "twitter/x": "https://x.com/",
    "microsoft": "https://account.microsoft.com/",
}
_STATES = {"yes", "no", "unknown", "rate_limited"}
BASICS_NOTE = "ספק מקורי לפי קידומת — ייתכן שהמספר הועבר"


def parse_numint(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("unexpected numint output")
    info = data.get("input") or {}
    sites = []
    for p in data.get("presence") or []:
        if not isinstance(p, dict) or not p.get("site"):
            continue
        reg = p.get("registered")
        hint = next((p[k] for k in ("masked_email", "masked_phone", "hint") if p.get(k)), None)
        sites.append({"site": str(p["site"]), "registered": reg if reg in _STATES else "unknown",
                      "hint": hint})
    return {
        "line_type": info.get("number_type"),
        "carrier": info.get("carrier"),
        "formats": [info.get("national"), info.get("international")],
        "sites": sites,
    }


async def run(inp: ScanInput, settings: Settings) -> SourceResult:
    if not inp.phone:
        raise SkipSource("לא הוזן מספר טלפון")
    cmd = tools.resolve_cmd(settings.numint_cmd, "numint")
    if cmd is None:
        raise SkipSource("numint לא מותקן")
    rc, out, _ = await tools.run_tool(
        [*cmd, "scan", inp.phone, "--offline", "--presence", "--yes-authorized", "--json"],
        SOURCE_TIMEOUT_S)
    if rc != 0:
        raise RuntimeError("numint exited with an error")
    phone = parse_numint(tools.extract_json(out))
    bits = [str(b) for b in (phone["carrier"], phone["line_type"]) if b]
    evidence = [Evidence(source="phone", title="פרטי המספר", url="",
                         text=" · ".join([*bits, BASICS_NOTE]), via="phone")]
    accounts = []
    for s in phone["sites"]:
        if s["registered"] != "yes":
            continue
        url = SITE_URLS.get(s["site"], "")
        text = f"נמצא חשבון הקשור למספר ב-{s['site']}"
        if s["hint"]:
            text += f" ({s['hint']})"
        evidence.append(Evidence(source="phone", title=s["site"], url=url, text=text, via="phone"))
        accounts.append({"site": s["site"], "url": url, "certain": True})
    return SourceResult(key="phone", state="done", evidence=evidence, count=len(accounts),
                        extra={"phone": phone, "accounts": accounts})
