import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.sources import wayback
from app.sources.base import SkipSource
from app.sources.wayback import parse_cdx

ROWS = json.loads((Path(__file__).parent / "fixtures" / "wayback_cdx.json").read_text())
CDX = "https://web.archive.org/cdx/search/cdx"
U1, U2 = "https://github.com/x", "https://example.com/y"


def test_parse_cdx():
    assert parse_cdx(ROWS) == {
        "url": "http://github.com:80/x", "count": 3, "oldest": "2013-02-08", "newest": "2024-05-05",
        "oldest_url": "https://web.archive.org/web/20130208105112/http://github.com:80/x",
    }


def test_parse_cdx_empty():
    assert parse_cdx([["timestamp", "original", "statuscode"]]) is None and parse_cdx([]) is None


async def test_wayback_one_url_fails_others_kept(respx_mock):
    def answer(request):
        if request.url.params["url"] == U1:
            return httpx.Response(200, json=ROWS)
        return httpx.Response(503)

    route = respx_mock.get(CDX).mock(side_effect=answer)
    async with httpx.AsyncClient() as client:
        r = await wayback.run([U1, U2], Settings(), client, via={U1: "provided", U2: "provided"})
    assert r.key == "wayback" and r.state == "done" and len(r.extra["archive"]) == 1
    assert r.count == 1
    e = r.evidence[0]
    assert e.source == "wayback" and e.via == "provided" and e.url.startswith("https://web.archive.org/web/2013")
    q = route.calls[0].request.url.params
    assert q["output"] == "json" and q["fl"] == "timestamp,original,statuscode"
    assert q["filter"] == "statuscode:200" and q["collapse"] == "timestamp:6"


async def test_wayback_no_snapshots_is_zero(respx_mock):
    respx_mock.get(CDX).respond(json=[])
    async with httpx.AsyncClient() as client:
        r = await wayback.run([U1], Settings(), client)
    assert r.state == "done" and r.count == 0 and r.extra["archive"] == []


async def test_wayback_all_fail_raises(respx_mock):
    respx_mock.get(CDX).respond(503)
    async with httpx.AsyncClient() as client:
        with pytest.raises(httpx.HTTPStatusError):
            await wayback.run([U1, U2], Settings(), client)


async def test_wayback_skips():
    async with httpx.AsyncClient() as client:
        with pytest.raises(SkipSource):
            await wayback.run([], Settings(), client)
        with pytest.raises(SkipSource):
            await wayback.run([U1], Settings(enable_wayback=False), client)


async def test_wayback_hung_url_keeps_others(respx_mock, monkeypatch):
    monkeypatch.setattr(wayback, "URL_TIMEOUT", 0.2)
    monkeypatch.setattr(wayback, "TOTAL_TIMEOUT", 1.0)

    async def answer(request):
        if request.url.params["url"] == U1:
            return httpx.Response(200, json=ROWS)
        await asyncio.sleep(5)
        return httpx.Response(200, json=ROWS)

    respx_mock.get(CDX).mock(side_effect=answer)
    async with httpx.AsyncClient() as client:
        r = await wayback.run([U1, U2], Settings(), client)
    assert r.state == "done" and len(r.extra["archive"]) == 1


async def test_wayback_all_hung_raises(respx_mock, monkeypatch):
    monkeypatch.setattr(wayback, "URL_TIMEOUT", 0.1)

    async def answer(request):
        await asyncio.sleep(5)

    respx_mock.get(CDX).mock(side_effect=answer)
    async with httpx.AsyncClient() as client:
        with pytest.raises(TimeoutError):
            await wayback.run([U1], Settings(), client)


async def test_wayback_dedupes_urls(respx_mock):
    route = respx_mock.get(CDX).respond(json=ROWS)
    async with httpx.AsyncClient() as client:
        await wayback.run([U1, U1], Settings(), client)
    assert route.call_count == 1


async def test_wayback_cancel_cancels_child_fetches(monkeypatch):
    started, cancelled = [], []

    async def hang(client, url):
        started.append(url)
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.append(url)
            raise

    monkeypatch.setattr(wayback, "_fetch", hang)
    t = asyncio.create_task(wayback.run([U1, U2], Settings(), None))
    while len(started) < 2:
        await asyncio.sleep(0.01)
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert sorted(cancelled) == sorted([U1, U2])


async def test_wayback_evidence_takes_lookup_via(respx_mock):
    def answer(request):
        u = request.url.params["url"]
        rows = [["timestamp", "original", "statuscode"], ["20130208105112", u, "200"]]
        return httpx.Response(200, json=rows)

    respx_mock.get(CDX).mock(side_effect=answer)
    async with httpx.AsyncClient() as client:
        r = await wayback.run([U1, U2], Settings(), client, via={U1: "provided", U2: "username"})
    got = {e.title: e.via for e in r.evidence}
    assert got == {U1: "provided", U2: "username"}


async def test_wayback_default_via_is_not_provided(respx_mock):
    respx_mock.get(CDX).mock(return_value=httpx.Response(200, json=ROWS))
    async with httpx.AsyncClient() as client:
        r = await wayback.run([U1], Settings(), client)
    assert r.evidence[0].via == "username"
