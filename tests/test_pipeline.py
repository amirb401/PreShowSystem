import asyncio
import json
import logging
import time
from pathlib import Path

import anyio
import pytest

from app import pipeline
from app.inputs import ScanInput
from app.prompt import build_user_content
from app.sources.base import SkipSource, SourceResult
from tests.helpers import ev


def make_sources(**over):
    """Fake sources. Each has the same call shape the pipeline uses: (ctx) -> SourceResult."""
    calls = {}

    def rec(key, result=None, exc=None, delay=0.0):
        async def f(ctx):
            calls.setdefault(key, []).append(ctx)
            await asyncio.sleep(delay)
            if exc:
                raise exc
            return result or SourceResult(key=key, state="done")
        return f

    srcs = {
        "google": rec("google", SourceResult("google", "done", [ev("google", "https://a.com", via="phone")], 1)),
        "accounts": rec("accounts", SourceResult("accounts", "done", [], 0, extra={"accounts": [{"site": "GitHub", "url": "https://github.com/dl", "certain": False}], "sensitive_count": 1})),
        "email": rec("email", SourceResult("email", "done", [], 0, extra={"accounts": [{"site": "spotify", "url": "https://spotify.com", "certain": True}], "sensitive_count": 0})),
        "gravatar": rec("gravatar"),
        "breaches": rec("breaches", SourceResult("breaches", "done", [], 0, extra={"breaches": [], "sensitive_count": 0})),
        "instagram": rec("instagram", SourceResult("instagram", "done", [], 0, extra={"places": [{"place": "Bangkok", "date": "2025-07-15", "url": "https://www.instagram.com/p/B/"}], "private": []})),
        "facebook": rec("facebook"),
        "photos": rec("photos"),
        "linkedin": rec("linkedin"),
        "phone": rec("phone"),
        "wayback": rec("wayback"),
    }
    for k, v in over.items():
        srcs[k] = rec(k, **v) if isinstance(v, dict) else v
    return srcs, calls


async def fake_analyzer(store, images, inp, settings, **kw):
    yield {"type": "fact", "text": "x", "url": ""}
    yield {"type": "summary", "score": 5, "headline": "h"}


async def collect(gen):
    return [e async for e in gen]


INP = ScanInput(name="Dana Levi", phone="+972501234567", email="d@x.co", usernames=["dl"])


async def test_events_order_and_done(settings):
    srcs, calls = make_sources()
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    assert evs[0]["type"] == "source" and evs[0]["state"] == "running"
    assert evs[-1]["type"] == "done" and any(e["type"] == "fact" for e in evs)
    acc = [e for e in evs if e["type"] == "accounts"][-1]
    assert {a["site"] for a in acc["items"]} == {"GitHub", "spotify"} and acc["sensitive_count"] == 1
    assert next(e for e in evs if e["type"] == "places")["items"][0]["place"] == "Bangkok"
    # instagram ran in stage 1 for the provided username
    assert calls["instagram"][0]["urls"] == ["https://www.instagram.com/dl/"]


async def test_failing_source_does_not_stop_scan(settings):
    srcs, _ = make_sources(google={"exc": RuntimeError("boom")})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    g = [e for e in evs if e["type"] == "source" and e["key"] == "google"]
    assert g[-1]["state"] == "failed" and evs[-1]["type"] == "done"


async def test_skip_source(settings, monkeypatch):
    monkeypatch.setattr(pipeline, "HIBP_ENABLED", True)
    srcs, _ = make_sources(breaches={"exc": SkipSource("no key")})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    b = [e for e in evs if e["type"] == "source" and e["key"] == "breaches"][-1]
    assert b["state"] == "skipped" and b["note"] == "no key"


async def test_stage2_uses_strong_urls_only(settings):
    srcs, calls = make_sources(google={"result": SourceResult("google", "done", [
        ev("google", "https://instagram.com/stranger", via="name"),
        ev("google", "https://www.facebook.com/dana.levi", via="phone")], 2)})
    await collect(pipeline.run_scan(ScanInput(name="Dana Levi", phone="+972501234567"), [], settings, sources=srcs, analyzer=fake_analyzer))
    assert "instagram" not in calls
    assert calls["facebook"][0]["urls"] == ["https://www.facebook.com/dana.levi"]


async def test_stage2_instagram_found_by_phone(settings):
    srcs, calls = make_sources(google={"result": SourceResult("google", "done", [ev("google", "https://instagram.com/found", via="phone")], 1)})
    await collect(pipeline.run_scan(ScanInput(phone="+972501234567"), [], settings, sources=srcs, analyzer=fake_analyzer))
    assert calls["instagram"][0]["urls"] == ["https://instagram.com/found"]


async def test_stage2_does_not_rescrape_provided(settings):
    srcs, calls = make_sources(accounts={"result": SourceResult("accounts", "done", [ev("accounts", "https://www.instagram.com/dl", via="username")], 1, extra={"accounts": [], "sensitive_count": 0})})
    await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    assert len(calls["instagram"]) == 1


async def test_timeout_marks_failed(settings, monkeypatch):
    monkeypatch.setitem(pipeline.TIMEOUTS, "google", 0.05)
    srcs, _ = make_sources(google={"delay": 1.0})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    g = [e for e in evs if e["type"] == "source" and e["key"] == "google"][-1]
    assert g["state"] == "failed" and g["note"] == "timeout"


async def test_overall_deadline(settings, monkeypatch):
    monkeypatch.setattr(pipeline, "DEADLINE_S", 0.1)
    srcs, _ = make_sources(accounts={"delay": 2.0})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    a = [e for e in evs if e["type"] == "source" and e["key"] == "accounts"][-1]
    assert a["state"] == "failed" and a["note"] == "timeout" and evs[-1]["type"] == "done"


async def test_nothing_found_summary(settings):
    empty = {k: {"result": SourceResult(k, "done")} for k in ("google", "accounts", "email", "breaches", "instagram", "facebook")}
    srcs, _ = make_sources(**empty)
    called = []

    async def an(*a, **kw):
        called.append(1)
        yield {}
    evs = await collect(pipeline.run_scan(ScanInput(name="Dana Levi"), [], settings, sources=srcs, analyzer=an))
    assert not called and any(e["type"] == "summary" and e["score"] == 1 for e in evs) and evs[-1]["type"] == "done"


async def test_analyzer_error_reported(settings):
    srcs, _ = make_sources()

    async def bad(*a, **kw):
        raise RuntimeError("api down")
        yield {}
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=bad))
    assert any(e["type"] == "error" for e in evs) and evs[-1]["type"] == "done"


