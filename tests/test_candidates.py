import base64
import json

import httpx

from app import candidates
from app.config import Settings
from app.inputs import ScanInput

SERP = "https://serpapi.com/search.json"
APIFY = "https://api.apify.com/v2/acts/apify~instagram-scraper/run-sync-get-dataset-items"
PIC = "https://scontent-x.cdninstagram.com/v/pic.jpg"


def serp_handler(by_query: dict):
    def handler(request):
        q = request.url.params["q"]
        for key, rows in by_query.items():
            if key in q:
                return httpx.Response(200, json={"organic_results": rows})
        return httpx.Response(200, json={"organic_results": []})
    return handler


def ig_details(*profiles):
    return httpx.Response(200, json=list(profiles))


async def test_discover_merges_and_scores(respx_mock, settings, client):
    respx_mock.get(SERP).mock(side_effect=serp_handler({
        'site:instagram.com "Dana Levi"': [
            {"title": "Dana Levi (@dana.levi) • Instagram", "link": "https://www.instagram.com/dana.levi/"},
            {"title": "post", "link": "https://www.instagram.com/p/abc/"},
            {"title": "Other (@mj23)", "link": "https://instagram.com/mj23"}],
        'site:facebook.com "Dana Levi"': [
            {"title": "Dana Levi | Facebook", "link": "https://www.facebook.com/dana.levi.77", "thumbnail": PIC}],
    }))
    respx_mock.post(url__startswith=APIFY).mock(return_value=ig_details(
        {"username": "dana.levi", "fullName": "Dana Levi", "biography": "Tel Aviv", "followersCount": 500, "private": False, "profilePicUrl": PIC},
        {"username": "mj23", "fullName": "Michael Jordan", "biography": "Chicago", "followersCount": 9, "private": True, "profilePicUrl": ""}))
    respx_mock.get(PIC).mock(return_value=httpx.Response(200, content=b"\xff\xd8jpeg", headers={"content-type": "image/jpeg"}))
    out = await candidates.discover(ScanInput(name="Dana Levi"), settings, client)
    assert [c["handle"] for c in out] == ["dana.levi", "dana.levi.77", "mj23"]
    top = out[0]
    assert top["platform"] == "instagram" and top["name"] == "Dana Levi" and top["followers"] == 500
    assert top["image"] == "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8jpeg").decode()
    assert top["score"] > out[2]["score"] and top["reasons"]
    fb = out[1]
    assert fb["platform"] == "facebook" and fb["name"] == "Dana Levi" and fb["image"].startswith("data:image/")
    assert out[2]["private"] is True


async def test_strong_via_phone(respx_mock, settings, client):
    respx_mock.get(SERP).mock(side_effect=serp_handler({
        '"0501234567"': [{"title": "x", "link": "https://www.instagram.com/hidden.me/"}]}))
    respx_mock.post(url__startswith=APIFY).mock(return_value=ig_details())
    out = await candidates.discover(ScanInput(phone="+972501234567"), settings, client)
    assert out[0]["handle"] == "hidden.me" and any("טלפון" in r for r in out[0]["reasons"])


async def test_entered_username_shown_first_not_duplicated(respx_mock, settings, client):
    respx_mock.get(SERP).mock(side_effect=serp_handler({
        'site:instagram.com "Dana Levi"': [{"title": "x", "link": "https://www.instagram.com/DL/"},
                                           {"title": "Dana Levi (@dana.levi)", "link": "https://www.instagram.com/dana.levi/"}]}))
    respx_mock.post(url__startswith=APIFY).mock(return_value=ig_details(
        {"username": "dl", "fullName": "Dana L", "biography": "hi", "followersCount": 3, "private": False, "profilePicUrl": ""}))
    out = await candidates.discover(ScanInput(name="Dana Levi", usernames=["dl"]), settings, client)
    assert [c["handle"] for c in out] == ["dl", "dana.levi"]
    assert out[0]["entered"] is True and out[0]["name"] == "Dana L" and out[0]["url"] == "https://www.instagram.com/dl/"
    assert out[1]["entered"] is False


async def test_entered_username_not_on_instagram(respx_mock, settings, client):
    respx_mock.post(url__startswith=APIFY).mock(return_value=ig_details())
    out = await candidates.discover(ScanInput(usernames=["ghost_user"]), Settings(apify_token="a"), client)
    assert out[0]["entered"] is True and out[0]["missing"] is True


async def test_entered_username_without_any_keys(client):
    out = await candidates.discover(ScanInput(usernames=["dl"]), Settings(), client)
    assert out[0]["handle"] == "dl" and out[0]["entered"] is True and out[0]["missing"] is False


async def test_email_local_part_query(respx_mock, settings, client):
    route = respx_mock.get(SERP).mock(side_effect=serp_handler({}))
    respx_mock.post(url__startswith=APIFY).mock(return_value=ig_details())
    await candidates.discover(ScanInput(email="dana.l@x.co"), settings, client)
    qs = [c.request.url.params["q"] for c in route.calls]
    assert 'site:instagram.com "dana.l"' in qs and 'site:facebook.com "dana.l"' in qs


