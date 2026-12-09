import asyncio

import pytest
from app.inputs import ScanInput
from app.sources import holehe_src
from app.sources.base import SkipSource

def test_parse_holehe():
    assert holehe_src.parse_results([{"name":"spotify","domain":"spotify.com","exists":True},{"name":"x","domain":"x.com","exists":False}]) == [{"site":"spotify","domain":"spotify.com"}]

async def test_holehe_run(monkeypatch, settings, client):
    async def spotify(email, c, out): out.append({"name":"spotify","domain":"spotify.com","exists":True})
    async def tinder(email, c, out): out.append({"name":"tinder","domain":"tinder.com","exists":True})
    async def broken(email, c, out): raise RuntimeError("boom")
    monkeypatch.setattr(holehe_src, "_modules", lambda: [spotify, tinder, broken])
    r = await holehe_src.run(ScanInput(email="d@x.co"), settings, client)
    assert r.key == "email" and r.extra["accounts"] == [{"site":"spotify","url":"https://spotify.com","certain":True}]
    assert r.extra["sensitive_count"] == 1 and [e.url for e in r.evidence] == ["https://spotify.com"] and r.evidence[0].via == "email"
    assert r.extra["sensitive_items"] == [{"site": "tinder", "source": "email"}]

async def test_holehe_skip(settings, client):
    with pytest.raises(SkipSource): await holehe_src.run(ScanInput(name="Dana"), settings, client)


async def test_holehe_phone_partial(monkeypatch, settings, client):
    async def amazon(email, c, out):
        out.append({"name": "amazon", "domain": "amazon.com", "exists": True, "phoneNumber": "+972 ** *** **12"})
    async def tinder(email, c, out):
        out.append({"name": "tinder", "domain": "tinder.com", "exists": True, "phoneNumber": "+972 ** *** **99"})
    async def nophone(email, c, out):
        out.append({"name": "x", "domain": "x.com", "exists": True, "phoneNumber": None})
    monkeypatch.setattr(holehe_src, "_modules", lambda: [amazon, tinder, nophone])
    r = await holehe_src.run(ScanInput(email="d@x.co"), settings, client)
    assert r.extra["phone_partial"] == [{"site": "amazon", "domain": "amazon.com", "masked": "+972 ** *** **12"}]
    assert any("+972 ** *** **12" in e.text for e in r.evidence)


def _fn(name, module, delay=0.0):
    async def f(email, c, out):
        await asyncio.sleep(delay)
        out.append({"name": name, "domain": f"{name}.com", "exists": True})
    f.__name__ = name
    f.__module__ = module
    return f


async def test_holehe_sensitive_by_category(monkeypatch, settings, client):
    monkeypatch.setattr(holehe_src, "_modules", lambda: [_fn("x", "holehe.modules.porn.x"), _fn("medy", "holehe.modules.medical.medy"),
                                                         _fn("spotify", "holehe.modules.music.spotify")])
    r = await holehe_src.run(ScanInput(email="d@x.co"), settings, client)
    assert r.extra["sensitive_items"] == [{"site": "x", "source": "email"}, {"site": "medy", "source": "email"}]
    assert r.extra["sensitive_count"] == 2 and [a["site"] for a in r.extra["accounts"]] == ["spotify"]
    blob = " ".join(f"{e.title} {e.url} {e.text} {e.meta}" for e in r.evidence)
    assert "x.com" not in blob and "medy" not in blob and len(r.evidence) == 1


async def test_holehe_phone_leak_sensitive_by_category(monkeypatch, settings, client):
    async def x(email, c, out):
        out.append({"name": "x", "domain": "x.com", "exists": True, "phoneNumber": "+972 ** *** **12"})
    x.__module__ = "holehe.modules.porn.x"
    monkeypatch.setattr(holehe_src, "_modules", lambda: [x])
    r = await holehe_src.run(ScanInput(email="d@x.co"), settings, client)
    assert r.extra["phone_partial"] == [] and r.evidence == []


async def test_holehe_timeout_partial(monkeypatch, settings, client):
    monkeypatch.setattr(holehe_src, "TOTAL_TIMEOUT_S", 0.2)
    monkeypatch.setattr(holehe_src, "_modules", lambda: [_fn("fast", "holehe.modules.music.fast"),
                                                         _fn("slow", "holehe.modules.music.slow", delay=30)])
    r = await holehe_src.run(ScanInput(email="d@x.co"), settings, client)
    assert r.state == "done" and "חלקיות" in r.note and r.note == holehe_src.TIMEOUT_NOTE
    assert [a["site"] for a in r.extra["accounts"]] == ["fast"]


async def test_holehe_concurrency_capped(monkeypatch, settings, client):
    monkeypatch.setattr(holehe_src, "CONCURRENCY", 3)
    live, peak = [0], [0]

    def mk(i):
        async def f(email, c, out):
            live[0] += 1
            peak[0] = max(peak[0], live[0])
            await asyncio.sleep(0.01)
            live[0] -= 1
        f.__module__ = f"holehe.modules.music.m{i}"
        return f
    monkeypatch.setattr(holehe_src, "_modules", lambda: [mk(i) for i in range(10)])
    await holehe_src.run(ScanInput(email="d@x.co"), settings, client)
    assert peak[0] == 3 and holehe_src.CONCURRENCY == 3


def test_holehe_constants():
    assert holehe_src.CONCURRENCY == 20 and holehe_src.TOTAL_TIMEOUT_S == 50
    assert holehe_src.TIMEOUT_NOTE == "בדיקת המייל הופסקה מפאת זמן; מוצגות תוצאות חלקיות"


def test_real_holehe_category_tags():
    tags = {f.__name__: holehe_src._tag_for(f) for f in holehe_src._modules()}
    assert tags["redtube"] == "adult" and tags["spotify"] == ""
    assert "medical" in set(tags.values())