async def test_cancel_cleans_temp(settings):
    seen = {}

    async def slow_accounts(ctx):
        seen["tmp"] = Path(ctx["tmp_dir"])
        await asyncio.sleep(10)
    srcs, _ = make_sources(accounts=slow_accounts)
    gen = pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer)
    await gen.__anext__()
    for _ in range(20):
        if "tmp" in seen:
            break
        await asyncio.sleep(0.01)
    assert seen["tmp"].exists()
    await gen.aclose()
    assert not seen["tmp"].exists()


async def test_missing_anthropic_key_message(settings):
    from app.config import Settings
    srcs, _ = make_sources()
    evs = await collect(pipeline.run_scan(INP, [], Settings(), sources=srcs, analyzer=fake_analyzer))
    err = next(e for e in evs if e["type"] == "error")
    assert "ANTHROPIC_API_KEY" in err["text"] and not any(e["type"] == "fact" for e in evs)


async def test_analysis_is_bounded_by_total_deadline(settings, monkeypatch):
    monkeypatch.setattr(pipeline, "TOTAL_DEADLINE_S", 5.0)
    srcs, _ = make_sources()

    async def slow(*a, **kw):
        yield {"type": "fact", "text": "first", "url": ""}
        await asyncio.sleep(5)
        yield {"type": "fact", "text": "never", "url": ""}
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=slow))
    texts = [e.get("text") for e in evs if e["type"] == "fact"]
    assert texts == ["first"] and any(e["type"] == "error" for e in evs) and evs[-1]["type"] == "done"


async def test_private_accounts_accumulate(settings):
    runs = iter([["dl"], ["second"]])

    async def ig(ctx):
        return SourceResult("instagram", "done", [], 0, extra={"places": [], "private": next(runs)})
    srcs, _ = make_sources(instagram=ig,
        google={"result": SourceResult("google", "done", [ev("google", "https://instagram.com/second", via="phone")], 1)})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    last = [e for e in evs if e["type"] == "places"][-1]
    assert last["private"] == ["dl", "second"]


def test_confirmed_filtered():
    ig, fb = pipeline.filter_confirmed([
        "https://www.instagram.com/a/", "https://instagram.com/p/post1", "https://evil.com/x", "javascript:alert(1)",
        "https://www.instagram.com/b/", "https://www.instagram.com/c/", "https://www.facebook.com/dana.levi",
        "https://www.facebook.com/second", 42])
    assert ig == ["https://www.instagram.com/a/", "https://www.instagram.com/b/"]
    assert fb == ["https://www.facebook.com/dana.levi"]


async def test_confirmed_ig_and_fb_scraped_in_stage1(settings, monkeypatch):
    monkeypatch.setattr(pipeline, "HIBP_ENABLED", True)
    srcs, calls = make_sources()
    evs = await collect(pipeline.run_scan(ScanInput(name="Dana Levi"), [], settings, sources=srcs, analyzer=fake_analyzer,
                                          confirmed=["https://www.instagram.com/dana.levi/", "https://www.facebook.com/dana.levi"]))
    running = [e["key"] for e in evs if e["type"] == "source" and e["state"] == "running"]
    assert running[:8] == ["google", "accounts", "email", "gravatar", "phone", "breaches", "instagram", "facebook"]
    assert calls["instagram"][0]["urls"] == ["https://www.instagram.com/dana.levi/"]
    assert calls["instagram"][0]["via"] == {"https://www.instagram.com/dana.levi/": "provided"}
    assert calls["facebook"][0]["urls"] == ["https://www.facebook.com/dana.levi"] and len(calls["facebook"]) == 1


async def test_details_event_google_fields(settings):
    srcs, _ = make_sources(google={"result": SourceResult("google", "done", [
        ev("google", "https://a.com", via="phone", text="snippet A", title="Title A")], 1)})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    d = next(e for e in evs if e["type"] == "details" and e["source"] == "google")
    assert d["items"] == [{"title": "Title A", "url": "https://a.com", "snippet": "snippet A", "via": "phone"}]


async def test_details_instagram_structured(monkeypatch):
    async def fake_img(url, client):
        return "data:image/jpeg;base64,AA" if url else ""
    monkeypatch.setattr(pipeline, "fetch_image", fake_img)
    r = SourceResult("instagram", "done", [
        ev("instagram", "https://www.instagram.com/me/", via="provided", meta={"kind": "profile", "name": "Dana", "bio": "PM",
           "followers": 5, "private": False, "pic": "https://x.cdninstagram.com/p.jpg"}),
        ev("instagram", "https://www.instagram.com/p/A/", via="provided", meta={"kind": "post", "date": "2026-01-01",
           "place": "Haifa", "caption": "hi", "tagged": "mom"})], 2)
    d = await pipeline.details_event(r, None)
    assert d["items"][0] == {"kind": "profile", "url": "https://www.instagram.com/me/", "name": "Dana", "bio": "PM",
                             "followers": 5, "private": False, "image": "data:image/jpeg;base64,AA"}
    assert d["items"][1] == {"kind": "post", "url": "https://www.instagram.com/p/A/", "date": "2026-01-01",
                             "place": "Haifa", "caption": "hi", "tagged": "mom"}


async def test_details_none_for_other_sources():
    assert await pipeline.details_event(SourceResult("breaches", "done"), None) is None


async def test_portrait_photos_only_from_own_accounts(monkeypatch):
    fetched = []

    async def fake_fetch(url, client, max_bytes=0):
        fetched.append((url, max_bytes))
        return "data:image/jpeg;base64,QUJD"
    monkeypatch.setattr(pipeline, "fetch_image", fake_fetch)
    from app.evidence import EvidenceStore
    store = EvidenceStore()
    store.add([ev("instagram", "https://www.instagram.com/me/", via="provided", meta={"kind": "profile", "pic": "https://a.cdninstagram.com/pic.jpg"})]
              + [ev("instagram", f"https://www.instagram.com/p/{i}/", via="provided", meta={"kind": "post", "image": f"https://a.cdninstagram.com/{i}.jpg"}) for i in range(8)]
              + [ev("instagram", "https://www.instagram.com/p/other/", via="username", meta={"kind": "post", "image": "https://a.cdninstagram.com/other.jpg"})])
    photos = await pipeline.portrait_photos(store, None)
    assert len(photos) == 6 and fetched[0][0].endswith("pic.jpg") and fetched[0][1] >= 1_000_000
    assert all("other" not in u for u, _ in fetched)
    assert photos[0] == {"media_type": "image/jpeg", "data": "QUJD", "label": "תמונת הפרופיל שלך באינסטגרם"}


