"""Staged scan: run sources in parallel under per-source timeouts and one overall deadline,
stream NDJSON-ready events, then stream the AI findings. Nothing is persisted."""
import asyncio
import logging
import re
import tempfile
from pathlib import Path
from typing import AsyncIterator, Awaitable, Callable
from urllib.parse import urlsplit

import anyio
import httpx

from .analyze import stream_findings
from .candidates import fetch_image
from .config import Settings
from .birthday import detect_birthday
from .habits import compute_habits
from .evidence import (ARCHIVE_CAP, PREFIX, Evidence, EvidenceStore, archive_candidates, norm_url, profile_handle,
                       social_candidates)
from .inputs import ScanInput
from .phone import mask_phone
from .phone_checks import breach_items, numint_items, partial_items, text_exposure
from .sources import wayback as wayback_src
from .sources import facebook, google, gravatar, hibp, holehe_src, instagram, lens, linkedin, maigret_src, numint_src
from .sources.base import SkipSource, SourceResult

log = logging.getLogger(__name__)

DEADLINE_S = 210.0        # collection: stage 1 and every follow-up (D2)
TOTAL_DEADLINE_S = 300.0  # whole scan including the AI report
TIMEOUTS = {"google": 15, "email": 60, "accounts": 125, "breaches": 15, "phone": 45, "gravatar": 10, "instagram": 120,
            "facebook": 120, "photos": 50, "linkedin": 30, "wayback": 20, "google_account": 60}
IG_CAP = 2
ACCOUNT_KEYS = ("email", "accounts", "gravatar", "phone")  # email first: its sensitive entry wins a same-site duplicate
HIBP_ENABLED = False  # Have I Been Pwned is switched off for now; flip to True to bring it back
FB_CAP = 1
# Follow-ups start as soon as a qualifying URL arrives. Caps hold across the whole scan and each URL
# runs once. Event contract: a follow-up key may go running -> final more than once (a later batch can
# start after an earlier one ended); its last source event is its state, counts summed over batches.
FOLLOWUP_CAPS = {"instagram": IG_CAP, "facebook": FB_CAP, "photos": lens.MAX_PHOTOS, "wayback": ARCHIVE_CAP}
FOLLOWUP_MIN_LEFT_S = 15  # no follow-up starts this close to the deadline: it would only be cut off
CANCEL_WAIT_S = 5  # cancelled tasks get this long to finish before we stop waiting


_CONFIRMED_VIA = {"phone", "email", "provided"}
_URL_RE = re.compile(r"https?://[^\s'\"\]\[,]+")


def _links(value) -> list[str]:
    """URLs from a Maigret `links` field (a list, or a string such as "['https://a', 'https://b']")."""
    return [u for v in (value if isinstance(value, list) else [value]) for u in _URL_RE.findall(str(v or ""))]


def accounts_items(accounts: list[dict], store: EvidenceStore) -> list[dict]:
    """The accounts list for the page: one entry per URL (or site when there is no URL). An account that
    links to one of the user's confirmed accounts is marked likely_you. Confirmed means found by phone or
    email, or confirmed/typed as the user's own; never a Maigret hit (a namesake can cross-link his own
    profiles), and a derived hit (someone else's username) is never marked."""
    # A bare homepage (numint's https://www.instagram.com/) is a site, not an account: never a confirmation.
    confirmed = {norm_url(e.url) for e in store.all()
                 if e.url and e.source != "accounts" and e.via in _CONFIRMED_VIA and urlsplit(e.url).path.strip("/")}
    out: dict[str, dict] = {}
    for a in accounts:
        key = norm_url(a.get("url", "")) or "site:" + str(a.get("site", "")).lower()
        item = out.get(key)
        if item is None:
            out[key] = item = dict(a)
        else:
            for flag in ("certain", "likely_you", "badge"):
                if a.get(flag):
                    item[flag] = True
        own = norm_url(item.get("url", ""))
        links = _links((a.get("fields") or {}).get("links"))
        if item.get("likely_you") or item.get("via_username"):
            continue
        if any(norm_url(u) != own and norm_url(u) in confirmed for u in links):
            item["likely_you"] = item["badge"] = True
            for e in store.all():
                if own and norm_url(e.url) == own and e.via != "derived":
                    e.meta["likely_you"] = True
    return list(out.values())


