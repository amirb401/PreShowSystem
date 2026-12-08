import httpx
import pytest

from app.config import Settings
from app.sources import lens
from app.sources.base import SkipSource

SERP = "https://serpapi.com/search.json"
PIC = "https://a.cdninstagram.com/me.jpg"


def matches(*rows):
    return httpx.Response(200, json={"exact_matches": [
        {"title": t, "link": l, "source": s, "thumbnail": "https://serpapi.com/i/x"} for t, l, s in rows]})


async def test_lens_finds_other_sites(respx_mock, settings, client):
    route = respx_mock.get(SERP).mock(return_value=matches(
        ("Dana Levi - Team", "https://acme.com/team", "Acme"),
        ("me on insta", "https://www.instagram.com/me/", "Instagram"),     # the account itself: not news
        ("x", "https://scontent.cdninstagram.com/x.jpg", "Instagram CDN"),
        ("dating", "https://tinder.com/@dana", "Tinder"),                   # sensitive: never shown
        ("Dana Levi - Team", "https://acme.com/team", "Acme")))             # duplicate
    r = await lens.run([PIC], settings, client)
    assert r.key == "photos" and r.state == "done"
    assert r.extra["matches"] == [{"title": "Dana Levi - Team", "url": "https://acme.com/team", "source": "Acme",
                                   "thumbnail": "https://serpapi.com/i/x"}]
    assert r.evidence[0].source == "photos" and r.evidence[0].via == "photo_match" and "Acme" in r.evidence[0].text
    p = route.calls[0].request.url.params
    assert p["engine"] == "google_lens" and p["type"] == "exact_matches" and p["url"] == PIC


async def test_lens_caps_photos_and_results(respx_mock, settings, client):
    route = respx_mock.get(SERP).mock(return_value=matches(*[(f"t{i}", f"https://s{i}.com/p", f"S{i}") for i in range(40)]))
    r = await lens.run([PIC, PIC + "2", PIC + "3"], settings, client)
    assert len(route.calls) == 2 and len(r.extra["matches"]) == 30
    assert len(r.evidence) == 30 and all(e.via == "photo_match" for e in r.evidence)  # third-party pages: never scraped


async def test_lens_skip(client):
    with pytest.raises(SkipSource):
        await lens.run([PIC], Settings(), client)
    with pytest.raises(SkipSource):
        await lens.run([], Settings(serpapi_api_key="k"), client)
