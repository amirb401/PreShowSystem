import asyncio
import hashlib

import httpx

from app.config import Settings
from app.evidence import Evidence
from app.inputs import ScanInput
from app.sources.base import SkipSource, SourceResult

GRAVATAR_URL = "https://api.gravatar.com/v3/profiles/"
TIMEOUT = 10.0


def email_hash(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()


async def run(inp: ScanInput, settings: Settings, client: httpx.AsyncClient) -> SourceResult:
    if not settings.enable_gravatar:
        raise SkipSource("Gravatar כבוי")
    if not inp.email:
        raise SkipSource("לא הוזן אימייל")
    h = email_hash(inp.email)
    resp = await asyncio.wait_for(client.get(GRAVATAR_URL + h, timeout=TIMEOUT), timeout=TIMEOUT)
    if resp.status_code == 404:
        return SourceResult(key="gravatar", state="done", evidence=[], count=0, extra={"accounts": []})
    resp.raise_for_status()
    p = resp.json()
    parts = [p.get(k) for k in ("display_name", "location", "job_title", "company", "description")]
    evidence = [Evidence(
        source="gravatar", title=str(p.get("display_name") or "Gravatar"),
        url=str(p.get("profile_url") or f"https://gravatar.com/{h}"),
        text=", ".join(str(x) for x in parts if x), via="email",
        meta={"avatar_url": str(p.get("avatar_url") or "")},
    )]
    accounts = []
    for a in p.get("verified_accounts") or []:
        url = str(a.get("url") or "")
        if not url.startswith(("http://", "https://")):
            continue
        label = str(a.get("service_label") or a.get("service_type") or "")
        evidence.append(Evidence(source="gravatar", title=label, url=url, text="", via="email"))
        accounts.append({"site": label, "url": url, "certain": True})
    return SourceResult(key="gravatar", state="done", evidence=evidence, count=len(evidence),
                        extra={"accounts": accounts})
