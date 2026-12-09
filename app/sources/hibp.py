"""Have I Been Pwned: breaches the email appeared in. Sensitive breaches add no evidence (the AI never
sees their names); they go to the page by name in `sensitive_items` (D6)."""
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
        return SourceResult(key="breaches", state="done", extra={"breaches": [], "sensitive_count": 0, "sensitive_items": []})
    res.raise_for_status()
    evidence, safe, sensitive_items, phone_breaches = [], [], [], []
    for b in res.json():
        name, date, data = str(b.get("Name", "")), str(b.get("BreachDate", "")), list(b.get("DataClasses") or [])
        sensitive = bool(b.get("IsSensitive")) or is_sensitive(name) or is_sensitive(str(b.get("Domain", "")))
        if sensitive:
            sensitive_items.append({"site": str(b.get("Title") or name), "source": "breaches", "date": date[:4]})
            continue
        if any("phone" in str(d).lower() for d in data):
            phone_breaches.append({"name": str(b.get("Title") or name), "date": date})
        safe.append({"name": str(b.get("Title") or name), "date": date, "data": data})
        evidence.append(Evidence(source="breaches", title=str(b.get("Title") or name),
                                 url=f"https://haveibeenpwned.com/PwnedWebsites#{name}",
                                 text=f"{date}: {', '.join(data)}", via="email",
                                 meta={"date": date, "data": data, "sensitive": False}))
    return SourceResult(key="breaches", state="done", evidence=evidence, count=len(evidence) + len(sensitive_items),
                        extra={"breaches": safe, "sensitive_count": len(sensitive_items), "sensitive_items": sensitive_items,
                               "phone_breaches": phone_breaches})
