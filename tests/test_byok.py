import base64
import json

import pytest
from fastapi.testclient import TestClient

from app import config, main
from app.config import Settings, request_settings


def test_access_codes_parse(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text("ACCESS_CODES= amir:1234 , dana:abcd ,bad, :x\nTEST_MODE_CODE=old\n", encoding="utf-8")
    monkeypatch.setattr(config, "_env_path", lambda: str(env))
    monkeypatch.delenv("ALLOW_SERVER_KEYS", raising=False)
    config.get_settings.cache_clear()
    s = config.get_settings()
    config.get_settings.cache_clear()
    assert s.access_codes == {"1234": "amir", "abcd": "dana", "old": "owner"} and s.allow_server_keys is False


def test_request_settings_user_keys_only_when_server_keys_disallowed():
    base = Settings(token_secret="t", gemini_api_key="SERVER", serpapi_api_key="SERVER", allow_server_keys=False)
    s = request_settings(base, {"ai_provider": "gemini", "gemini_api_key": " user-g ", "apify_token": "user-a", "junk": "x"})
    assert s.gemini_api_key == "user-g" and s.apify_token == "user-a" and s.serpapi_api_key == "" and s.ai_provider == "gemini"
    assert s.token_secret == "t"


def test_request_settings_server_keys_as_fallback_when_allowed():
    base = Settings(serpapi_api_key="SERVER", gemini_api_key="SERVER", allow_server_keys=True)
    s = request_settings(base, {"gemini_api_key": "user-g"})
    assert s.gemini_api_key == "user-g" and s.serpapi_api_key == "SERVER"


def test_request_settings_rejects_bad_values():
    s = request_settings(Settings(), {"gemini_api_key": "x" * 500, "ai_provider": "openai", "apify_token": 42})
    assert s.gemini_api_key == "" and s.ai_provider == "anthropic" and s.apify_token == ""


@pytest.fixture
def client(monkeypatch):
    s = Settings(token_secret="s" * 32, access_codes={"1234": "amir", "abcd": "dana"}, allow_server_keys=False)
    monkeypatch.setattr(main, "get_settings", lambda: s)
    seen = {}

    async def fake_scan(inp, images, settings, **kw):
        seen["settings"] = settings
        yield {"type": "done"}

    async def fake_discover(inp, settings, http):
        seen["cand_settings"] = settings
        return []
    monkeypatch.setattr(main, "run_scan", fake_scan)
    monkeypatch.setattr(main, "discover", fake_discover)
    c = TestClient(main.app)
    c.seen = seen
    return c


BODY = {"name": "Dana Levi", "consent": True}


def test_start_with_personal_access_code(client):
    assert client.post("/api/start", json={**BODY, "test_code": "nope"}).status_code == 401
    r = client.post("/api/start", json={**BODY, "test_code": "abcd"})
    assert r.status_code == 200 and r.json()["ok"]


def test_keys_from_body_reach_scan_and_candidates(client):
    tok = client.post("/api/start", json={**BODY, "test_code": "1234"}).json()["token"]
    keys = {"ai_provider": "gemini", "gemini_api_key": "user-g", "serpapi_api_key": "user-s"}
    h = {"authorization": f"Bearer {tok}"}
    client.post("/api/candidates", json={"keys": keys}, headers=h)
    client.post("/api/analyze", json={"images": [], "keys": keys}, headers=h)
    assert client.seen["cand_settings"].serpapi_api_key == "user-s"
    assert client.seen["settings"].gemini_api_key == "user-g" and client.seen["settings"].ai_provider == "gemini"


def test_keys_never_in_token(client):
    tok = client.post("/api/start", json={**BODY, "test_code": "1234", "keys": {"gemini_api_key": "SECRETKEY"}}).json()["token"]
    body = tok.split(".")[0]
    assert "SECRETKEY" not in base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode()


def test_no_codes_configured(monkeypatch):
    monkeypatch.setattr(main, "get_settings", lambda: Settings(token_secret="s" * 32))
    assert TestClient(main.app).post("/api/start", json={**BODY, "test_code": "x"}).status_code == 500


def test_login_ok_and_wrong(client):
    r = client.post("/api/login", json={"code": "abcd"})
    assert r.status_code == 200 and r.json() == {"ok": True, "name": "dana"}
    assert client.post("/api/login", json={"code": "nope"}).status_code == 401


def test_login_rate_limited_after_10_failures(client):
    main.FAILED.clear()
    for _ in range(10):
        assert client.post("/api/login", json={"code": "bad"}).status_code == 401
    assert client.post("/api/login", json={"code": "abcd"}).status_code == 429  # even a correct code waits
    assert client.post("/api/start", json={**BODY, "test_code": "1234"}).status_code == 429
    main.FAILED.clear()
    assert client.post("/api/login", json={"code": "abcd"}).status_code == 200


def test_rate_limit_uses_forwarded_ip(client):
    main.FAILED.clear()
    for _ in range(10):
        client.post("/api/login", json={"code": "bad"}, headers={"x-forwarded-for": "1.1.1.1, 10.0.0.1"})
    assert client.post("/api/login", json={"code": "abcd"}, headers={"x-forwarded-for": "2.2.2.2"}).status_code == 200
    main.FAILED.clear()
