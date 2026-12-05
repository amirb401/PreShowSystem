import base64
from app import analyze, config, pipeline
from app.config import Settings
from app.evidence import EvidenceStore
from app.inputs import ScanInput
from tests.helpers import ev
from tests.test_pipeline import make_sources, fake_analyzer, collect, INP


def test_settings_read_provider(monkeypatch):
    monkeypatch.setattr(config, "load_dotenv", lambda: None)
    monkeypatch.setenv("AI_PROVIDER", "Gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    config.get_settings.cache_clear()
    s = config.get_settings()
    config.get_settings.cache_clear()
    assert s.ai_provider == "gemini" and s.gemini_api_key == "g" and s.gemini_model == "gemini-3.8-flash"


def test_default_provider_is_anthropic():
    assert Settings().ai_provider == "anthropic"


def test_gemini_parts_conversion():
    data = base64.b64encode(b"\x89PNGfake").decode()
    parts = analyze.to_gemini_parts([{"type": "text", "text": "hi"},
                                     {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}])
    assert parts[0].text == "hi"
    assert parts[1].inline_data.data == b"\x89PNGfake" and parts[1].inline_data.mime_type == "image/png"


async def test_stream_findings_uses_gemini(monkeypatch):
    used = []

    async def gem(settings, content):
        used.append("gemini")
        yield '{"type":"tip","text":"x"}\n'

    async def ant(settings, content):
        used.append("anthropic")
        yield ""
    monkeypatch.setattr(analyze, "_gemini_text_stream", gem)
    monkeypatch.setattr(analyze, "_text_stream", ant)
    s = Settings(ai_provider="gemini", gemini_api_key="g")
    out = [o async for o in analyze.stream_findings(EvidenceStore(), [], ScanInput(name="Dana"), s)]
    assert used == ["gemini"] and out == [{"type": "tip", "text": "x"}]


async def test_missing_gemini_key_message():
    srcs, _ = make_sources()
    evs = await collect(pipeline.run_scan(INP, [], Settings(ai_provider="gemini", anthropic_api_key="a"), sources=srcs, analyzer=fake_analyzer))
    err = next(e for e in evs if e["type"] == "error")
    assert "GEMINI_API_KEY" in err["text"]


async def test_gemini_key_is_enough():
    srcs, _ = make_sources()
    evs = await collect(pipeline.run_scan(INP, [], Settings(ai_provider="gemini", gemini_api_key="g"), sources=srcs, analyzer=fake_analyzer))
    assert any(e["type"] == "fact" for e in evs)
