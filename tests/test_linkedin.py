import httpx
import pytest

from app.config import Settings
from app.inputs import ScanInput
from app.sources import linkedin
from app.sources.base import SkipSource

SERP = "https://serpapi.com/search.json"
URL = "https://il.linkedin.com/in/dana-levi-123"


def handler(request):
    q = request.url.params["q"]
    if q == "site:linkedin.com/in/dana-levi-123":
        return httpx.Response(200, json={"organic_results": [
            {"title": "Dana Levi - Product Manager - Wix | LinkedIn", "link": URL,
             "snippet": "Experience: Wix, Fiverr · Education: Tel Aviv University · Tel Aviv"}]})
    if q == '"dana-levi-123"':
        return httpx.Response(200, json={"organic_results": [
            {"title": "Our team - Wix", "link": "https://wix.com/team", "snippet": "Dana Levi, PM"}]})
    if q == 'site:linkedin.com "Dana Levi"':
        return httpx.Response(200, json={"organic_results": [
            {"title": "Dana Levi on LinkedIn: excited to start at Wix", "link": "https://www.linkedin.com/posts/dana_abc", "snippet": "..."}]})
    return httpx.Response(200, json={"organic_results": []})


async def test_linkedin_collects_profile_and_mentions(respx_mock, settings, client):
    route = respx_mock.get(SERP).mock(side_effect=handler)
    r = await linkedin.run([URL], ScanInput(name_en="Dana Levi"), settings, client)
    assert r.key == "linkedin" and r.state == "done" and len(route.calls) == 3
    assert r.extra["profile"] == {"url": URL, "name": "Dana Levi", "headline": "Product Manager - Wix",
                                  "snippet": "Experience: Wix, Fiverr · Education: Tel Aviv University · Tel Aviv"}
    assert [m["url"] for m in r.extra["mentions"]] == ["https://wix.com/team", "https://www.linkedin.com/posts/dana_abc"]
    assert all(e.source == "linkedin" for e in r.evidence) and r.count == 3
    assert [(e.url, e.via) for e in r.evidence] == [(URL, "provided"), ("https://wix.com/team", "mention"),
                                                    ("https://www.linkedin.com/posts/dana_abc", "mention")]


async def test_linkedin_skip(client):
    with pytest.raises(SkipSource):
        await linkedin.run([URL], ScanInput(), Settings(), client)
    with pytest.raises(SkipSource):
        await linkedin.run([], ScanInput(), Settings(serpapi_api_key="k"), client)
