import json, httpx, pytest
from app.config import Settings
from app.inputs import ScanInput
from app.sources import hibp
from app.sources.base import SkipSource

URL = "https://haveibeenpwned.com/api/v3/breachedaccount/d%40x.co"

async def test_hibp_404_is_zero(respx_mock, settings, client):
    respx_mock.get(url__startswith="https://haveibeenpwned.com/").mock(return_value=httpx.Response(404))
    r = await hibp.run(ScanInput(email="d@x.co"), settings, client)
    assert r.state == "done" and r.count == 0 and r.extra["breaches"] == []

async def test_hibp_hides_sensitive(respx_mock, settings, client):
    route = respx_mock.get(url__startswith="https://haveibeenpwned.com/").mock(return_value=httpx.Response(200, json=json.load(open("tests/fixtures/hibp.json"))))
    r = await hibp.run(ScanInput(email="d@x.co"), settings, client)
    assert [b["name"] for b in r.extra["breaches"]] == ["Adobe"] and r.extra["sensitive_count"] == 1
    assert route.calls[0].request.headers["hibp-api-key"] == "hibp"
    assert r.count == 2 and all(e.via == "email" for e in r.evidence)
    assert all("Ashley" not in e.title for e in r.evidence)

async def test_hibp_skip(client):
    with pytest.raises(SkipSource): await hibp.run(ScanInput(email="d@x.co"), Settings(), client)
    with pytest.raises(SkipSource): await hibp.run(ScanInput(name="Dana"), Settings(hibp_api_key="k"), client)


async def test_hibp_phone_breaches(respx_mock, settings, client):
    data = json.load(open("tests/fixtures/hibp.json"))
    data.append({"Name": "Facebook", "Title": "Facebook", "Domain": "facebook.com", "BreachDate": "2019-08-01",
                 "DataClasses": ["Phone numbers", "Names"], "IsSensitive": False})
    respx_mock.get(url__startswith="https://haveibeenpwned.com/").mock(return_value=httpx.Response(200, json=data))
    r = await hibp.run(ScanInput(email="d@x.co"), settings, client)
    assert r.extra["phone_breaches"] == [{"name": "Facebook", "date": "2019-08-01"}]


async def test_hibp_sensitive_not_in_evidence(respx_mock, settings, client):
    respx_mock.get(url__startswith="https://haveibeenpwned.com/").mock(return_value=httpx.Response(200, json=json.load(open("tests/fixtures/hibp.json"))))
    r = await hibp.run(ScanInput(email="d@x.co"), settings, client)
    assert [e.title for e in r.evidence] == ["Adobe"] and not any(e.meta.get("sensitive") for e in r.evidence)
    assert r.extra["sensitive_items"] == [{"site": "Ashley Madison", "source": "breaches", "date": "2015"}]
    assert r.extra["sensitive_count"] == 1
