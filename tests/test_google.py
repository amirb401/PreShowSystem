import json, httpx, pytest
from app.config import Settings
from app.inputs import ScanInput
from app.sources import google
from app.sources.base import SkipSource

FIX = json.load(open("tests/fixtures/serpapi.json"))

def test_build_queries(full_input):
    assert google.build_queries(full_input) == [('"Dana Levi"', "name"), ('"0501234567" OR "050-1234567"', "phone"), ('"d@x.co"', "email"), ('"dl"', "username")]

async def test_google_parses(respx_mock, settings, client):
    respx_mock.get("https://serpapi.com/search.json").mock(return_value=httpx.Response(200, json=FIX))
    r = await google.run(ScanInput(phone="+972501234567"), settings, client)
    assert r.key == "google" and r.state == "done"
    assert [e.url for e in r.evidence] == ["https://www.instagram.com/danalevi/", "https://example.com/a"]
    assert all(e.via == "phone" and e.source == "google" for e in r.evidence)
    assert len(r.evidence[1].text) <= 400 and r.count == 2

async def test_google_one_query_fails(respx_mock, settings, client):
    respx_mock.get("https://serpapi.com/search.json").mock(side_effect=[httpx.Response(200, json=FIX), httpx.Response(500)])
    r = await google.run(ScanInput(name="Dana Levi", phone="+972501234567"), settings, client)
    assert r.state == "done" and r.count == 2

async def test_google_skips_without_key(client):
    with pytest.raises(SkipSource):
        await google.run(ScanInput(name="Dana Levi"), Settings(), client)


async def test_google_drops_sensitive_domains(respx_mock, settings, client):
    rows = {"organic_results": [{"title": "a", "link": "https://tinder.com/@dana", "snippet": "x"},
                                {"title": "b", "link": "https://www.okcupid.com/profile/dana", "snippet": "x"},
                                {"title": "c", "link": "https://example.com/dana", "snippet": "x"}]}
    respx_mock.get("https://serpapi.com/search.json").mock(return_value=httpx.Response(200, json=rows))
    r = await google.run(ScanInput(name="Dana Levi"), settings, client)
    assert [e.url for e in r.evidence] == ["https://example.com/dana"]


def test_build_queries_both_names():
    q = google.build_queries(ScanInput(name="דנה לוי", name_en="Dana Levi"))
    assert q == [('"דנה לוי"', "name"), ('"Dana Levi"', "name")]
