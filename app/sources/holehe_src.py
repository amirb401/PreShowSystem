"""holehe: which sites the email is registered on. Uses holehe's module API directly
(each module is `async def module(email, client, out)`), verified to work under asyncio."""
import asyncio
import logging

import httpx

from ..config import Settings
from ..evidence import Evidence
from ..inputs import ScanInput
from ..sensitive import is_sensitive, split_sensitive
from .base import SkipSource, SourceResult

log = logging.getLogger(__name__)


def _modules():
    from holehe.core import get_functions, import_submodules
    return get_functions(import_submodules("holehe.modules"))


def parse_phone_leaks(out: list[dict]) -> list[dict]:
    """Sites whose password-reset flow reveals part of the phone number linked to the email."""
    res, seen = [], set()
    for o in out:
        masked = o.get("phoneNumber")
        if o.get("exists") is True and masked and o.get("domain") and o["domain"] not in seen \
                and not is_sensitive(str(o.get("name") or "")) and not is_sensitive(o["domain"]):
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
    async with httpx.AsyncClient(timeout=10) as hc:  # holehe modules set their own headers/cookies
        async def one(fn):
            try:
                await fn(inp.email, hc, out)
            except Exception as e:  # one broken module must not break the source
                log.debug("holehe module %s failed: %s", getattr(fn, "__name__", "?"), type(e).__name__)
        await asyncio.gather(*(one(f) for f in _modules()))
    safe, n_sensitive = split_sensitive(parse_results(out), name_key="domain")
    safe2 = []
    for s in safe:  # check the module name too ("tinder" module, domain may differ)
        if is_sensitive(s["site"]):
            n_sensitive += 1
        else:
            safe2.append(s)
    evidence = [Evidence(source="email", title=f"המייל רשום ב-{s['domain']}", url=f"https://{s['domain']}",
                         text=f"Email registered on {s['domain']}", via="email", meta={"site": s["site"]})
                for s in safe2]
    leaks = parse_phone_leaks(out)
    evidence += [Evidence(source="email", title=f"{p['domain']} חושף חלק ממספר הטלפון", url=f"https://{p['domain']}/#phone",
                          text=f"Password reset on {p['domain']} shows phone {p['masked']}", via="email", meta={"phone": True})
                 for p in leaks]
    return SourceResult(key="email", state="done", evidence=evidence, count=len(safe2),
                        extra={"phone_partial": leaks, "accounts": [{"site": s["site"], "url": f"https://{s['domain']}", "certain": True} for s in safe2],
                               "sensitive_count": n_sensitive})