async def test_candidates_without_serpapi(client):
    assert await candidates.discover(ScanInput(name="Dana Levi"), Settings(), client) == []


async def test_image_rejected_host_and_size(respx_mock, client):
    assert await candidates.fetch_image("https://evil.example.com/a.jpg", client) == ""
    assert await candidates.fetch_image("http://scontent.cdninstagram.com/a.jpg", client) == ""
    big = "https://scontent.cdninstagram.com/big.jpg"
    respx_mock.get(big).mock(return_value=httpx.Response(200, content=b"x" * 400_000, headers={"content-type": "image/jpeg"}))
    assert await candidates.fetch_image(big, client) == ""
    html = "https://scontent.cdninstagram.com/page"
    respx_mock.get(html).mock(return_value=httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"}))
    assert await candidates.fetch_image(html, client) == ""


async def test_apify_failure_still_returns_candidates(respx_mock, settings, client):
    respx_mock.get(SERP).mock(side_effect=serp_handler({
        'site:instagram.com "Dana Levi"': [{"title": "Dana Levi (@dana.levi) • Instagram photos", "link": "https://www.instagram.com/dana.levi/"}]}))
    respx_mock.post(url__startswith=APIFY).mock(return_value=httpx.Response(402))
    out = await candidates.discover(ScanInput(name="Dana Levi"), settings, client)
    assert out[0]["handle"] == "dana.levi" and out[0]["name"] == "Dana Levi" and out[0]["image"] == ""


async def test_queries_and_scores_use_both_names(respx_mock, settings, client):
    route = respx_mock.get(SERP).mock(side_effect=serp_handler({
        'site:instagram.com "Dana Levi"': [{"title": "Dana Levi (@dana.levi)", "link": "https://www.instagram.com/dana.levi/"}]}))
    respx_mock.post(url__startswith=APIFY).mock(return_value=ig_details())
    out = await candidates.discover(ScanInput(name="דנה לוי", name_en="Dana Levi"), settings, client)
    qs = [c.request.url.params["q"] for c in route.calls]
    assert 'site:instagram.com "דנה לוי"' in qs and 'site:instagram.com "Dana Levi"' in qs
    assert out[0]["score"] >= 70  # English profile name scored against the English name too


async def test_linkedin_candidates(respx_mock, settings, client):
    route = respx_mock.get(SERP).mock(side_effect=serp_handler({
        'site:linkedin.com/in "Dana Levi"': [{"title": "Dana Levi - Product Manager - Wix | LinkedIn",
                                               "link": "https://il.linkedin.com/in/dana-levi-123",
                                               "snippet": "Tel Aviv · Product Manager at Wix · Education: Tel Aviv University"}]}))
    respx_mock.post(url__startswith=APIFY).mock(return_value=ig_details())
    out = await candidates.discover(ScanInput(name_en="Dana Levi"), settings, client)
    li = next(c for c in out if c["platform"] == "linkedin")
    assert li["handle"] == "dana-levi-123" and li["name"] == "Dana Levi"
    assert li["headline"] == "Product Manager - Wix" and "Tel Aviv University" in li["bio"]
    assert li["score"] >= 55
    assert any('site:linkedin.com/in "Dana Levi"' == c.request.url.params["q"] for c in route.calls)


async def test_exact_instagram_drops_lookalikes_so_li_fb_fit(respx_mock, settings, client):
    ig_rows = [{"title": f"Dana Levi (@dana.levi{i}) • Instagram", "link": f"https://www.instagram.com/dana.levi{i}/"}
               for i in range(6)]
    respx_mock.get(SERP).mock(side_effect=serp_handler({
        'site:instagram.com "Dana Levi"': ig_rows,
        'site:facebook.com "Dana Levi"': [{"title": "Dana Levi | Facebook", "link": "https://www.facebook.com/dana.levi.77"}],
        'site:linkedin.com/in "Dana Levi"': [{"title": "Dana Levi - CTO - Acme | LinkedIn", "link": "https://www.linkedin.com/in/dana-levi"}],
    }))
    apify = respx_mock.post(url__startswith=APIFY).mock(return_value=ig_details())
    out = await candidates.discover(ScanInput(name="Dana Levi", instagram="exact.handle", usernames=["typed"]), settings, client)
    assert {c["platform"] for c in out} == {"facebook", "linkedin"}
    assert not apify.called


async def test_no_exact_instagram_keeps_lookalikes(respx_mock, settings, client):
    ig_rows = [{"title": f"Dana Levi (@dana.levi{i}) • Instagram", "link": f"https://www.instagram.com/dana.levi{i}/"}
               for i in range(6)]
    respx_mock.get(SERP).mock(side_effect=serp_handler({'site:instagram.com "Dana Levi"': ig_rows}))
    apify = respx_mock.post(url__startswith=APIFY).mock(return_value=ig_details())
    out = await candidates.discover(ScanInput(name="Dana Levi"), settings, client)
    assert len(out) == 6 and all(c["platform"] == "instagram" for c in out) and apify.called
