from pathlib import Path

import pytest

from app import tools
from app.config import Settings
from app.inputs import ScanInput
from app.sources import numint_src
from app.sources.base import SkipSource
from app.sources.numint_src import parse_numint
from app.tools import extract_json

FIX = Path(__file__).parent / "fixtures" / "numint_output.txt"
settings = Settings()


def load_text(name):
    return (FIX.parent / name).read_text(encoding="utf-8")


def inp(phone="+972501234567"):
    return ScanInput(name="", phone=phone, email=None, usernames=[])


def _fake(monkeypatch, out, rc=0):
    calls = []

    async def fake_run(argv, timeout_s, cwd=None):
        calls.append((argv, timeout_s))
        return rc, out, ""

    monkeypatch.setattr(tools, "resolve_cmd", lambda *a: ["fake-numint"])
    monkeypatch.setattr(tools, "run_tool", fake_run)
    return calls


@pytest.fixture
def fake_tool(monkeypatch):
    return _fake(monkeypatch, load_text("numint_output.txt"))


def test_parse_numint():
    p = parse_numint(extract_json(load_text("numint_output.txt")))
    assert p["line_type"] == "mobile" and p["carrier"] == "Cellcom"
    assert p["formats"] == ["050-123-4567", "+972 50-123-4567"]
    assert {s["site"]: s["registered"] for s in p["sites"]}["snapchat"] == "rate_limited"
    assert next(s for s in p["sites"] if s["site"] == "instagram")["hint"] == "d••@gm***.com"
    assert next(s for s in p["sites"] if s["site"] == "amazon")["hint"] is None


async def test_numint_run(fake_tool):
    r = await numint_src.run(inp(), settings)
    assert fake_tool[0][0] == ["fake-numint", "scan", "+972501234567", "--offline", "--presence",
                               "--yes-authorized", "--json"]
    assert fake_tool[0][1] == 40
    assert r.key == "phone" and r.count == 1
    assert r.extra["accounts"] == [{"site": "instagram", "url": "https://www.instagram.com/",
                                    "certain": True}]
    assert r.extra["phone"]["carrier"] == "Cellcom"
    assert all(e.via == "phone" and e.source == "phone" for e in r.evidence)
    assert len(r.evidence) == 2
    assert "ייתכן שהמספר הועבר" in r.evidence[0].text and r.evidence[0].url == ""
    assert "d••@gm***.com" in r.evidence[1].text


async def test_numint_garbage_fails(monkeypatch):
    from app import pipeline
    from tests.test_pipeline import INP, collect, fake_analyzer, make_sources
    _fake(monkeypatch, "Traceback ...")
    with pytest.raises(ValueError):
        await numint_src.run(inp(), settings)
    srcs, _ = make_sources(phone=lambda c: numint_src.run(c["inp"], c["settings"]))
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    ph = [e for e in evs if e["type"] == "source" and e["key"] == "phone"][-1]
    assert ph["state"] == "failed" and ph["note"] == "error"


def test_render_installs_numint():
    assert "whoamitang/numint@9186c35ad0836e8094bfa1a0e264fe6e01a82823" in (
        Path(__file__).parent.parent / "render.yaml").read_text(encoding="utf-8")


async def test_numint_nonzero_exit_fails(monkeypatch):
    _fake(monkeypatch, load_text("numint_output.txt"), rc=1)
    with pytest.raises(RuntimeError):
        await numint_src.run(inp(), settings)


async def test_numint_missing_skips(monkeypatch):
    monkeypatch.setattr(tools, "resolve_cmd", lambda *a: None)
    with pytest.raises(SkipSource, match="לא מותקן"):
        await numint_src.run(inp(), settings)


async def test_numint_no_phone_skips():
    with pytest.raises(SkipSource):
        await numint_src.run(inp(phone=None), settings)