async def test_portrait_photos_passed_to_analyzer(settings, monkeypatch):
    async def fake_photos(store, client):
        return [{"media_type": "image/jpeg", "data": "QUJD", "label": "x"}]
    monkeypatch.setattr(pipeline, "portrait_photos", fake_photos)
    seen = {}

    async def an(store, images, inp, settings, **kw):
        seen.update(kw)
        yield {"type": "summary", "score": 3, "headline": "h"}
    srcs, _ = make_sources()
    await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=an))
    assert seen["photos"][0]["data"] == "QUJD"


async def test_phone_event(settings, monkeypatch):
    monkeypatch.setattr(pipeline, "HIBP_ENABLED", True)
    srcs, _ = make_sources(
        google={"result": SourceResult("google", "done", [ev("google", "https://yad2.co.il/x", via="phone", text="050-1234567")], 1)},
        email={"result": SourceResult("email", "done", [], 0, extra={"accounts": [], "sensitive_count": 0,
               "phone_partial": [{"site": "amazon", "domain": "amazon.com", "masked": "+972 ** *** **67"}]})},
        breaches={"result": SourceResult("breaches", "done", [], 0, extra={"breaches": [], "sensitive_count": 0,
                  "phone_breaches": [{"name": "Facebook", "date": "2019-08-01"}]})})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    ph = next(e for e in evs if e["type"] == "phone")
    assert [i["kind"] for i in ph["items"]] == ["exact", "partial", "breach"]


async def test_birthday_event_and_ai_evidence(settings):
    posts = [ev("instagram", "https://www.instagram.com/p/A/", via="provided", meta={"kind": "post", "date": "2024-03-12", "caption": "It's my birthday 🎂"}),
             ev("instagram", "https://www.instagram.com/p/B/", via="provided", meta={"kind": "post", "date": "2025-03-12", "caption": "Turned 30 today"})]
    srcs, _ = make_sources(instagram={"result": SourceResult("instagram", "done", posts, 2, extra={"places": [], "private": []})})
    seen = {}

    async def an(store, images, inp, settings, **kw):
        seen["texts"] = " ".join(e.text for e in store.all())
        yield {"type": "summary", "score": 5, "headline": "h"}
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=an))
    b = next(e for e in evs if e["type"] == "birthday")
    assert (b["day"], b["month"], b["year"], b["confidence"]) == (12, 3, 1995, "high")
    assert "ESTIMATED BIRTHDAY" in seen["texts"]


async def test_hibp_disabled_by_default(settings):
    srcs, calls = make_sources()
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    assert "breaches" not in calls and not any(e.get("key") == "breaches" for e in evs)


async def test_photos_stage_uses_own_profile_pictures(settings):
    srcs, calls = make_sources(instagram={"result": SourceResult("instagram", "done", [
        ev("instagram", "https://www.instagram.com/dl/", via="provided", meta={"kind": "profile", "pic": "https://a.cdninstagram.com/dl.jpg"})], 1,
        extra={"places": [], "private": []})},
        photos={"result": SourceResult("photos", "done", [], 0, extra={"matches": [{"title": "Team", "url": "https://acme.com/team", "source": "Acme", "thumbnail": ""}]})})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    assert calls["photos"][0]["urls"] == ["https://a.cdninstagram.com/dl.jpg"]
    d = next(e for e in evs if e["type"] == "details" and e["source"] == "photos")
    assert d["items"][0]["url"] == "https://acme.com/team" and d["items"][0]["source"] == "Acme"


async def test_no_photos_stage_without_own_pictures(settings):
    srcs, calls = make_sources()
    await collect(pipeline.run_scan(ScanInput(name="Dana Levi"), [], settings, sources=srcs, analyzer=fake_analyzer))
    assert "photos" not in calls


def test_filter_linkedin():
    assert pipeline.filter_linkedin(["https://il.linkedin.com/in/a", "https://www.linkedin.com/in/b", "https://evil.com/in/c", "https://www.linkedin.com/company/x"]) == ["https://il.linkedin.com/in/a"]


async def test_confirmed_linkedin_scraped(settings):
    srcs, calls = make_sources(linkedin={"result": SourceResult("linkedin", "done", [], 1, extra={
        "profile": {"url": "https://il.linkedin.com/in/a", "name": "Dana", "headline": "PM - Wix", "snippet": "s"}, "mentions": []})})
    evs = await collect(pipeline.run_scan(ScanInput(name="Dana Levi"), [], settings, sources=srcs, analyzer=fake_analyzer,
                                          confirmed=["https://il.linkedin.com/in/a"]))
    assert calls["linkedin"][0]["urls"] == ["https://il.linkedin.com/in/a"]
    d = next(e for e in evs if e["type"] == "details" and e["source"] == "linkedin")
    assert d["items"][0] == {"kind": "profile", "url": "https://il.linkedin.com/in/a", "name": "Dana", "headline": "PM - Wix", "snippet": "s"}


async def test_lens_and_mention_urls_never_scraped(settings):
    photos = SourceResult("photos", "done", [ev("photos", "https://www.facebook.com/someone.else", via="photo_match")], 1, extra={"matches": []})
    li = SourceResult("linkedin", "done", [ev("linkedin", "https://www.instagram.com/other_person/", via="mention")], 1, extra={"profile": None, "mentions": []})
    own = SourceResult("instagram", "done", [ev("instagram", "https://www.instagram.com/dl/", via="provided",
                                                meta={"kind": "profile", "pic": "https://a.cdninstagram.com/dl.jpg"})], 1,
                       extra={"places": [], "private": []})
    srcs, calls = make_sources(instagram={"result": own}, photos={"result": photos}, linkedin={"result": li})
    await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer,
                                    confirmed=["https://il.linkedin.com/in/dana"]))
    assert "linkedin" in calls and "photos" in calls  # both stages ran
    assert all("someone.else" not in u for c in calls.get("facebook", []) for u in c["urls"])
    assert all("other_person" not in u for c in calls.get("instagram", []) for u in c["urls"])


