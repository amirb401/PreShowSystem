import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import Settings


@pytest.fixture
def client(monkeypatch):
    s = Settings(token_secret="s" * 32, test_mode_code="pw", access_codes={"pw": "owner"}, anthropic_api_key="k", allow_server_keys=True)
    monkeypatch.setattr(main, "get_settings", lambda: s)
    seen = {}

    async def fake_scan(inp, images, settings, **kw):
        seen["inp"], seen["images"], seen["confirmed"] = inp, images, kw.get("confirmed")
        yield {"type": "status", "text": "x"}
        yield {"type": "done"}
    monkeypatch.setattr(main, "run_scan", fake_scan)
    c = TestClient(main.app)
    c.seen = seen
    return c


OK = {"name": "Dana Levi", "phone": "050-1234567", "email": "d@x.co", "usernames": "@dl", "consent": True, "test_code": "pw"}


def token(client):
    return client.post("/api/start", json=OK).json()["token"]


def test_start_wrong_code(client):
    assert client.post("/api/start", json={**OK, "test_code": "no"}).status_code == 401


def test_start_bad_input(client):
    r = client.post("/api/start", json={**OK, "consent": False})
    assert r.status_code == 400 and r.json()["error"]


def test_start_not_configured(client, monkeypatch):
    monkeypatch.setattr(main, "get_settings", lambda: Settings())
    assert client.post("/api/start", json=OK).status_code == 500


def test_start_ok_then_analyze_streams(client):
    r = client.post("/api/analyze", json={"images": []}, headers={"authorization": f"Bearer {token(client)}"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-ndjson")
    assert [json.loads(l)["type"] for l in r.text.splitlines()] == ["status", "done"]
    inp = client.seen["inp"]
    assert inp.phone == "+972501234567" and inp.usernames == ["dl"] and inp.email == "d@x.co"


def test_analyze_no_token(client):
    assert client.post("/api/analyze", json={"images": []}).status_code == 401


def test_too_many_images(client):
    imgs = [{"media_type": "image/jpeg", "data": "AA"}] * 9
    r = client.post("/api/analyze", json={"images": imgs}, headers={"authorization": f"Bearer {token(client)}"})
    assert r.status_code == 400


def test_bad_image_type(client):
    r = client.post("/api/analyze", json={"images": [{"media_type": "image/gif", "data": "AA"}]},
                    headers={"authorization": f"Bearer {token(client)}"})
    assert r.status_code == 400


def test_images_too_big(client):
    r = client.post("/api/analyze", json={"images": [{"media_type": "image/jpeg", "data": "A" * 9_000_001}]},
                    headers={"authorization": f"Bearer {token(client)}"})
    assert r.status_code == 413


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "מה" in r.text and r.headers["x-frame-options"] == "DENY"


def test_http_libraries_do_not_log_urls():
    import logging
    # httpx logs full request URLs (which contain emails/usernames) at INFO
    for name in ("httpx", "httpcore", "anthropic"):
        assert logging.getLogger(name).level >= logging.WARNING  # set explicitly, not inherited


def test_no_base_http_middleware():
    # BaseHTTPMiddleware hides client disconnects from streaming responses, so scans never get cancelled.
    from starlette.middleware.base import BaseHTTPMiddleware
    assert not any(m.cls is BaseHTTPMiddleware for m in main.app.user_middleware)


def test_candidates_route(client, monkeypatch):
    async def fake_discover(inp, settings, http):
        return [{"platform": "instagram", "handle": "dana.levi", "score": 80}]
    monkeypatch.setattr(main, "discover", fake_discover)
    r = client.post("/api/candidates", headers={"authorization": f"Bearer {token(client)}"})
    assert r.status_code == 200 and r.json()["candidates"][0]["handle"] == "dana.levi"


def test_candidates_requires_token(client):
    assert client.post("/api/candidates").status_code == 401


def test_analyze_passes_confirmed(client):
    r = client.post("/api/analyze", json={"images": [], "confirmed": ["https://www.instagram.com/dana.levi/"]},
                    headers={"authorization": f"Bearer {token(client)}"})
    assert r.status_code == 200 and client.seen["confirmed"] == ["https://www.instagram.com/dana.levi/"]


def test_large_body_rejected(client):
    r = client.post("/api/analyze", content=b"x", headers={"content-length": str(main.MAX_BODY_BYTES + 1)})
    assert r.status_code == 413 and r.headers["cache-control"] == "no-store" and r.headers["x-frame-options"] == "DENY"


def test_garbage_content_length_rejected(client):
    assert client.post("/api/login", content=b"x", headers={"content-length": "abc"}).status_code == 413


def test_normal_body_passes(client): assert client.post("/api/login", json={"code": "pw"}).status_code == 200


def test_google_genai_logger_quiet(): assert logging.getLogger("google_genai").level == logging.WARNING


def test_requirements_split():
    run = Path("requirements.txt").read_text(); dev = Path("requirements-dev.txt").read_text()
    assert "pytest" not in run and "anyio==4.16.0" in run and "tzdata==2026.6" in run and "-r requirements.txt" in dev


def test_instagram_handle_survives_token_into_scan(client):
    tok = client.post("/api/start", json={**OK, "instagram": "@Dana.Real"}).json()["token"]
    r = client.post("/api/analyze", json={"images": []}, headers={"authorization": f"Bearer {tok}"})
    assert r.status_code == 200 and client.seen["inp"].instagram == "Dana.Real"


def test_body_guard_is_the_only_size_limit():
    assert not hasattr(main, "MAX_TOTAL_BASE64") and main.MAX_BODY_BYTES == 2_000_000


def test_start_returns_accepted_instagram_handle(client):
    assert client.post("/api/start", json={**OK, "instagram": "@Dana.Real"}).json()["instagram"] == "Dana.Real"
    assert client.post("/api/start", json=OK).json()["instagram"] == ""
    r = client.post("/api/start", json={**OK, "instagram": "https://www.instagram.com/p/ABC123/"})
    assert r.status_code == 400 and r.json()["error"] == "שם המשתמש באינסטגרם לא תקין"
