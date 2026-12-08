import pytest

from app import analyze, config
from app.config import Settings, request_settings


def write_env(tmp_path, text) -> str:
    p = tmp_path / ".env"
    p.write_text(text, encoding="utf-8")
    return str(p)


def load(monkeypatch, path):
    monkeypatch.setattr(config, "_env_path", lambda: path)
    config.get_settings.cache_clear()
    s = config.get_settings()
    config.get_settings.cache_clear()
    return s


def test_shell_env_ignored_when_dotenv_exists(monkeypatch, tmp_path):
    p = write_env(tmp_path, "AI_PROVIDER=anthropic\nANTHROPIC_API_KEY=file-key\n")
    for k, v in {"ANTHROPIC_BASE_URL": "https://work-proxy", "ANTHROPIC_MODEL": "work-model",
                 "GEMINI_API_KEY": "work-gem", "AI_PROVIDER": "gemini"}.items():
        monkeypatch.setenv(k, v)
    s = load(monkeypatch, p)
    assert (s.ai_provider, s.anthropic_api_key, s.anthropic_model) == ("anthropic", "file-key", "claude-sonnet-5-5")
    assert s.anthropic_base_url == "https://api.anthropic.com" and s.gemini_api_key == ""


def test_env_used_when_no_dotenv(monkeypatch):  # Render
    monkeypatch.setenv("AI_PROVIDER", "Gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    s = load(monkeypatch, "")
    assert s.ai_provider == "gemini" and s.gemini_api_key == "g" and s.gemini_model == "gemini-3.5-flash"


def test_dotenv_overrides_non_ai_shell_vars(monkeypatch, tmp_path):
    p = write_env(tmp_path, "TOKEN_SECRET=fromfile\n")
    monkeypatch.setenv("TOKEN_SECRET", "fromshell")
    assert load(monkeypatch, p).token_secret == "fromfile"


def test_dotenv_can_set_base_urls(monkeypatch, tmp_path):
    p = write_env(tmp_path, "ANTHROPIC_BASE_URL=https://mine\nGEMINI_BASE_URL=https://gem/\n")
    s = load(monkeypatch, p)
    assert s.anthropic_base_url == "https://mine" and s.gemini_base_url == "https://gem/"


def test_ai_vars_listed():
    assert set(config.AI_VARS) == {"AI_PROVIDER", "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL", "ANTHROPIC_BASE_URL",
                                   "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_BASE_URL"}


def test_flag(monkeypatch):
    monkeypatch.delenv("X_FLAG", raising=False)
    assert config._flag("X_FLAG") is True and config._flag("X_FLAG", False) is False
    for v in ("0", "false", "No", "off"):
        monkeypatch.setenv("X_FLAG", v)
        assert config._flag("X_FLAG") is False
    monkeypatch.setenv("X_FLAG", "yes")
    assert config._flag("X_FLAG", False) is True


def test_byok_cannot_set_base_url():
    s = request_settings(Settings(), {"anthropic_base_url": "https://evil", "gemini_base_url": "https://evil",
                                      "gemini_api_key": "u"})
    assert s.anthropic_base_url == "https://api.anthropic.com" and s.gemini_api_key == "u"
    assert s.gemini_base_url == "https://generativelanguage.googleapis.com/"


async def test_anthropic_client_pinned(monkeypatch):
    captured = {}

    class FakeAsyncAnthropic:
        def __init__(self, **kw):
            captured.update(kw)
            raise RuntimeError("stop")

    monkeypatch.setattr(analyze.anthropic, "AsyncAnthropic", FakeAsyncAnthropic)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://work-proxy")
    with pytest.raises(RuntimeError):
        async for _ in analyze._text_stream(Settings(anthropic_api_key="k"), []):
            pass
    assert captured == {"api_key": "k", "auth_token": None, "base_url": "https://api.anthropic.com"}


async def test_gemini_client_pinned_not_vertex(monkeypatch):
    kw = {}

    class FakeClient:
        def __init__(self, **k):
            kw.update(k)
            raise RuntimeError("stop")

    monkeypatch.setattr(analyze.genai, "Client", FakeClient)
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "https://x")
    with pytest.raises(RuntimeError):
        async for _ in analyze._gemini_text_stream(Settings(gemini_api_key="g"), []):
            pass
    assert kw["vertexai"] is False and kw["api_key"] == "g"
    assert kw["http_options"].base_url == "https://generativelanguage.googleapis.com/"


def test_tool_cmds_from_env(monkeypatch, tmp_path):
    p = write_env(tmp_path, "")
    for k, v in {"MAIGRET_CMD": "C:/t/maigret.exe", "NUMINT_CMD": " numint ", "GHUNT_CMD": ""}.items():
        monkeypatch.setenv(k, v)
    s = load(monkeypatch, p)
    assert (s.maigret_cmd, s.numint_cmd, s.ghunt_cmd) == ("C:/t/maigret.exe", "numint", "")
