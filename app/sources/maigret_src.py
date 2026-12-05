"""Maigret: find accounts that use the same username across ~500 top sites.

Runs Maigret as a subprocess (its CLI + JSON report is its stable interface). We use Popen in a
thread instead of asyncio subprocesses so it works under any Windows event loop.
"""
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

from ..config import Settings
from ..evidence import Evidence
from ..inputs import ScanInput
from ..sensitive import split_sensitive
from .base import SkipSource, SourceResult

TOP_SITES = 300  # 500 sites could exceed the 110 s source deadline for very active usernames
FIELD_KEYS = ("fullname", "bio", "location", "links")


async def _run_maigret(username: str, out_dir: Path, timeout: float) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "maigret", username, "--json", "simple", "--top-sites", str(TOP_SITES),
           "--timeout", "7", "--no-progressbar", "--no-color", "--folderoutput", str(out_dir)]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    try:
        await asyncio.to_thread(proc.wait, timeout)
    except BaseException:  # timeout, cancellation: never leave the child running
        proc.kill()
        raise


def parse_report(data: dict, username: str) -> list[dict]:
    out = []
    for site, entry in (data or {}).items():
        status = entry.get("status") or {}
        if status.get("status") != "Claimed":
            continue
        ids = status.get("ids") or {}
        out.append({
            "site": status.get("site_name") or site,
            "url": status.get("url") or entry.get("url_user") or "",
            "tags": list(status.get("tags") or (entry.get("site") or {}).get("tags") or []),
            "fields": {k: str(ids[k])[:300] for k in FIELD_KEYS if ids.get(k)},
        })
    return out


async def run(inp: ScanInput, settings: Settings, tmp_dir: Path, timeout: float = 115) -> SourceResult:
    if not inp.usernames:
        raise SkipSource("לא הוזן שם משתמש")

    async def one(u: str) -> list[dict]:
        d = Path(tmp_dir) / "maigret" / u
        await _run_maigret(u, d, timeout)
        f = d / f"report_{u}_simple.json"
        if not f.exists():
            return []
        return parse_report(json.loads(f.read_text(encoding="utf-8")), u)

    found = [a for lst in await asyncio.gather(*(one(u) for u in inp.usernames)) for a in lst]
    safe, n_sensitive = split_sensitive(found)
    evidence = []
    for a in safe:
        details = "; ".join(f"{k}: {v}" for k, v in a["fields"].items())
        evidence.append(Evidence(source="accounts", title=f"חשבון ב-{a['site']}", url=a["url"],
                                 text=f"{a['site']} {details}".strip(), via="username",
                                 meta={"site": a["site"], "certain": False}))
    return SourceResult(key="accounts", state="done", evidence=evidence, count=len(safe),
                        extra={"accounts": [{"site": a["site"], "url": a["url"], "certain": False} for a in safe],
                               "sensitive_count": n_sensitive})
