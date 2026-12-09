import base64
import pytest
from app import analyze, config, pipeline
from app.config import Settings
from app.evidence import EvidenceStore
from app.inputs import ScanInput
from tests.helpers import ev
from tests.test_pipeline import make_sources, fake_analyzer, collect, INP


def test_settings_read_provider(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text("AI_PROVIDER=Gemini\nGEMINI_API_KEY=g\n", encoding="utf-8")
    monkeypatch.setattr(config, "_env_path", lambda: str(env))
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    config.get_settings.cache_clear()
    s = config.get_settings()
    config.get_settings.cache_clear()
    assert s.ai_provider == "gemini" and s.gemini_api_key == "g" and s.gemini_model == "gemini-3.5-flash"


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


async def test_gemini_call_config(monkeypatch):
    captured = {}

    class FakeModels:
        async def generate_content_stream(self, model, contents, config):
            captured.update(model=model, config=config)

            async def gen():
                class C: text = '{"type":"tip","text":"x"}\n'
                yield C()
            return gen()

    class FakeClient:
        def __init__(self, **kw):
            self.aio = type("A", (), {"models": FakeModels()})()
    monkeypatch.setattr(analyze.genai, "Client", FakeClient)
    s = Settings(ai_provider="gemini", gemini_api_key="g")
    out = [t async for t in analyze._gemini_text_stream(s, [{"type": "text", "text": "hi"}])]
    cfg = captured["config"]
    assert captured["model"] == "gemini-3.5-flash" and out
    assert cfg.thinking_config.thinking_level.lower() == "low"
    assert cfg.automatic_function_calling.disable is True


class _FakeStream:
    def __init__(self, chunks, stop_reason):
        self._chunks, self._stop = chunks, stop_reason

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    @property
    def text_stream(self):
        async def gen():
            for c in self._chunks:
                yield c
        return gen()

    async def get_final_message(self):
        return type("M", (), {"stop_reason": self._stop})()


def _fake_anthropic(monkeypatch, chunks, stop_reason="end_turn"):
    calls = []

    class Messages:
        def stream(self, **kw):
            calls.append(kw)
            return _FakeStream(chunks, stop_reason)

    class Client:
        beta = type("B", (), {"messages": Messages()})()
    monkeypatch.setattr(analyze, "anthropic_client", lambda settings: Client())
    return calls


async def test_claude_call_settings(monkeypatch):
    calls = _fake_anthropic(monkeypatch, ['{"type":"tip","text":"x"}\n'])
    out = [t async for t in analyze._text_stream(Settings(anthropic_api_key="k"), [{"type": "text", "text": "hi"}])]
    kw = calls[0]
    assert out == ['{"type":"tip","text":"x"}\n']
    assert kw["max_tokens"] == 16000 and kw["output_config"] == {"effort": "medium"}
    assert kw["betas"] == ["server-side-fallback-2026-07-01"] and kw["fallbacks"] == "default"
    for banned in ("temperature", "top_p", "top_k", "thinking"):
        assert banned not in kw
    assert all(m["role"] == "user" for m in kw["messages"])


async def test_claude_refusal_raises(monkeypatch):
    _fake_anthropic(monkeypatch, ['{"type":"tip","text":"x"}\n'], stop_reason="refusal")
    got = []
    try:
        async for t in analyze._text_stream(Settings(anthropic_api_key="k"), [{"type": "text", "text": "hi"}]):
            got.append(t)
    except analyze.AnalysisRefused:
        got.append("refused")
    assert got == ['{"type":"tip","text":"x"}\n', "refused"]


async def test_claude_refusal_end_to_end(monkeypatch):
    _fake_anthropic(monkeypatch, ['{"type":"tip","text":"x"}\n'], stop_reason="refusal")
    out = [o async for o in analyze.stream_findings(EvidenceStore(), [], ScanInput(name="Dana"), Settings(anthropic_api_key="k"))]
    assert out == [{"type": "tip", "text": "x"}, {"type": "error", "text": analyze.REFUSAL_MESSAGE}]


@pytest.mark.parametrize("provider", ["anthropic", "gemini"])
async def test_relations_capped_at_5_both_providers(monkeypatch, provider):
    store = EvidenceStore()
    store.add([ev("instagram", "https://www.instagram.com/p/a/", via="provided")])  # I1
    lines = "".join(f'{{"type":"fact","category":"relations","text":"r{i}","e":"I1"}}\n' for i in range(7))
    lines += '{"type":"fact","category":"travel","text":"t","e":"I1"}\n{"type":"fact","category":"relations","text":"r-bad","e":"G1"}'

    async def fake(settings, content):
        yield lines
    monkeypatch.setattr(analyze, "_text_stream", fake)
    monkeypatch.setattr(analyze, "_gemini_text_stream", fake)
    s = Settings(ai_provider=provider, anthropic_api_key="k", gemini_api_key="g")
    out = [o async for o in analyze.stream_findings(store, [], ScanInput(name="Dana"), s)]
    rel = [o["text"] for o in out if o["category"] == "relations"]
    assert rel == ["r0", "r1", "r2", "r3", "r4"] and [o["category"] for o in out][-1] == "travel"
