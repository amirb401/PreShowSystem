"""holehe: which sites the email is registered on. Uses holehe's module API directly
(each module is `async def module(email, client, out)`), verified to work under asyncio."""
import asyncio
import logging

import httpx

from ..config import Settings
from ..evidence import Evidence
from ..inputs import ScanInput
from ..sensitive import is_sensitive
from .base import SkipSource, SourceResult

log = logging.getLogger(__name__)

CONCURRENCY = 20
TOTAL_TIMEOUT_S = 50
TIMEOUT_NOTE = "בדיקת המייל הופסקה מפאת זמן; מוצגות תוצאות חלקיות"
# Holehe results carry no tags; the module's category subpackage (holehe.modules.<cat>.<site>) gives one.
_CATEGORY_TAGS = {"porn": "adult", "medical": "medical"}


def _modules():
    from holehe.core import get_functions, import_submodules
    return get_functions(import_submodules("holehe.modules"))


def _tag_for(fn) -> str:
    parts = str(getattr(fn, "__module__", "")).split(".")
    return _CATEGORY_TAGS.get(parts[2], "") if len(parts) > 3 and parts[:2] == ["holehe", "modules"] else ""


def _sensitive(o: dict, tags: dict[str, str]) -> bool:
    tag = tags.get(str(o.get("name") or ""), "")
    return is_sensitive(str(o.get("name") or ""), tag) or is_sensitive(str(o.get("domain") or ""), tag)


def parse_phone_leaks(out: list[dict], tags: dict[str, str] | None = None) -> list[dict]:
    """Sites whose password-reset flow reveals part of the phone number linked to the email."""
    res, seen = [], set()
    for o in out:
        masked = o.get("phoneNumber")
        if o.get("exists") is True and masked and o.get("domain") and o["domain"] not in seen \
                and not _sensitive(o, tags or {}):
            seen.add(o["domain"])
            res.append({"site": str(o.get("name") or o["domain"]), "domain": str(o["domain"]), "masked": str(masked)[:40]})
    return res


def parse_results(out: list[dict]) -> list[dict]:
    seen, res = set(), []
    for o in out:
        if o.get("exists") is True and o.get("domain") and o["domain"] not in seen:
            seen.add(o["domain"])
            res.append({"site": str(o.get("name") or o["domain"]), "domain": str(o["domain"])})
    return res


async def run(inp: ScanInput, settings: Settings, client: httpx.AsyncClient | None = None) -> SourceResult:
    if not inp.email:
        raise SkipSource("לא הוזן מייל")
    out: list[dict] = []
    fns = _modules()
    # A module's result "name" equals its module file name, which is also the function's __name__.
    tags = {getattr(fn, "__name__", ""): _tag_for(fn) for fn in fns}
    sem = asyncio.Semaphore(CONCURRENCY)
    note = ""
    async with httpx.AsyncClient(timeout=10) as hc:  # own client: holehe modules set their own headers/cookies
        async def one(fn):
            async with sem:
                try:
                    await fn(inp.email, hc, out)
                except Exception as e:  # one broken module must not break the source
                    log.debug("holehe module %s failed: %s", getattr(fn, "__name__", "?"), type(e).__name__)
        tasks = [asyncio.ensure_future(one(f)) for f in fns]
        try:
            await asyncio.wait_for(asyncio.gather(*tasks), TOTAL_TIMEOUT_S)
        except asyncio.TimeoutError:
            note = TIMEOUT_NOTE
            log.info("holehe stopped at the time cap; %d results so far", len(out))
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    results = list(out)  # snapshot: cancelled modules can no longer append
    safe, sensitive_items = [], []
    for s in parse_results(results):
        if _sensitive({"name": s["site"], "domain": s["domain"]}, tags):
            if not any(i["site"] == s["site"] for i in sensitive_items):
                sensitive_items.append({"site": s["site"], "source": "email"})
        else:
            safe.append(s)
    evidence = [Evidence(source="email", title=f"המייל רשום ב-{s['domain']}", url=f"https://{s['domain']}",
                         text=f"Email registered on {s['domain']}", via="email", meta={"site": s["site"]})
                for s in safe]
    leaks = parse_phone_leaks(results, tags)
    evidence += [Evidence(source="email", title=f"{p['domain']} חושף חלק ממספר הטלפון", url=f"https://{p['domain']}/#phone",
                          text=f"Password reset on {p['domain']} shows phone {p['masked']}", via="email", meta={"phone": True})
                 for p in leaks]
    return SourceResult(key="email", state="done", evidence=evidence, count=len(safe), note=note,
                        extra={"phone_partial": leaks, "accounts": [{"site": s["site"], "url": f"https://{s['domain']}", "certain": True} for s in safe],
                               "sensitive_count": len(sensitive_items), "sensitive_items": sensitive_items})
