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
