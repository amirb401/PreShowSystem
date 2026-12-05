"""Have I Been Pwned: breaches the email appeared in. Sensitive breaches are never named."""
import httpx

from ..config import Settings
from ..evidence import Evidence
from ..inputs import ScanInput
from ..sensitive import is_sensitive
from .base import SkipSource, SourceResult


async def run(inp: ScanInput, settings: Settings, client: httpx.AsyncClient) -> SourceResult:
    if not settings.hibp_api_key:
        raise SkipSource("לא הוגדר מפתח Have I Been Pwned")
    if not inp.email:
        raise SkipSource("לא הוזן מייל")
    res = await client.get(f"https://haveibeenpwned.com/api/v3/breachedaccount/{inp.email}",
                           params={"truncateResponse": "false"}, timeout=15,
                           headers={"hibp-api-key": settings.hibp_api_key, "user-agent": "exposure-scanner"})
    if res.status_code == 404:
        return SourceResult(key="breaches", state="done", extra={"breaches": [], "sensitive_count": 0})
    res.raise_for_status()
    evidence, safe, n_sensitive, phone_breaches = [], [], 0, []
    for b in res.json():
        name, date, data = str(b.get("Name", "")), str(b.get("BreachDate", "")), list(b.get("DataClasses") or [])
        sensitive = bool(b.get("IsSensitive")) or is_sensitive(name) or is_sensitive(str(b.get("Domain", "")))
        if sensitive:
            n_sensitive += 1
            evidence.append(Evidence(source="breaches", title="דליפה מאתר בקטגוריה רגישה", url="",
                                     text=f"{date[:4]}: {', '.join(data)}", via="email", meta={"sensitive": True}))
            continue
        if any("phone" in str(d).lower() for d in data):
            phone_breaches.append({"name": str(b.get("Title") or name), "date": date})
        safe.append({"name": str(b.get("Title") or name), "date": date, "data": data})
        evidence.append(Evidence(source="breaches", title=str(b.get("Title") or name),
                                 url=f"https://haveibeenpwned.com/PwnedWebsites#{name}",
                                 text=f"{date}: {', '.join(data)}", via="email",
                                 meta={"date": date, "data": data, "sensitive": False}))
    return SourceResult(key="breaches", state="done", evidence=evidence, count=len(evidence),
                        extra={"breaches": safe, "sensitive_count": n_sensitive, "phone_breaches": phone_breaches})