async def test_own_account_consumers_ignore_third_party_pages(monkeypatch):
    """birthday, portrait photos and phone exposure read only the user's own Instagram/Facebook evidence."""
    from app.birthday import detect_birthday
    from app.evidence import EvidenceStore
    from app.phone_checks import text_exposure
    fetched = []

    async def fake_fetch(url, client, max_bytes=0):
        fetched.append(url)
        return "data:image/jpeg;base64,QUJD"
    monkeypatch.setattr(pipeline, "fetch_image", fake_fetch)
    bday = {"kind": "post", "date": "2025-03-14", "caption": "happy birthday to me! 🎂", "pic": "https://x/p.jpg",
            "image": "https://x/i.jpg"}
    store = EvidenceStore()
    store.add([ev("photos", "https://acme.com/team", via="photo_match", text="call 050-7654321", meta=dict(bday)),
               ev("linkedin", "https://wix.com/team", via="mention", text="call 050-7654321", meta=dict(bday))])
    assert detect_birthday(store) is None and text_exposure(store, "+972501234567") == []
    assert await pipeline.portrait_photos(store, None) == [] and fetched == []
    # the user's own confirmed account still feeds all three
    store.add([ev("instagram", "https://www.instagram.com/p/me1/", via="provided", text="call 050-7654321", meta=dict(bday))])
    assert detect_birthday(store)["urls"] == ["https://www.instagram.com/p/me1/"]
    assert [i["kind"] for i in text_exposure(store, "+972501234567")] == ["own_profile"]
    assert len(await pipeline.portrait_photos(store, None)) == 1


def test_stage1_instagram_exact_wins():
    inp = ScanInput(usernames=["dl"], instagram="dana.real")
    assert pipeline.stage1_instagram(inp, ["https://www.instagram.com/picked/"]) == ["https://www.instagram.com/dana.real/"]


def test_stage1_instagram_without_exact_unchanged():
    assert pipeline.stage1_instagram(ScanInput(usernames=["dl"]), ["https://www.instagram.com/picked/"]) ==         ["https://www.instagram.com/picked/", "https://www.instagram.com/dl/"]


async def test_exact_handle_blocks_discovered_ig(settings):
    srcs, calls = make_sources(google={"result": SourceResult("google", "done", [ev("google", "https://instagram.com/other", via="phone")], 1)})
    inp = ScanInput(phone="+972501234567", instagram="dana.real")
    await collect(pipeline.run_scan(inp, ["https://www.instagram.com/picked/"], settings, sources=srcs, analyzer=fake_analyzer))
    assert [c["urls"] for c in calls["instagram"]] == [["https://www.instagram.com/dana.real/"]]


async def test_gravatar_verified_ig_feeds_stage2(settings):
    g = SourceResult("gravatar", "done", [ev("gravatar", "https://www.instagram.com/dana_gv/", via="email")], 1,
                     extra={"accounts": [{"site": "Instagram", "url": "https://www.instagram.com/dana_gv/", "certain": True}]})
    srcs, calls = make_sources(gravatar={"result": g})
    evs = await collect(pipeline.run_scan(ScanInput(name="Dana Levi"), [], settings, sources=srcs, analyzer=fake_analyzer))
    assert ["https://www.instagram.com/dana_gv/"] in [c["urls"] for c in calls["instagram"]]
    sites = [i["site"] for e in evs if e["type"] == "accounts" for i in e["items"]]
    assert "Instagram" in sites


async def test_gravatar_disabled_skips():
    import httpx
    from app.config import Settings
    from app.sources import gravatar
    async with httpx.AsyncClient() as client:
        with pytest.raises(SkipSource):
            await gravatar.run(ScanInput(name="D", email="d@example.com"), Settings(enable_gravatar=False), client)


async def test_sensitive_names_never_reach_ai(settings):
    email = SourceResult("email", "done", [], 0, extra={"accounts": [], "sensitive_count": 1,
                         "sensitive_items": [{"site": "tinder", "source": "email"}]})
    no_sens = SourceResult("accounts", "done", [], 0, extra={"accounts": [], "sensitive_count": 0})  # the default fake has 1
    seen = {}

    async def an(store, images, inp, settings, **kw):
        seen["content"] = json.dumps(build_user_content(store, images, inp, sensitive_count=kw["sensitive_count"]), ensure_ascii=False)
        yield {"type": "summary", "score": 3, "headline": "h"}
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=make_sources(email={"result": email}, accounts={"result": no_sens})[0], analyzer=an))
    acc = [e for e in evs if e["type"] == "accounts"][-1]
    assert acc["sensitive_items"] == [{"site": "tinder", "source": "email"}] and acc["sensitive_count"] == 1
    assert "tinder" not in seen["content"].lower() and "בקטגוריה רגישה" in seen["content"]


async def test_sensitive_breaches_event_and_total_count(settings, monkeypatch):
    monkeypatch.setattr(pipeline, "HIBP_ENABLED", True)
    br = SourceResult("breaches", "done", [], 0, extra={"breaches": [], "sensitive_count": 2, "sensitive_items": [
        {"site": "Ashley Madison", "source": "breaches", "date": "2015"}, {"site": "Fling", "source": "breaches", "date": "2011"}]})
    seen = {}

    async def an(store, images, inp, settings, **kw):
        seen.update(kw)
        yield {"type": "summary", "score": 3, "headline": "h"}
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=make_sources(breaches={"result": br})[0], analyzer=an))
    b = next(e for e in evs if e["type"] == "breaches")
    assert b["sensitive_count"] == 2 and [i["site"] for i in b["sensitive_items"]] == ["Ashley Madison", "Fling"]
    acc = [e for e in evs if e["type"] == "accounts"][-1]
    assert acc["sensitive_items"] == [] and seen["sensitive_count"] == 3  # 1 from fake accounts + 2 breaches


async def test_derived_ig_never_scraped(settings):
    acc = SourceResult("accounts", "done", [ev("accounts", "https://www.instagram.com/someone_else/", via="derived")], 1,
                       extra={"accounts": [], "sensitive_count": 0})
    srcs, calls = make_sources(accounts={"result": acc})
    await collect(pipeline.run_scan(ScanInput(name="Dana Levi", usernames=["dl"]), [], settings, sources=srcs,
                                    analyzer=fake_analyzer))
    assert "instagram" in calls
    assert all("someone_else" not in u for c in calls.get("instagram", []) for u in c["urls"])


def test_accounts_items_link_marks_likely_you():
    from app.evidence import EvidenceStore
    s = EvidenceStore()
    s.add([ev("instagram", "https://www.instagram.com/dl/", via="provided"),
           ev("accounts", "https://github.com/dl", via="username", meta={"likely_you": False})])
    items = pipeline.accounts_items([{"site": "GitHub", "url": "https://github.com/dl", "likely_you": False,
                                      "fields": {"links": ["https://instagram.com/dl"]}}], s)
    assert items[0]["likely_you"] is True and items[0]["badge"] is True
    assert s.get("A1").meta["likely_you"] is True


def test_accounts_items_own_link_and_weak_links_ignored():
    from app.evidence import EvidenceStore
    s = EvidenceStore()
    s.add([ev("accounts", "https://github.com/dl", via="username"),
           ev("photos", "https://other.example/page", via="photo_match")])
    items = pipeline.accounts_items([{"site": "GitHub", "url": "https://github.com/dl", "likely_you": False,
                                      "fields": {"links": "['https://github.com/dl/', 'https://other.example/page']"}}], s)
    assert items[0]["likely_you"] is False