def filter_linkedin(urls) -> list[str]:
    """The first confirmed LinkedIn profile URL (one per scan)."""
    for u in urls or []:
        if isinstance(u, str) and u.startswith("https://") and profile_handle(u, "linkedin"):
            return [u]
    return []


def filter_confirmed(urls) -> tuple[list[str], list[str]]:
    """Keep only Instagram/Facebook profile URLs the user confirmed (caps applied)."""
    ig, fb, seen = [], [], set()
    for u in urls or []:
        if not isinstance(u, str) or not u.startswith("https://"):
            continue
        for platform, out, cap in (("instagram", ig, IG_CAP), ("facebook", fb, FB_CAP)):
            h = profile_handle(u, platform)
            if h and (platform, h) not in seen and len(out) < cap:
                seen.add((platform, h))
                out.append(u)
    return ig, fb

Source = Callable[[dict], Awaitable[SourceResult]]

DEFAULT_SOURCES: dict[str, Source] = {
    "google": lambda c: google.run(c["inp"], c["settings"], c["client"]),
    "accounts": lambda c: maigret_src.run(c["inp"], c["settings"], Path(c["tmp_dir"]), timeout=TIMEOUTS["accounts"] - 5),
    "email": lambda c: holehe_src.run(c["inp"], c["settings"]),
    "gravatar": lambda c: gravatar.run(c["inp"], c["settings"], c["client"]),
    "phone": lambda c: numint_src.run(c["inp"], c["settings"]),
    "breaches": lambda c: hibp.run(c["inp"], c["settings"], c["client"]),
    "instagram": lambda c: instagram.run(c["urls"], c["settings"], c["client"], via=c["via"]),
    "linkedin": lambda c: linkedin.run(c["urls"], c["inp"], c["settings"], c["client"]),
    "photos": lambda c: lens.run(c["urls"], c["settings"], c["client"]),
    "wayback": lambda c: wayback_src.run(c["urls"], c["settings"], c["client"], via=c["via"]),
    "facebook": lambda c: facebook.run(c["urls"], c["settings"], c["client"], via=next(iter(c["via"].values()), "username")),
}

NOTHING_FOUND = "לא מצאנו עליך כמעט כלום. העלו צילומי מסך של הפרופילים כדי לקבל תמונה מלאה."


def stage1_instagram(inp: ScanInput, conf_ig: list[str]) -> list[str]:
    """Instagram URLs to scrape first. An exact handle overrides the picker and typed usernames."""
    if inp.instagram:
        return [f"https://www.instagram.com/{inp.instagram}/"]
    typed = [f"https://www.instagram.com/{u}/" for u in inp.usernames]
    typed_handles = {_handle(x) for x in typed}
    return ([u for u in conf_ig if _handle(u) not in typed_handles] + typed)[:IG_CAP]


def _launch_key(key: str, url: str) -> str:
    """Identity of a follow-up URL: the profile handle for Instagram/Facebook, else the normalized URL."""
    h = profile_handle(url, key) if key in ("instagram", "facebook") else None
    return f"{key}:{h}" if h else norm_url(url)


def _handle(url: str) -> str:
    segs = [s for s in urlsplit(url).path.split("/") if s]
    return segs[0].lower() if segs else ""


async def details_event(r: SourceResult, client) -> dict | None:
    """Structured items for the 'what we found, source by source' report section."""
    if r.key == "photos" and r.state == "done":
        imgs = await asyncio.gather(*(fetch_image(m["thumbnail"], client) if m.get("thumbnail") else asyncio.sleep(0, "")
                                      for m in r.extra.get("matches", [])))
        return {"type": "details", "source": "photos", "items": [{"title": m["title"], "url": m["url"], "source": m["source"],
                                                                  "image": img} for m, img in zip(r.extra.get("matches", []), imgs)]}
    if r.key == "linkedin" and r.state == "done":
        prof, items = r.extra.get("profile"), []
        if prof:
            items.append({"kind": "profile", **prof})
        items += [{"kind": "mention", **m} for m in r.extra.get("mentions", [])]
        return {"type": "details", "source": "linkedin", "items": items}
    if r.state != "done" or r.key not in ("google", "instagram", "facebook"):
        return None
    items = []
    for e in r.evidence:
        m = e.meta
        if r.key == "google":
            items.append({"title": e.title, "url": e.url, "snippet": e.text, "via": e.via})
        elif r.key == "facebook":
            items.append({"url": e.url, "date": m.get("date", ""), "text": m.get("text", "")})
        elif m.get("kind") == "profile":
            items.append({"kind": "profile", "url": e.url, "name": m.get("name", ""), "bio": m.get("bio", ""),
                          "followers": m.get("followers"), "private": m.get("private"),
                          "image": await fetch_image(m.get("pic", ""), client) if m.get("pic") else ""})
        elif m.get("kind") == "post":
            items.append({"kind": "post", "url": e.url, "date": m.get("date", ""), "place": m.get("place", ""),
                          "caption": m.get("caption", ""), "tagged": m.get("tagged", "")})
    return {"type": "details", "source": r.key, "items": items}


