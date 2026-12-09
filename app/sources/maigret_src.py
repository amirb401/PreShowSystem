"""Maigret: find accounts that use the same username across the top sites.

Runs Maigret as a subprocess (its CLI + JSON report is its stable interface) through the shared
tool runner (clean env, killed on timeout/cancel). With recursion Maigret also searches usernames
it finds on those accounts; their hits are someone else's pages until proven otherwise, so they are
emitted with via="derived" and never become scrape or archive targets.
"""
import asyncio
import json
import sys
from pathlib import Path

from .. import tools
from ..config import Settings
from ..evidence import Evidence
from ..inputs import MAX_USERNAMES, ScanInput
from ..matching import name_matches, name_score
from ..sensitive import is_sensitive
from .base import SkipSource, SourceResult

TOP_SITES = 500  # D2: depth over speed; with --timeout 10 this fits the 120 s tool budget
ENRICH_ARGS = ["--enrich"]  # secondary API/JSON endpoints: ~1 s more per username
BADGE_SCORE = 0.85  # fuzzy name match: only for the "כנראה שלך" badge and its order (D5)
TIMEOUT_NOTE = "הסריקה של Maigret הופסקה מפאת זמן; מוצגות תוצאות חלקיות"
_FIELD_ALIASES = {
    "fullname": "fullname", "name": "fullname", "location": "location", "bio": "bio",
    "description": "bio", "created_at": "created_at", "links": "links", "link": "links",
    "follower_count": "follower_count",
}


def _fields(ids: dict) -> dict:
    out: dict = {}
    for k, v in (ids or {}).items():
        dest = _FIELD_ALIASES.get(k)
        if dest and v not in (None, "") and dest not in out:
            out[dest] = str(v)[:300]
    return out


def parse_report(data: dict, searched: str) -> list[dict]:
    out = []
    for site, entry in (data or {}).items():
        if not isinstance(entry, dict):
            continue
        status = entry.get("status") or {}
        if status.get("status") != "Claimed":
            continue
        out.append({
            "site": str(status.get("site_name") or site),
            "url": str(entry.get("url_user") or status.get("url") or ""),
            "tags": list(status.get("tags") or (entry.get("site") or {}).get("tags") or []),
            "fields": _fields(status.get("ids") or {}),
            "username": str(entry.get("username") or searched),
        })
    return out


def _read_reports(folder: Path) -> list[tuple[str, list[dict]]]:
    """Every report in the folder: the searched username's and the recursive ones."""
    reports = []
    for f in sorted(Path(folder).glob("report_*_simple.json")):
        searched = f.name[len("report_"):-len("_simple.json")]
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            reports.append((searched, parse_report(data, searched)))
    return reports


def search_usernames(inp: ScanInput) -> list[str]:
    """The typed usernames plus the exact Instagram handle when it isn't one of them (3 at most)."""
    names = list(inp.usernames)
    if inp.instagram and inp.instagram.lower() not in {u.lower() for u in names} and len(names) < MAX_USERNAMES:
        names.append(inp.instagram)
    return names


async def run(inp: ScanInput, settings: Settings, tmp_dir: Path, timeout: float = 120) -> SourceResult:
    usernames = search_usernames(inp)
    if not usernames:
        raise SkipSource("לא הוזן שם משתמש")
    cmd = tools.resolve_cmd(settings.maigret_cmd, "maigret") or [sys.executable, "-m", "maigret"]
    folder_of = {u: Path(tmp_dir) / "maigret" / u for u in usernames}

    def argv_for(u: str) -> list[str]:
        return [*cmd, u, "--json", "simple", "--top-sites", str(TOP_SITES), "--timeout", "10",
                "--no-progressbar", "--no-color", *ENRICH_ARGS, "--folderoutput", str(folder_of[u])]

    for d in folder_of.values():
        d.mkdir(parents=True, exist_ok=True)
    outcomes = await asyncio.gather(*(tools.run_tool(argv_for(u), timeout) for u in usernames),
                                    return_exceptions=True)
    for o in outcomes:
        if isinstance(o, asyncio.TimeoutError):  # TimeoutError is an OSError on 3.11+: check first
            continue
        if isinstance(o, OSError):
            raise RuntimeError("maigret failed to run") from None
        if isinstance(o, BaseException):
            raise o
    timed_out = any(isinstance(o, asyncio.TimeoutError) for o in outcomes)

    typed = {u.lower() for u in usernames}
    names = inp.names()
    evidence, accounts, sensitive_items, seen = [], [], [], set()
    crashed = []
    for u, o in zip(usernames, outcomes):
        reports = _read_reports(folder_of[u])
        crashed.append(not reports and isinstance(o, tuple) and o[0] != 0)
        for _, found in reports:
            for a in found:
                key = (a["site"].lower(), a["url"].lower())
                if key in seen:
                    continue
                seen.add(key)
                owner = a["username"]
                derived = owner.lower() not in typed
                if is_sensitive(a["site"], a["tags"]):  # by name to the page only, never evidence (D6)
                    if not derived:  # someone else's username: neither shown nor counted
                        sensitive_items.append({"site": a["site"], "source": "accounts"})
                    continue
                fullname = a["fields"].get("fullname", "")
                # A derived hit belongs to someone else's username: never likely_you, only the fuzzy badge.
                likely = not derived and name_matches(fullname, names)
                badge = likely or max((name_score(n, fullname) for n in names), default=0.0) >= BADGE_SCORE
                meta = {"site": a["site"], "certain": False, "likely_you": likely, "tags": a["tags"], "fields": a["fields"]}
                acct = {"site": a["site"], "url": a["url"], "certain": False, "likely_you": likely, "badge": badge,
                        "fields": a["fields"]}
                if derived:
                    meta["via_username"] = acct["via_username"] = owner
                details = "; ".join(f"{k}: {v}" for k, v in a["fields"].items())
                evidence.append(Evidence(source="accounts", title=f"חשבון ב-{a['site']}", url=a["url"],
                                         text=f"{a['site']} {details}".strip(), via="derived" if derived else "username",
                                         meta=meta))
                accounts.append(acct)
    if all(crashed):  # every child failed and wrote nothing
        raise RuntimeError("maigret exited with an error")
    return SourceResult(key="accounts", state="done", evidence=evidence, count=len(accounts),
                        note=TIMEOUT_NOTE if timed_out else "",
                        extra={"accounts": accounts, "sensitive_count": len(sensitive_items),
                               "sensitive_items": sensitive_items})
