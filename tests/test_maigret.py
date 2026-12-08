import json, shutil, sys, pytest
from pathlib import Path
from app import tools
from app.inputs import ScanInput
from app.sources import maigret_src
from app.sources.base import SkipSource

FIX = Path("tests/fixtures/maigret_simple.json")


def fake_runner(seen=None, write=True):
    async def fake_run(argv, timeout_s, cwd=None):
        if seen is not None:
            seen["argv"], seen["timeout"] = argv, timeout_s
        if write:
            out_dir = Path(argv[argv.index("--folderoutput") + 1])
            out_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy(FIX, out_dir / f"report_{argv[argv.index('--json') - 1]}_simple.json")
        return 0, "", ""
    return fake_run


def test_parse_maigret_claimed_only():
    accts = maigret_src.parse_report(json.loads(FIX.read_text()), "dl")
    assert {a["site"] for a in accts} == {"GitHub", "Tinder"}
    gh = next(a for a in accts if a["site"] == "GitHub")
    assert gh["url"] == "https://github.com/dl" and gh["tags"] == ["coding"]
    assert gh["fields"] == {"fullname": "Dana Levi", "bio": "PM at Acme", "location": "Tel Aviv", "links": "['https://danalevi.me']"}

async def test_maigret_hides_sensitive(monkeypatch, tmp_path, settings):
    monkeypatch.setattr(tools, "run_tool", fake_runner())
    r = await maigret_src.run(ScanInput(usernames=["dl"]), settings, tmp_path)
    assert r.key == "accounts" and [a["site"] for a in r.extra["accounts"]] == ["GitHub"]
    assert r.extra["accounts"][0]["certain"] is False and r.extra["sensitive_count"] == 1
    assert [e.url for e in r.evidence] == ["https://github.com/dl"] and r.evidence[0].via == "username"
    assert "Tel Aviv" in r.evidence[0].text

async def test_maigret_missing_report_is_empty(monkeypatch, tmp_path, settings):
    monkeypatch.setattr(tools, "run_tool", fake_runner(write=False))
    r = await maigret_src.run(ScanInput(usernames=["dl"]), settings, tmp_path)
    assert r.state == "done" and r.count == 0

async def test_maigret_skip(tmp_path, settings):
    with pytest.raises(SkipSource): await maigret_src.run(ScanInput(name="Dana"), settings, tmp_path)

async def test_maigret_uses_tool_runner(monkeypatch, tmp_path, settings):  # env safety itself: test_run_tool_no_keys
    seen = {}
    monkeypatch.setattr(tools, "run_tool", fake_runner(seen, write=False))
    await maigret_src.run(ScanInput(usernames=["dl"]), settings, tmp_path, timeout=5)
    assert "--top-sites" in seen["argv"] and "dl" in seen["argv"] and seen["timeout"] == 5
    assert seen["argv"][seen["argv"].index("--folderoutput") + 1] == str(tmp_path / "maigret" / "dl")

async def test_maigret_falls_back_to_python_module(monkeypatch, tmp_path, settings):
    seen = {}
    monkeypatch.setattr(tools, "resolve_cmd", lambda c, n: None)
    monkeypatch.setattr(tools, "run_tool", fake_runner(seen, write=False))
    await maigret_src.run(ScanInput(usernames=["dl"]), settings, tmp_path, timeout=5)
    assert seen["argv"][:4] == [sys.executable, "-m", "maigret", "dl"]

async def test_maigret_uses_configured_cmd(monkeypatch, tmp_path, settings):
    seen, calls = {}, []
    monkeypatch.setattr(tools, "resolve_cmd", lambda c, n: calls.append((c, n)) or ["mg.exe"])
    monkeypatch.setattr(tools, "run_tool", fake_runner(seen, write=False))
    settings.maigret_cmd = "C:/x/mg.exe"
    await maigret_src.run(ScanInput(usernames=["dl"]), settings, tmp_path, timeout=5)
    assert calls == [("C:/x/mg.exe", "maigret")] and seen["argv"][:2] == ["mg.exe", "dl"]
