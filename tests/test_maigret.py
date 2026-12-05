import json, shutil, pytest
from pathlib import Path
from app.inputs import ScanInput
from app.sources import maigret_src
from app.sources.base import SkipSource

FIX = Path("tests/fixtures/maigret_simple.json")

def test_parse_maigret_claimed_only():
    accts = maigret_src.parse_report(json.loads(FIX.read_text()), "dl")
    assert {a["site"] for a in accts} == {"GitHub", "Tinder"}
    gh = next(a for a in accts if a["site"] == "GitHub")
    assert gh["url"] == "https://github.com/dl" and gh["tags"] == ["coding"]
    assert gh["fields"] == {"fullname": "Dana Levi", "bio": "PM at Acme", "location": "Tel Aviv", "links": "['https://danalevi.me']"}

async def test_maigret_hides_sensitive(monkeypatch, tmp_path, settings):
    async def fake_exec(username, out_dir, timeout):
        out_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy(FIX, out_dir / f"report_{username}_simple.json")
    monkeypatch.setattr(maigret_src, "_run_maigret", fake_exec)
    r = await maigret_src.run(ScanInput(usernames=["dl"]), settings, tmp_path)
    assert r.key == "accounts" and [a["site"] for a in r.extra["accounts"]] == ["GitHub"]
    assert r.extra["accounts"][0]["certain"] is False and r.extra["sensitive_count"] == 1
    assert [e.url for e in r.evidence] == ["https://github.com/dl"] and r.evidence[0].via == "username"
    assert "Tel Aviv" in r.evidence[0].text

async def test_maigret_missing_report_is_empty(monkeypatch, tmp_path, settings):
    async def fake_exec(username, out_dir, timeout): pass
    monkeypatch.setattr(maigret_src, "_run_maigret", fake_exec)
    r = await maigret_src.run(ScanInput(usernames=["dl"]), settings, tmp_path)
    assert r.state == "done" and r.count == 0

async def test_maigret_skip(tmp_path, settings):
    with pytest.raises(SkipSource): await maigret_src.run(ScanInput(name="Dana"), settings, tmp_path)