PORTRAIT_PHOTOS = 6
PORTRAIT_MAX_BYTES = 1_500_000


async def portrait_photos(store: EvidenceStore, client) -> list[dict]:
    """Profile pictures + post photos, only from Instagram accounts the user said are theirs."""
    urls: list[tuple[str, str]] = []
    own = [e for e in store.all() if e.source == "instagram" and e.via == "provided"]
    for e in own:
        if e.meta.get("kind") == "profile" and e.meta.get("pic"):
            urls.append((e.meta["pic"], "תמונת הפרופיל שלך באינסטגרם"))
    for e in own:
        if e.meta.get("kind") == "post" and e.meta.get("image"):
            urls.append((e.meta["image"], f"תמונה מפוסט שלך באינסטגרם ({e.meta.get('date', '')})"))
    urls = urls[:PORTRAIT_PHOTOS]
    data = await asyncio.gather(*(fetch_image(u, client, max_bytes=PORTRAIT_MAX_BYTES) for u, _ in urls))
    photos = []
    for (_, label), d in zip(urls, data):
        if d.startswith("data:image/") and ";base64," in d:
            media_type, b64 = d[5:].split(";base64,", 1)
            photos.append({"media_type": media_type, "data": b64, "label": label})
    return photos


_LIST_FIELDS = ("places", "private", "timestamps", "archive", "breaches", "sensitive_items", "matches")


def validate_result(r: SourceResult) -> None:
    """Raises TypeError when a source's result is malformed, so it fails only that source."""
    extra = r.extra
    if not isinstance(extra, dict):
        raise TypeError("extra is not a dict")
    if not isinstance(r.evidence, list) or not all(
            isinstance(e, Evidence) and e.source in PREFIX and isinstance(e.url, str) for e in r.evidence):
        raise TypeError("bad evidence")
    if r.key in ACCOUNT_KEYS and "accounts" in extra:
        acc = extra["accounts"]
        if not isinstance(acc, list) or not all(
                isinstance(a, dict) and isinstance(a.get("url", ""), str)
                and isinstance(a.get("fields", {}), dict) for a in acc):
            raise TypeError("bad accounts")
    if "sensitive_count" in extra and (type(extra["sensitive_count"]) is not int):
        raise TypeError("bad sensitive_count")
    if any(k in extra and not isinstance(extra[k], list) for k in _LIST_FIELDS):
        raise TypeError("expected a list")
    if "phone" in extra and not isinstance(extra["phone"], dict):
        raise TypeError("bad phone")


async def _run_one(key: str, fn: Source, ctx: dict) -> SourceResult:
    try:
        r = await asyncio.wait_for(fn(ctx), TIMEOUTS[key])
        if r.state == "done":
            validate_result(r)
        return r
    except SkipSource as e:
        return SourceResult(key=key, state="skipped", note=str(e))
    except (asyncio.TimeoutError, TimeoutError):
        return SourceResult(key=key, state="failed", note="timeout")
    except Exception as e:  # any source bug or network error: report and keep going
        log.warning("source %s failed: %s", key, type(e).__name__)
        return SourceResult(key=key, state="failed", note="error")


