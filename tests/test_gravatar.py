import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.inputs import ScanInput
from app.sources import gravatar
from app.sources.base import SkipSource
from app.sources.gravatar import email_hash

FIX = json.loads((Path(__file__).parent / "fixtures" / "gravatar.json").read_text())
EMAIL = "dana@example.com"
URL = "https://api.gravatar.com/v3/profiles/" + email_hash(EMAIL)


def inp(email=EMAIL):
    return ScanInput(name="Dana Levi", phone=None, email=email, usernames=[])


def test_email_hash():
    assert email_hash(" Beau@Automattic.com ") == "27205e5c51cb03f862138b22bcb5dc20f94a342e744ff6df1b8dc8af3c865109"


async def test_gravatar_profile_and_accounts(respx_mock):
    route = respx_mock.get(URL).respond(json=FIX)
    async with httpx.AsyncClient() as client:
        r = await gravatar.run(inp(), Settings(), client)
    assert r.key == "gravatar" and r.state == "done"
    assert r.count == 3 and {e.via for e in r.evidence[1:]} == {"email"}
    assert len(r.extra["accounts"]) == 2
    assert r.extra["accounts"][0] == {"site": "GitHub", "url": "https://github.com/danalevi", "certain": True}
    p = r.evidence[0]
    assert p.source == "gravatar" and p.url == "https://gravatar.com/danalevi"
    assert "Dana Levi" in p.text and "Tel Aviv" in p.text and "Example Ltd" in p.text
    assert p.meta["avatar_url"] == "https://0.gravatar.com/avatar/x"
    assert r.evidence[1].title == "GitHub" and r.evidence[1].url == "https://github.com/danalevi"
    assert "authorization" not in route.calls[0].request.headers


async def test_gravatar_404_is_zero(respx_mock):
    respx_mock.get(URL).respond(404)
    async with httpx.AsyncClient() as client:
        r = await gravatar.run(inp(), Settings(), client)
    assert r.state == "done" and r.count == 0 and r.extra["accounts"] == []


async def test_gravatar_500_raises(respx_mock):
    respx_mock.get(URL).respond(500)
    async with httpx.AsyncClient() as client:
        with pytest.raises(httpx.HTTPStatusError):
            await gravatar.run(inp(), Settings(), client)


async def test_gravatar_skips():
    async with httpx.AsyncClient() as client:
        with pytest.raises(SkipSource):
            await gravatar.run(inp(email=None), Settings(), client)
        with pytest.raises(SkipSource):
            await gravatar.run(inp(), Settings(enable_gravatar=False), client)


async def test_gravatar_profile_url_fallback(respx_mock):
    respx_mock.get(URL).respond(json={"display_name": "Dana Levi"})
    async with httpx.AsyncClient() as client:
        r = await gravatar.run(inp(), Settings(), client)
    assert r.evidence[0].url == "https://gravatar.com/" + email_hash(EMAIL)


def test_prompt_legend_v():
    from app.prompt import SYSTEM_PROMPT
    assert "V = " in SYSTEM_PROMPT


def test_frontend_label():
    html = Path("static/index.html").read_text(encoding="utf-8")
    assert 'gravatar: "Gravatar"' in html and html.count("innerHTML") == 0


async def test_gravatar_skip_note_says_mail():
    async with httpx.AsyncClient() as client:
        with pytest.raises(SkipSource, match="^לא הוזן מייל$"):
            await gravatar.run(inp(email=None), Settings(), client)