def test_accounts_items_dedupes_by_url():
    from app.evidence import EvidenceStore
    items = pipeline.accounts_items([
        {"site": "GitHub", "url": "https://github.com/dl", "certain": False, "likely_you": False},
        {"site": "github", "url": "https://www.github.com/dl/", "certain": True},
        {"site": "Spotify", "url": "", "certain": True}, {"site": "Spotify", "url": "", "certain": True}], EvidenceStore())
    assert [(i["site"], i["certain"]) for i in items] == [("GitHub", True), ("Spotify", True)]


async def test_sensitive_items_deduped_across_holehe_and_maigret(settings):
    email = SourceResult("email", "done", [], 0, extra={"accounts": [], "sensitive_count": 1,
                         "sensitive_items": [{"site": "tinder", "source": "email"}]})
    acc = SourceResult("accounts", "done", [], 0, extra={"accounts": [], "sensitive_count": 2, "sensitive_items": [
        {"site": "Tinder", "source": "accounts"}, {"site": "Badoo", "source": "accounts"}]})
    seen = {}

    async def an(store, images, inp, settings, **kw):
        seen.update(kw)
        yield {"type": "summary", "score": 3, "headline": "h"}
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=make_sources(email={"result": email}, accounts={"result": acc})[0],
                                          analyzer=an))
    last = [e for e in evs if e["type"] == "accounts"][-1]
    assert [i["site"].lower() for i in last["sensitive_items"]] == ["tinder", "badoo"]
    assert last["sensitive_count"] == 2 and seen["sensitive_count"] == 2


async def test_account_linking_to_later_confirmed_ig_becomes_likely_you(settings):
    acc = SourceResult("accounts", "done", [ev("accounts", "https://github.com/dl", via="username", meta={"likely_you": False})], 1,
                       extra={"accounts": [{"site": "GitHub", "url": "https://github.com/dl", "certain": False, "likely_you": False,
                                            "badge": False, "fields": {"links": "['https://instagram.com/dl']"}}],
                              "sensitive_count": 0})
    ig = SourceResult("instagram", "done", [ev("instagram", "https://www.instagram.com/dl/", via="provided")], 1,
                      extra={"places": [], "private": []})
    seen = {}

    async def an(store, images, inp, settings, **kw):
        seen["content"] = " ".join(b.get("text", "") for b in build_user_content(store, images, inp))
        yield {"type": "summary", "score": 3, "headline": "h"}
    srcs, _ = make_sources(accounts={"result": acc}, instagram={"result": ig, "delay": 0.05})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=an))
    accs = [e for e in evs if e["type"] == "accounts"]
    gh = next(i for i in accs[-1]["items"] if i["site"] == "GitHub")
    assert gh["likely_you"] is True and gh["badge"] is True
    assert "likely_you" in next(l for l in seen["content"].splitlines() if l.startswith("[A1]"))


def test_accounts_items_link_only_to_confirmed_accounts():
    """A namesake cross-linking his own Maigret hits must not get them marked likely_you (D5)."""
    from app.evidence import EvidenceStore
    s = EvidenceStore()
    s.add([ev("accounts", "https://github.com/dl", via="username", meta={"likely_you": False}),
           ev("accounts", "https://gitlab.com/dl", via="username", meta={"likely_you": False})])
    gh = {"site": "GitHub", "url": "https://github.com/dl", "likely_you": False, "badge": False,
          "fields": {"links": ["https://gitlab.com/dl"]}}
    assert pipeline.accounts_items([gh], s)[0]["likely_you"] is False and s.get("A1").meta["likely_you"] is False
    s.add([ev("instagram", "https://www.instagram.com/dl/", via="provided")])
    gh["fields"]["links"].append("https://instagram.com/dl")
    assert pipeline.accounts_items([gh], s)[0]["likely_you"] is True and s.get("A1").meta["likely_you"] is True


def test_accounts_items_link_never_marks_derived():
    from app.evidence import EvidenceStore
    s = EvidenceStore()
    s.add([ev("instagram", "https://www.instagram.com/dl/", via="provided"),
           ev("accounts", "https://github.com/dana_levi", via="derived", meta={"likely_you": False, "via_username": "dana_levi"})])
    acc = {"site": "GitHub", "url": "https://github.com/dana_levi", "likely_you": False, "badge": False,
           "via_username": "dana_levi", "fields": {"links": ["https://instagram.com/dl"]}}
    assert pipeline.accounts_items([acc], s)[0]["likely_you"] is False
    assert s.get("A1").meta["likely_you"] is False


def _final(evs, key):
    return [e for e in evs if e["type"] == "source" and e["key"] == key][-1]


async def test_malformed_extra_fails_that_source_only(settings, caplog):
    caplog.set_level(logging.INFO)
    srcs, _ = make_sources(accounts={"result": SourceResult("accounts", "done", [], 0, extra={"accounts": "oops", "sensitive_count": 0})},
                           email={"result": SourceResult("email", "done", [], 0, extra={"accounts": [], "sensitive_count": "lots"})})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    for k in ("accounts", "email"):
        assert _final(evs, k) == {"type": "source", "key": k, "state": "failed", "count": 0, "note": "error"}
    assert _final(evs, "google")["state"] == "done"
    assert evs[-1] == {"type": "done"} and "oops" not in caplog.text and "lots" not in caplog.text


@pytest.mark.parametrize("res", [
    SourceResult("google", "done", extra="x"),
    SourceResult("google", "done", ["not evidence"]),
    SourceResult("google", "done", [ev("nosuch", "https://a.com")]),
    SourceResult("google", "done", [ev("google", None)]),
    SourceResult("accounts", "done", extra={"accounts": ["x"]}),
    SourceResult("accounts", "done", extra={"accounts": [{"url": 1}]}),
    SourceResult("gravatar", "done", extra={"accounts": [{"url": "u", "fields": "f"}]}),
    SourceResult("breaches", "done", extra={"sensitive_count": True}),
    SourceResult("breaches", "done", extra={"sensitive_count": "3"}),
    *[SourceResult("instagram", "done", extra={k: "x"}) for k in
      ("places", "private", "timestamps", "archive", "breaches", "sensitive_items", "matches")],
    SourceResult("phone", "done", extra={"phone": []}),
])
def test_validate_result_rejects(res):
    with pytest.raises(TypeError):
        pipeline.validate_result(res)


