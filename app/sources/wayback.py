import asyncio

import httpx

from app.config import Settings
from app.evidence import Evidence
from app.sources.base import SkipSource, SourceResult

CDX_URL = "https://web.archive.org/cdx/search/cdx"
URL_TIMEOUT = 15.0
TOTAL_TIMEOUT = 18.0


def _date(ts: str) -> str:
    return f"{ts[0:4]}-{ts[4:6]}-{ts[6:8]}"


def parse_cdx(rows: list[list[str]]) -> dict | None:
    data = rows[1:]
    if not data:
        return None
    oldest, newest = data[0], data[-1]
    return {
        "url": oldest[1], "count": len(data),
        "oldest": _date(oldest[0]), "newest": _date(newest[0]),
        "oldest_url": f"https://web.archive.org/web/{oldest[0]}/{oldest[1]}",
    }


async def _fetch(client: httpx.AsyncClient, url: str) -> dict | None:
    params = {"url": url, "output": "json", "fl": "timestamp,original,statuscode",
              "filter": "statuscode:200", "collapse": "timestamp:6"}
    async def _go() -> dict | None:
        resp = await client.get(CDX_URL, params=params, timeout=URL_TIMEOUT)
        resp.raise_for_status()
        return parse_cdx(resp.json())

    return await asyncio.wait_for(_go(), timeout=URL_TIMEOUT)


async def run(urls: list[str], settings: Settings, client: httpx.AsyncClient, via: dict | None = None) -> SourceResult:
    """via maps each looked-up URL to how it was found; a snapshot carries that URL's via."""
    if not settings.enable_wayback:
        raise SkipSource("Wayback כבוי")
    if not urls:
        raise SkipSource("אין כתובות לבדיקה")
    urls = list(dict.fromkeys(urls))
    tasks = [asyncio.create_task(_fetch(client, u)) for u in urls]
    try:
        _, pending = await asyncio.wait(tasks, timeout=TOTAL_TIMEOUT)
    finally:  # also when run itself is cancelled: no fetch outlives it
        unfinished = [t for t in tasks if not t.done()]
        for t in unfinished:
            t.cancel()
        if unfinished:
            await asyncio.gather(*unfinished, return_exceptions=True)
    archive, vias, errors = [], [], []
    for u, t in zip(urls, tasks):
        if t in pending:
            errors.append(TimeoutError("wayback timeout"))
        elif t.exception() is not None:
            errors.append(t.exception())
        elif t.result() is not None:
            archive.append(t.result())
            vias.append((via or {}).get(u, "username"))
    if len(errors) == len(tasks):
        raise errors[0]
    evidence = [Evidence(
        source="wayback", title=a["url"],
        url=a["oldest_url"],
        text=f"{a['count']} snapshots, {a['oldest']} - {a['newest']}", via=v,
        meta={"count": a["count"], "oldest": a["oldest"], "newest": a["newest"]},
    ) for a, v in zip(archive, vias)]
    return SourceResult(key="wayback", state="done", evidence=evidence, count=len(evidence),
                        extra={"archive": archive})