async def run_scan(inp: ScanInput, images: list[dict], settings: Settings, *,
                   sources: dict[str, Source] | None = None, analyzer=None,
                   confirmed=()) -> AsyncIterator[dict]:
    sources = sources or DEFAULT_SOURCES
    analyzer = analyzer or stream_findings
    store = EvidenceStore()
    tmp = tempfile.TemporaryDirectory(prefix="scan-", ignore_cleanup_errors=True)
    accounts: list[dict] = []
    last_accounts: dict = {"items": []}
    acc_sensitive = {k: 0 for k in ACCOUNT_KEYS}
    acc_sens_items: dict[str, list[dict]] = {k: [] for k in ACCOUNT_KEYS}
    breaches_sensitive = {"count": 0}
    places: list[dict] = []
    timestamps: list[str] = []
    private: list[str] = []
    archive: list[dict] = []
    details_acc: dict[str, list[dict]] = {k: [] for k in FOLLOWUP_CAPS}  # follow-up details, all batches
    phone_extra = {"partial": [], "breach": [], "numint": None}
    tasks: dict[asyncio.Task, str] = {}  # running tasks drain() still reports on
    spawned: list[asyncio.Task] = []      # every task, so cleanup also waits for deadline-cancelled ones
    loop = asyncio.get_running_loop()
    deadline = loop.time() + DEADLINE_S
    total_deadline = loop.time() + TOTAL_DEADLINE_S
    log.info("scan start %s", mask_phone(inp.phone))

    def acc_sensitive_merged() -> tuple[list[dict], int]:
        """Sensitive account sites from holehe and Maigret, one entry per site, and their count."""
        items, sites, dupes = [], set(), 0
        for k in ACCOUNT_KEYS:
            for i in acc_sens_items[k]:
                site = str(i.get("site", "")).lower()
                if site in sites:
                    dupes += 1
                    continue
                sites.add(site)
                items.append(i)
        return items, sum(acc_sensitive.values()) - dupes

    launched: dict[str, set[str]] = {k: set() for k in FOLLOWUP_CAPS}  # every URL started, per key
    inflight = {k: 0 for k in FOLLOWUP_CAPS}
    ig_handles: list[str] = []  # Instagram handles actually launched, in launch order

    def with_handles(key: str, e: dict) -> dict:
        return {**e, "handles": list(ig_handles)} if key == "instagram" else e
    fu_results: dict[str, list[SourceResult]] = {k: [] for k in FOLLOWUP_CAPS}

    def source_event(key: str, r: SourceResult) -> dict | None:
        """A follow-up key reports once all its batches have ended: done if any batch was done."""
        if key not in FOLLOWUP_CAPS:
            return {"type": "source", "key": key, "state": r.state, "count": r.count, "note": r.note}
        fu_results[key].append(r)
        inflight[key] -= 1
        if inflight[key]:
            return None
        rs = fu_results[key]
        if ok := [x for x in rs if x.state == "done"]:
            return with_handles(key, {"type": "source", "key": key, "state": "done", "count": sum(x.count for x in ok),
                                      "note": next((x.note for x in ok if x.note), "")})
        pick = next((x for x in rs if x.state == "failed"), rs[0])
        return with_handles(key, {"type": "source", "key": key, "state": pick.state, "count": 0, "note": pick.note})

    def result_events(key: str, r: SourceResult) -> list[dict]:
        store.add(r.evidence)
        out = [s] if (s := source_event(key, r)) else []
        if r.key in ACCOUNT_KEYS and r.state == "done":
            accounts.extend(r.extra.get("accounts", []))
            acc_sensitive[r.key] = r.extra.get("sensitive_count", 0)
            acc_sens_items[r.key] = list(r.extra.get("sensitive_items", []))
            items, count = acc_sensitive_merged()
            last_accounts["items"] = accounts_items(accounts, store)
            out.append({"type": "accounts", "items": last_accounts["items"], "sensitive_count": count,
                        "sensitive_items": items})
        if r.key == "phone" and r.state == "done" and isinstance(r.extra.get("phone"), dict):
            phone_extra["numint"] = r.extra["phone"]
        if r.key == "email" and r.state == "done":
            phone_extra["partial"] = r.extra.get("phone_partial", [])
        if r.key == "breaches" and r.state == "done":
            phone_extra["breach"] = r.extra.get("phone_breaches", [])
        if r.key == "breaches" and r.state == "done":
            breaches_sensitive["count"] = r.extra.get("sensitive_count", 0)
            out.append({"type": "breaches", "items": r.extra.get("breaches", []),
                        "sensitive_count": r.extra.get("sensitive_count", 0),
                        "sensitive_items": r.extra.get("sensitive_items", [])})
        if r.key in ("instagram", "facebook") and r.state == "done":
            timestamps.extend(t for t in r.extra.get("timestamps", []) if isinstance(t, str))
        if r.key == "wayback" and r.state == "done":
            archive.extend(r.extra.get("archive", []))
            out.append({"type": "archive", "items": list(archive)})
        if r.key == "instagram" and r.state == "done":
            places.extend(r.extra.get("places", []))
            private.extend(u for u in r.extra.get("private", []) if u not in private)
            out.append({"type": "places", "items": list(places), "private": list(private)})
        return out

    client = httpx.AsyncClient(follow_redirects=True)
    base_ctx = {"inp": inp, "settings": settings, "client": client, "tmp_dir": tmp.name, "urls": [], "via": {}}

    def start(key: str, **extra) -> dict | None:
        """Starts a source. A follow-up key reports running only on its idle-to-busy transition."""
        t = asyncio.create_task(_run_one(key, sources[key], {**base_ctx, **extra}))
        tasks[t] = key
        spawned.append(t)
        if key in FOLLOWUP_CAPS:
            launched[key].update(k for u in extra["urls"] if (k := _launch_key(key, u)))
            if key == "instagram":
                for u in extra["urls"]:
                    if (h := profile_handle(u, "instagram")) and h not in ig_handles:
                        ig_handles.append(h)
            inflight[key] += 1
            if inflight[key] > 1:
                return None
        return with_handles(key, {"type": "source", "key": key, "state": "running"})

    def followup_candidates(key: str) -> list[str]:
        """Only strong, own pages: never Lens matches, LinkedIn mentions or Maigret recursive hits."""
        if key == "instagram":  # D1: an exact handle is the only Instagram account (started in stage 1)
            return [] if inp.instagram else social_candidates(store, "instagram", [])
        if key == "facebook":
            return [] if conf_fb else social_candidates(store, "facebook", [])
        if key == "photos":  # where else do the user's own profile pictures appear?
            return [e.meta["pic"] for e in store.all() if e.source == "instagram" and e.via == "provided"
                    and e.meta.get("kind") == "profile" and e.meta.get("pic")]
        return archive_candidates(store, inp, conf_ig + conf_fb + conf_li)  # the user's own pages in the Archive

    def launch_followups() -> list[dict]:
        """Starts every new qualifying URL, per key, within the caps, unless the deadline is too near."""
        if deadline - loop.time() < FOLLOWUP_MIN_LEFT_S:
            return []
        via_of = {e.url: e.via for e in store.all()}
        via_norm = {norm_url(e.url): e.via for e in store.all() if e.url}
        own = {norm_url(u) for u in conf_ig + conf_fb + conf_li}
        if inp.instagram:
            own.add(norm_url(f"https://www.instagram.com/{inp.instagram}/"))
        out = []
        for key, cap in FOLLOWUP_CAPS.items():
            seen, fresh = set(launched[key]), []
            for u in followup_candidates(key):
                if (k := _launch_key(key, u)) and k not in seen and len(seen) < cap:
                    seen.add(k)
                    fresh.append(u)
            if not fresh:
                continue
            if key in ("instagram", "facebook"):
                via = {"via": {u: via_of.get(u, "username") for u in fresh}}
            elif key == "wayback":  # each snapshot keeps the via of the page it was looked up for
                via = {"via": {u: "provided" if norm_url(u) in own else via_norm.get(norm_url(u), "username")
                               for u in fresh}}
            else:
                via = {}
            if (e := start(key, urls=fresh, **via)) is not None:
                out.append(e)
        return out

    async def drain():
        """Yield events as tasks finish, starting follow-ups as their URLs arrive; on the overall
        deadline, cancel the rest as timed out."""
        while tasks:
            done, _ = await asyncio.wait(set(tasks), timeout=max(0, deadline - loop.time()),
                                         return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                key = tasks.pop(t)
                r = t.result()
                for e in result_events(key, r) + launch_followups():  # follow-ups start before details load
                    yield e
                if (d := await details_event(r, client)) is not None:
                    if d["source"] in details_acc:  # each batch adds to what earlier batches showed
                        details_acc[d["source"]].extend(d["items"])
                        d = {**d, "items": list(details_acc[d["source"]])}
                    yield d
            if not done:
                for t in list(tasks):  # cancelled, not awaited here: cleanup waits for them, bounded
                    t.cancel()
                    key = tasks.pop(t)
                    for e in result_events(key, SourceResult(key=key, state="failed", note="timeout")):
                        yield e

    try:
        # ---- Stage 1, then follow-ups (Instagram, Facebook, photos, Wayback) as qualifying URLs arrive
        conf_ig, conf_fb = filter_confirmed(confirmed)
        conf_li = filter_linkedin(confirmed)
        ig_urls = stage1_instagram(inp, conf_ig)
        starts = [start(k) for k in ("google", "accounts", "email", "gravatar", "phone") + (("breaches",) if HIBP_ENABLED else ())]
        if ig_urls:
            starts.append(start("instagram", urls=ig_urls, via={u: "provided" for u in ig_urls}))
        if conf_fb:
            starts.append(start("facebook", urls=conf_fb, via={u: "provided" for u in conf_fb}))
        if conf_li:
            starts.append(start("linkedin", urls=conf_li))
        for e in starts + launch_followups():
            if e is not None:
                yield e
        async for e in drain():
            yield e

        # ---- Accounts again: a link to a profile confirmed later (e.g. Instagram) can mark an account likely_you
        if accounts and (final := accounts_items(accounts, store)) != last_accounts["items"]:
            items, count = acc_sensitive_merged()
            yield {"type": "accounts", "items": final, "sensitive_count": count, "sensitive_items": items}

        # ---- Posting habits, from the timestamps of the user's own posts
        habits = compute_habits(timestamps)
        if habits:
            yield {"type": "habits", **habits}

        # ---- Phone exposure, from everything collected so far
        numint = phone_extra["numint"]
        phone_event = {"type": "phone", "items": text_exposure(store, inp.phone) + partial_items(phone_extra["partial"])
                       + breach_items(phone_extra["breach"]) + numint_items(numint)}
        if numint:
            phone_event["line"] = {"carrier": numint.get("carrier"), "line_type": numint.get("line_type")}
        yield phone_event

        # ---- Birthday, only from the user's own posts about their own birthday
        if (bday := detect_birthday(store)):
            yield {"type": "birthday", **bday}
            y = f"/{bday['year']}" if bday["year"] else ""
            store.add([Evidence(source="instagram" if "instagram.com" in bday["urls"][0] else "facebook",
                                title="birthday", url=bday["urls"][0], via="provided",
                                text=f"ESTIMATED BIRTHDAY (from the user's own posts): {bday['day']}/{bday['month']}{y},"
                                     f" confidence {bday['confidence']}")])

        # ---- Stage 3: analysis
        if not store.all() and not images:
            yield {"type": "summary", "score": 1, "headline": NOTHING_FOUND}
        elif not settings.ai_key:
            yield {"type": "error", "text": f"חסר מפתח AI ({settings.ai_key_name}). הוסיפו אותו ב'⚙️ המפתחות שלי' בעמוד הראשון. הרשימות למטה עדיין נכונות."}
        else:
            yield {"type": "status", "text": "מנתחים את כל מה שמצאנו…"}
            photos = await portrait_photos(store, client)
            # The AI gets only the total count of sensitive hits, never their names (D6).
            agen = analyzer(store, images, inp, settings, photos=photos,
                            sensitive_count=acc_sensitive_merged()[1] + breaches_sensitive["count"], habits=habits)
            try:
                while True:
                    left = total_deadline - loop.time()
                    if left <= 0:
                        raise TimeoutError
                    try:
                        o = await asyncio.wait_for(agen.__anext__(), left)
                    except StopAsyncIteration:
                        break
                    yield o
            except (asyncio.TimeoutError, TimeoutError):
                yield {"type": "error", "text": "הניתוח לקח יותר מדי זמן. מה שמופיע כאן נכון, אבל ייתכן שחסרים ממצאים."}
            except Exception as e:
                log.warning("analysis failed: %s", type(e).__name__)
                yield {"type": "error", "text": "הניתוח נכשל. הרשימות למטה עדיין נכונות. נסו שוב בעוד רגע."}
            finally:
                # Shielded (a Starlette disconnect re-cancels every await) and bounded (a stuck close can't hang us).
                with anyio.CancelScope(shield=True), anyio.move_on_after(CANCEL_WAIT_S):
                    try:
                        await agen.aclose()
                    except Exception as e:
                        log.warning("analysis close failed: %s", type(e).__name__)
        yield {"type": "done"}
    finally:
        try:
            # Starlette cancels the streaming task through an anyio cancel scope, which re-cancels
            # every await in the scope; shield cleanup so it actually runs.
            with anyio.CancelScope(shield=True):
                for t in spawned:
                    t.cancel()
                if spawned:
                    await asyncio.wait(spawned, timeout=CANCEL_WAIT_S)
                await client.aclose()
        finally:
            tmp.cleanup()
            log.info("scan end %s evidence=%d", mask_phone(inp.phone), len(store.all()))