def test_validate_result_accepts_real_shapes():
    for r in (SourceResult("accounts", "done", [ev("accounts", "https://g.com/x", via="username")], 1,
                           extra={"accounts": [{"site": "G", "url": "https://g.com/x", "fields": {"links": []}}],
                                  "sensitive_count": 0, "sensitive_items": []}),
              SourceResult("phone", "done", extra={"phone": {"registered": []}}),
              SourceResult("google", "done")):
        pipeline.validate_result(r)


async def test_exception_text_never_in_events_or_logs(settings, caplog):  # B6 regression
    caplog.set_level(logging.INFO)
    srcs, _ = make_sources(google={"exc": RuntimeError("sk-ant-SECRET-123")})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    assert _final(evs, "google")["note"] == "error"
    assert "SECRET" not in json.dumps(evs, ensure_ascii=False) and "SECRET" not in caplog.text


class FakeClient:
    instances = []

    def __init__(self, *a, **kw):
        self.closed = False
        FakeClient.instances.append(self)

    async def aclose(self):
        await asyncio.sleep(0)
        self.closed = True


async def test_anyio_cancel_scope_cleans_up(settings, monkeypatch):
    monkeypatch.setattr(pipeline.httpx, "AsyncClient", FakeClient)
    FakeClient.instances.clear()
    seen, cancelled = {}, []

    async def slow_accounts(ctx):
        seen["tmp"] = Path(ctx["tmp_dir"])
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    srcs, _ = make_sources(accounts=slow_accounts)

    async def consume():
        async for _ in pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer):
            pass

    async with anyio.create_task_group() as tg:  # how Starlette cancels a streaming body on disconnect
        tg.start_soon(consume)
        await asyncio.sleep(0.05)
        tg.cancel_scope.cancel()
    assert not seen["tmp"].exists() and cancelled == [True] and FakeClient.instances[0].closed


async def test_cancel_wait_is_bounded(settings, monkeypatch):
    monkeypatch.setattr(pipeline, "CANCEL_WAIT_S", 0.2)
    monkeypatch.setattr(pipeline, "DEADLINE_S", 0.1)
    release = asyncio.Event()

    async def stubborn(ctx):
        while not release.is_set():
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                await release.wait()
        return SourceResult("accounts", "done")

    t = time.monotonic()
    evs = await asyncio.wait_for(collect(pipeline.run_scan(INP, [], settings, sources=make_sources(accounts=stubborn)[0],
                                                           analyzer=fake_analyzer)), 3)
    assert time.monotonic() - t < 3
    assert _final(evs, "accounts")["note"] == "timeout" and evs[-1] == {"type": "done"}
    release.set()  # let the stubborn task end so the loop closes clean
    await asyncio.sleep(0.01)


def _thursday_evenings(n=12):
    return [f"2026-01-{d:02d}T18:30:00Z" for d in (1, 8, 15, 22, 29)] * 2 + ["2026-01-05T06:00:00Z", "2026-01-12T06:00:00Z"][: n - 10]


async def test_habits_event_and_analyzer(settings):
    seen = {}
    async def an(store, images, inp, settings, **kw):
        seen.update(kw)
        yield {"type": "summary", "score": 3, "headline": "h"}
    srcs, _ = make_sources(instagram={"result": SourceResult("instagram", "done", [], 0, extra={"places": [], "private": [], "timestamps": _thursday_evenings()})})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=an))
    h = next(e for e in evs if e["type"] == "habits")
    assert h["n_posts"] == 12 and h["top_days"][0] == "Thursday"
    assert seen["habits"]["n_posts"] == 12
    types = [e["type"] for e in evs]
    assert types.index("habits") < types.index("phone") and types.count("phone") == 1


async def test_habits_combine_instagram_and_facebook(settings):
    srcs, _ = make_sources(
        instagram={"result": SourceResult("instagram", "done", [], 0, extra={"places": [], "private": [], "timestamps": _thursday_evenings()[:6]})},
        facebook={"result": SourceResult("facebook", "done", [], 0, extra={"timestamps": _thursday_evenings()[6:]})})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer, confirmed=["https://www.facebook.com/dana.levi"]))
    assert next(e for e in evs if e["type"] == "habits")["n_posts"] == 12


async def test_no_habits_under_10_posts(settings):
    seen = {}
    async def an(store, images, inp, settings, **kw):
        seen.update(kw)
        yield {"type": "summary", "score": 3, "headline": "h"}
    srcs, _ = make_sources(instagram={"result": SourceResult("instagram", "done", [], 0, extra={"places": [], "private": [], "timestamps": _thursday_evenings()[:9]})})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=an))
    assert not [e for e in evs if e["type"] == "habits"] and seen["habits"] is None


async def test_one_merged_phone_event(settings):
    phone = SourceResult("phone", "done", [ev("phone", "", via="phone")], 1, extra={"phone": {"carrier": "Partner", "line_type": "mobile", "formats": [], "sites": [{"site": "instagram", "registered": "yes", "hint": None}]}, "accounts": [{"site": "instagram", "url": "https://www.instagram.com/", "certain": True}]})
    srcs, _ = make_sources(phone={"result": phone})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    phs = [e for e in evs if e["type"] == "phone"]
    assert len(phs) == 1 and phs[0]["line"] == {"carrier": "Partner", "line_type": "mobile"} and phs[0]["items"][-1]["kind"] == "registered"
    assert any(a["site"] == "instagram" and a["certain"] for a in [e for e in evs if e["type"] == "accounts"][-1]["items"])


async def test_phone_event_without_numint_has_no_line(settings):
    srcs, _ = make_sources(phone={"exc": SkipSource("numint")})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    assert "line" not in next(e for e in evs if e["type"] == "phone")


async def test_wayback_stage_and_archive_event(settings):
    arch = {"url": "https://www.instagram.com/dl/", "count": 3, "oldest": "2013-02-08", "newest": "2024-05-05",
            "oldest_url": "https://web.archive.org/web/20130208105112/https://www.instagram.com/dl/"}
    srcs, calls = make_sources(wayback={"result": SourceResult("wayback", "done", [], 1, extra={"archive": [arch]})})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    assert calls["wayback"][0]["urls"][0] == "https://www.instagram.com/dl/"
    assert next(e for e in evs if e["type"] == "archive")["items"][0]["count"] == 3
    assert pipeline.TIMEOUTS["wayback"] == 20


async def test_no_wayback_without_candidates(settings):
    srcs, calls = make_sources()
    await collect(pipeline.run_scan(ScanInput(name="Dana Levi"), [], settings, sources=srcs, analyzer=fake_analyzer))
    assert "wayback" not in calls


