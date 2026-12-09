import json, httpx
from app.sources import facebook

ACTOR = "https://api.apify.com/v2/acts/apify~facebook-posts-scraper/run-sync-get-dataset-items"

async def test_facebook_posts(respx_mock, settings, client):
    respx_mock.post(url__startswith=ACTOR).mock(return_value=httpx.Response(200, json=json.load(open("tests/fixtures/fb_posts.json"))))
    r = await facebook.run(["https://www.facebook.com/dana.levi"], settings, client)
    assert r.count == 1 and r.evidence[0].url == "https://www.facebook.com/dana.levi/posts/1" and "birthday" in r.evidence[0].text

async def test_facebook_empty_is_not_public(respx_mock, settings, client):
    respx_mock.post(url__startswith=ACTOR).mock(return_value=httpx.Response(200, json=[]))
    r = await facebook.run(["https://facebook.com/me"], settings, client)
    assert r.state == "done" and r.count == 0 and r.note

async def test_facebook_error_is_not_public(respx_mock, settings, client):
    respx_mock.post(url__startswith=ACTOR).mock(return_value=httpx.Response(400, json={"error": "x"}))
    r = await facebook.run(["https://facebook.com/me"], settings, client)
    assert r.state == "done" and r.count == 0


async def test_facebook_meta_text(respx_mock, settings, client):
    respx_mock.post(url__startswith=ACTOR).mock(return_value=httpx.Response(200, json=json.load(open("tests/fixtures/fb_posts.json"))))
    r = await facebook.run(["https://www.facebook.com/dana.levi"], settings, client)
    assert r.evidence[0].meta["text"] == "Happy birthday mom!" and r.evidence[0].meta["date"] == "2026-03-01"


async def test_facebook_timestamps(respx_mock, settings, client):
    respx_mock.post(url__startswith=ACTOR).mock(return_value=httpx.Response(200, json=json.load(open("tests/fixtures/fb_posts.json"))))
    r = await facebook.run(["https://www.facebook.com/dana.levi"], settings, client)
    assert r.extra["timestamps"] == ["2026-03-01T12:00:00.000Z"] and r.evidence[0].meta["timestamp"] == "2026-03-01T12:00:00.000Z"