# ---- Task 14: 210 s budget and early follow-ups (D2)

def test_budget_values():
    from app.sources import maigret_src
    assert pipeline.DEADLINE_S == 210 and pipeline.TOTAL_DEADLINE_S == 300 and pipeline.TIMEOUTS["accounts"] == 125
    assert maigret_src.TOP_SITES == 500 and maigret_src.ENRICH_ARGS == ["--enrich"]
    assert pipeline.FOLLOWUP_CAPS == {"instagram": 2, "facebook": 1, "photos": 2, "wayback": 5}
    assert pipeline.TIMEOUTS == {"google": 15, "email": 60, "accounts": 125, "breaches": 15, "phone": 45, "gravatar": 10,
                                 "instagram": 120, "facebook": 120, "photos": 50, "linkedin": 30, "wayback": 20,
                                 "google_account": 60}


def _ig_done(count=0):
    return SourceResult("instagram", "done", [], count, extra={"places": [], "private": []})


def _no_accounts(evidence=()):
    return SourceResult("accounts", "done", list(evidence), len(evidence), extra={"accounts": [], "sensitive_count": 0})


async def test_followup_starts_before_slow_source_ends(settings):
    loop = asyncio.get_running_loop()
    t_called, t_finished, ig_urls = {}, {}, []

    async def accounts(ctx):
        await asyncio.sleep(0.5)
        t_finished["accounts"] = loop.time()
        return _no_accounts()

    async def ig(ctx):
        ig_urls.append(ctx["urls"])
        t_called["instagram_2nd" if "instagram_1st" in t_called else "instagram_1st"] = loop.time()
        return _ig_done()
    srcs, _ = make_sources(accounts=accounts, instagram=ig, google={"result": SourceResult("google", "done", [
        ev("google", "https://www.instagram.com/dana_found/", via="phone")], 1)})
    await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    assert ig_urls == [["https://www.instagram.com/dl/"], ["https://www.instagram.com/dana_found/"]]
    assert t_called["instagram_2nd"] < t_finished["accounts"]


async def test_followup_batches_aggregate_into_one_state(settings):
    batches = []

    async def ig(ctx):
        batches.append(ctx["urls"])
        await asyncio.sleep(0.3)
        return _ig_done(1)
    srcs, _ = make_sources(
        instagram=ig,
        google={"result": SourceResult("google", "done", [ev("google", "https://www.instagram.com/a_found/", via="phone")], 1)},
        accounts={"result": _no_accounts([ev("accounts", "https://www.instagram.com/b_found/", via="username")]), "delay": 0.2})
    evs = await collect(pipeline.run_scan(ScanInput(name="Dana Levi", phone="+972501234567"), [], settings,
                                          sources=srcs, analyzer=fake_analyzer))
    assert batches == [["https://www.instagram.com/a_found/"], ["https://www.instagram.com/b_found/"]]
    ig = [e for e in evs if e["type"] == "source" and e["key"] == "instagram"]
    ig_final = [e for e in ig if e["state"] != "running"]
    assert [e["state"] for e in ig] == ["running", "done"]  # the 2nd batch started while the 1st was running
    assert ig_final[-1]["state"] == "done" and ig_final[-1]["count"] == 2


async def test_followup_sequential_batches_report_cumulative_state(settings):
    srcs, _ = make_sources(
        instagram={"result": _ig_done(1)},
        google={"result": SourceResult("google", "done", [ev("google", "https://www.instagram.com/a_found/", via="phone")], 1)},
        accounts={"result": _no_accounts([ev("accounts", "https://www.instagram.com/b_found/", via="username")]), "delay": 0.2})
    evs = await collect(pipeline.run_scan(ScanInput(name="Dana Levi", phone="+972501234567"), [], settings,
                                          sources=srcs, analyzer=fake_analyzer))
    ig = [(e["state"], e.get("count")) for e in evs if e["type"] == "source" and e["key"] == "instagram"]
    assert ig == [("running", None), ("done", 1), ("running", None), ("done", 2)]


async def test_followup_failed_and_skipped_aggregate(settings):
    runs = iter([SourceResult("instagram", "skipped", note="no key"), RuntimeError("x")])

    async def ig(ctx):
        await asyncio.sleep(0.3)
        r = next(runs)
        if isinstance(r, Exception):
            raise r
        return r
    srcs, _ = make_sources(
        instagram=ig,
        google={"result": SourceResult("google", "done", [ev("google", "https://www.instagram.com/a_found/", via="phone")], 1)},
        accounts={"result": _no_accounts([ev("accounts", "https://www.instagram.com/b_found/", via="username")]), "delay": 0.2})
    evs = await collect(pipeline.run_scan(ScanInput(name="Dana Levi", phone="+972501234567"), [], settings,
                                          sources=srcs, analyzer=fake_analyzer))
    assert _final(evs, "instagram") == {"type": "source", "key": "instagram", "state": "failed", "count": 0, "note": "error", "handles": ["a_found", "b_found"]}


async def test_caps_and_each_url_once(settings):
    srcs, calls = make_sources(
        instagram={"result": _ig_done()},
        google={"result": SourceResult("google", "done", [ev("google", "https://www.instagram.com/one/", via="phone")], 1)},
        gravatar={"result": SourceResult("gravatar", "done", [ev("gravatar", "https://www.instagram.com/two/", via="email"),
                                                              ev("gravatar", "https://instagram.com/ONE/reels", via="email")], 2),
                  "delay": 0.05},
        accounts={"result": _no_accounts([ev("accounts", "https://www.instagram.com/three/", via="username")]), "delay": 0.1})
    await collect(pipeline.run_scan(ScanInput(name="Dana Levi", phone="+972501234567", email="d@x.co"), [], settings,
                                    sources=srcs, analyzer=fake_analyzer))
    urls = [u for c in calls["instagram"] for u in c["urls"]]
    assert urls == ["https://www.instagram.com/one/", "https://www.instagram.com/two/"]
    assert len(urls) == pipeline.IG_CAP


async def test_wayback_relaunch_adds_only_new_urls(settings):
    acc = _no_accounts([ev("accounts", "https://github.com/dl", via="username", meta={"likely_you": True})])
    srcs, calls = make_sources(accounts={"result": acc, "delay": 0.1})
    await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    assert [c["urls"] for c in calls["wayback"]] == [["https://www.instagram.com/dl/"], ["https://github.com/dl"]]


async def test_photo_match_urls_never_launched_while_followups_live(settings):
    """A Lens match on someone else's Facebook/Instagram page arrives while follow-ups can still start:
    it is never launched, while a strong URL arriving later still is."""
    own = SourceResult("instagram", "done", [ev("instagram", "https://www.instagram.com/dl/", via="provided",
                                                meta={"kind": "profile", "pic": "https://a.cdninstagram.com/dl.jpg"})], 1,
                       extra={"places": [], "private": []})
    photos = SourceResult("photos", "done", [ev("photos", "https://www.facebook.com/someone.else", via="photo_match"),
                                             ev("photos", "https://www.instagram.com/other_person/", via="photo_match")],
                          2, extra={"matches": []})
    later = _no_accounts([ev("accounts", "https://www.facebook.com/dana.levi", via="username")])
    srcs, calls = make_sources(instagram={"result": own}, photos={"result": photos}, accounts={"result": later, "delay": 0.3})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    order = [(e["key"], e["state"]) for e in evs if e["type"] == "source"]
    assert order.index(("photos", "done")) < order.index(("accounts", "done"))  # photos returned while follow-ups were live
    assert [c["urls"] for c in calls["facebook"]] == [["https://www.facebook.com/dana.levi"]]
    assert [c["urls"] for c in calls["instagram"]] == [["https://www.instagram.com/dl/"]]


async def test_archive_event_accumulates_across_wayback_batches(settings):
    def arch(u):
        return {"url": u, "count": 1, "oldest": "2020-01-01", "newest": "2020-01-01", "oldest_url": f"https://web.archive.org/web/2020/{u}"}

    async def wb(ctx):
        return SourceResult("wayback", "done", [], 1, extra={"archive": [arch(u) for u in ctx["urls"]]})
    acc = _no_accounts([ev("accounts", "https://github.com/dl", via="username", meta={"likely_you": True})])
    srcs, _ = make_sources(accounts={"result": acc, "delay": 0.1}, wayback=wb)
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    archives = [e for e in evs if e["type"] == "archive"]
    assert len(archives) == 2
    assert [a["url"] for a in archives[-1]["items"]] == ["https://www.instagram.com/dl/", "https://github.com/dl"]


async def test_details_accumulate_across_instagram_batches(settings):
    async def ig(ctx):
        u = ctx["urls"][0]
        return SourceResult("instagram", "done", [ev("instagram", u, via="provided", meta={"kind": "profile", "name": u})], 1,
                            extra={"places": [], "private": []})
    srcs, _ = make_sources(instagram=ig, accounts={"result": _no_accounts(
        [ev("accounts", "https://www.instagram.com/second/", via="username")]), "delay": 0.1})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    det = [e for e in evs if e["type"] == "details" and e["source"] == "instagram"]
    assert len(det) == 2
    assert [i["url"] for i in det[-1]["items"]] == ["https://www.instagram.com/dl/", "https://www.instagram.com/second/"]


async def test_no_followup_launch_close_to_deadline(settings, monkeypatch):
    monkeypatch.setattr(pipeline.httpx, "AsyncClient", FakeClient)  # a real client takes a while to build
    monkeypatch.setattr(pipeline, "DEADLINE_S", pipeline.FOLLOWUP_MIN_LEFT_S + 0.2)
    srcs, calls = make_sources(google={"result": SourceResult("google", "done", [
        ev("google", "https://www.instagram.com/late_found/", via="phone")], 1), "delay": 0.4})
    await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    assert "wayback" in calls  # launched at the start, with enough time left
    assert [c["urls"] for c in calls["instagram"]] == [["https://www.instagram.com/dl/"]]  # the late URL is not started


async def test_wayback_gets_via_of_each_url(settings):
    """W evidence is not blindly "provided": each URL carries the via it was found by."""
    acc = SourceResult("accounts", "done", [ev("accounts", "https://github.com/dl", via="username", meta={"likely_you": True})], 1,
                       extra={"accounts": [], "sensitive_count": 0})
    srcs, calls = make_sources(accounts={"result": acc})
    await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer,
                                    confirmed=["https://www.facebook.com/fbme"]))
    via = {u: v for c in calls["wayback"] for u, v in c["via"].items()}
    assert via["https://www.facebook.com/fbme"] == "provided" and via["https://github.com/dl"] == "username"


def test_accounts_items_numint_homepage_never_confirms():
    """numint emits bare homepages (https://www.instagram.com/): a link to the site root proves nothing."""
    from app.evidence import EvidenceStore
    s = EvidenceStore()
    s.add([ev("phone", "https://www.instagram.com/", via="phone"),
           ev("accounts", "https://github.com/dl", via="username", meta={"likely_you": False})])
    items = pipeline.accounts_items([{"site": "GitHub", "url": "https://github.com/dl", "likely_you": False,
                                      "fields": {"links": ["https://instagram.com"]}}], s)
    assert items[0]["likely_you"] is False and s.get("A1").meta["likely_you"] is False


async def test_analyzer_aclose_is_shielded_and_bounded(settings, monkeypatch):
    """Closing the scan inside a cancelled anyio scope (Starlette disconnect) still closes the analyzer,
    and a stubborn analyzer close is cut off after CANCEL_WAIT_S."""
    monkeypatch.setattr(pipeline, "CANCEL_WAIT_S", 0.2)
    srcs, _ = make_sources()
    closed = {}

    async def stubborn(*a, **kw):
        try:
            yield {"type": "fact", "text": "x", "url": ""}
            yield {"type": "summary", "score": 3, "headline": "h"}
        finally:
            await asyncio.sleep(0.01)
            closed["finished"] = True
            await asyncio.sleep(30)
    gen = pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=stubborn)
    async for e in gen:
        if e["type"] == "fact":
            break
    t0 = time.monotonic()
    with anyio.CancelScope() as cs:
        cs.cancel()
        await gen.aclose()
    assert closed.get("finished") and time.monotonic() - t0 < 5


async def test_instagram_source_events_carry_handles(settings):
    srcs, _ = make_sources(
        instagram={"result": _ig_done(1)},
        google={"result": SourceResult("google", "done", [ev("google", "https://www.instagram.com/a_found/", via="phone")], 1)},
        accounts={"result": _no_accounts([ev("accounts", "https://www.instagram.com/b_found/", via="username")]), "delay": 0.2})
    evs = await collect(pipeline.run_scan(ScanInput(name="Dana Levi", phone="+972501234567"), [], settings,
                                          sources=srcs, analyzer=fake_analyzer))
    ig = [e for e in evs if e["type"] == "source" and e["key"] == "instagram"]
    assert [e["handles"] for e in ig] == [["a_found"], ["a_found"], ["a_found", "b_found"], ["a_found", "b_found"]]
    assert all("handles" not in e for e in evs if e["type"] == "source" and e["key"] != "instagram")
