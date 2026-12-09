import asyncio
import json
import shutil
import sys
import time
from pathlib import Path

import pytest

from app import tools
from app.inputs import ScanInput
from app.sources import maigret_src
from app.sources.base import SkipSource
from app.sources.maigret_src import parse_report

FIXDIR = Path(__file__).parent / "fixtures" / "maigret"
PARTIAL_NOTE = "הסריקה של Maigret הופסקה מפאת זמן; מוצגות תוצאות חלקיות"


def load(name):
    return json.loads((FIXDIR / name).read_text(encoding="utf-8"))


def inp(name="Dana Levi", name_en="", usernames=("dana_levi",)):
    return ScanInput(name=name, usernames=list(usernames), name_en=name_en)


def out_dir(argv) -> Path:
    folder = Path(argv[argv.index("--folderoutput") + 1])
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@pytest.fixture
def fake_tool(monkeypatch):
    """Maigret with recursion: each run writes the searched username's report and the one it led to."""
    calls = []

    async def fake_run(argv, timeout_s, cwd=None):
        calls.append({"argv": argv, "timeout": timeout_s})
        folder = out_dir(argv)
        for f in FIXDIR.glob("report_*_simple.json"):
            shutil.copy(f, folder / f.name)
        return 0, "", ""

    monkeypatch.setattr(tools, "resolve_cmd", lambda *a: ["fake-maigret"])
    monkeypatch.setattr(tools, "run_tool", fake_run)
    return calls


def test_parse_maigret_claimed_only():
    accts = parse_report(load("report_dana_levi_simple.json"), "dana_levi")
    assert {a["site"] for a in accts} == {"GitHub", "Tinder"}
    gh = next(a for a in accts if a["site"] == "GitHub")
    assert gh["fields"]["fullname"] == "Dana Levi" and gh["fields"]["location"] == "Tel Aviv"
    assert gh["fields"]["bio"] == "Developer" and "uid" not in gh["fields"]
    assert gh["username"] == "dana_levi" and gh["url"] == "https://github.com/dana_levi" and gh["tags"] == ["coding"]


def test_parse_maps_name_to_fullname():
    accts = parse_report(load("report_dlevi88_simple.json"), "dlevi88")
    assert accts[0]["fields"]["fullname"] == "Dana Levi"


def test_read_reports_reads_every_simple_report(tmp_path):
    for f in FIXDIR.glob("report_*_simple.json"):
        shutil.copy(f, tmp_path / f.name)
    (tmp_path / "report_broken_simple.json").write_text("{nope", encoding="utf-8")
    got = dict(maigret_src._read_reports(tmp_path))
    assert set(got) == {"dana_levi", "dlevi88"} and got["dlevi88"][0]["site"] == "GitLab"


async def test_maigret_likely_you_and_derived(fake_tool, tmp_path, settings):
    r = await maigret_src.run(ScanInput(name="דנה לוי", name_en="Dana Levi", usernames=["dlevi88"]), settings, tmp_path)
    derived = [e for e in r.evidence if e.via == "derived"]
    assert derived and all(e.meta["via_username"] == "dana_levi" for e in derived)
    assert any(a["likely_you"] for a in r.extra["accounts"])
    gl = next(a for a in r.extra["accounts"] if a["site"] == "GitLab")
    assert gl["likely_you"] is True and gl["badge"] is True and gl["certain"] is False and "via_username" not in gl
    gh = next(a for a in r.extra["accounts"] if a["site"] == "GitHub")
    assert gh["via_username"] == "dana_levi" and gh["fields"]["location"] == "Tel Aviv"
    assert {e.via for e in r.evidence if e.url == "https://gitlab.com/dlevi88"} == {"username"}
    ev_gh = next(e for e in r.evidence if e.url == "https://github.com/dana_levi")
    assert ev_gh.meta["tags"] == ["coding"] and ev_gh.meta["fields"]["bio"] == "Developer"
    argv = fake_tool[0]["argv"]
    assert argv[:2] == ["fake-maigret", "dlevi88"] and "--top-sites" in argv and "500" in argv
    assert argv[argv.index("--timeout") + 1] == "10"


async def test_maigret_strict_likely_you_fuzzy_badge(monkeypatch, tmp_path, settings):
    """A misspelled profile name is close enough for the badge but never likely_you (D5)."""
    d = load("report_dlevi88_simple.json")
    d["GitLab"]["status"]["ids"]["name"] = "Dana Levy"

    async def fake_run(argv, timeout_s, cwd=None):
        (out_dir(argv) / "report_dlevi88_simple.json").write_text(json.dumps(d), encoding="utf-8")
        return 0, "", ""

    monkeypatch.setattr(tools, "resolve_cmd", lambda *a: ["x"])
    monkeypatch.setattr(tools, "run_tool", fake_run)
    r = await maigret_src.run(inp(usernames=["dlevi88"]), settings, tmp_path)
    gl = r.extra["accounts"][0]
    assert gl["likely_you"] is False and gl["badge"] is True and r.evidence[0].meta["likely_you"] is False


async def test_maigret_sensitive_items_not_evidence(fake_tool, tmp_path, settings):
    r = await maigret_src.run(inp(), settings, tmp_path)
    assert r.extra["sensitive_items"] == [{"site": "Tinder", "source": "accounts"}] and r.extra["sensitive_count"] == 1
    blob = json.dumps([e.__dict__ for e in r.evidence], ensure_ascii=False) + json.dumps(r.extra["accounts"])
    assert "tinder" not in blob.lower()
    assert all("Tinder" not in e.title for e in r.evidence)


async def test_maigret_derived_sensitive_never_in_evidence(fake_tool, monkeypatch, tmp_path, settings):
    d = load("report_dlevi88_simple.json")
    d["Badoo"] = {**d["GitLab"], "url_user": "https://badoo.com/dlevi88",
                  "status": {**d["GitLab"]["status"], "site_name": "Badoo", "tags": ["dating"]}}

    async def fake_run(argv, timeout_s, cwd=None):
        folder = out_dir(argv)
        (folder / "report_dana_levi_simple.json").write_text(json.dumps(load("report_dana_levi_simple.json")))
        (folder / "report_dlevi88_simple.json").write_text(json.dumps(d))
        return 0, "", ""

    monkeypatch.setattr(tools, "run_tool", fake_run)
    r = await maigret_src.run(inp(), settings, tmp_path)
    blob = json.dumps([e.__dict__ for e in r.evidence], ensure_ascii=False) + json.dumps(r.extra["accounts"])
    # A derived (recursive) hit is someone else's username: dropped, neither shown by name nor counted.
    assert "badoo" not in blob.lower() and r.extra["sensitive_count"] == 1
    assert {i["site"] for i in r.extra["sensitive_items"]} == {"Tinder"}


async def test_maigret_dedupes_same_account(fake_tool, tmp_path, settings):
    r = await maigret_src.run(inp(usernames=["dana_levi", "dlevi88"]), settings, tmp_path)
    assert sorted(a["site"] for a in r.extra["accounts"]) == ["GitHub", "GitLab"]
    assert r.count == 2 and r.extra["sensitive_count"] == 1
    assert all(e.via == "username" for e in r.evidence)  # both owners were typed


async def test_maigret_no_usernames_skips(tmp_path, settings):
    with pytest.raises(SkipSource):
        await maigret_src.run(inp(usernames=[]), settings, tmp_path)


async def test_maigret_timeout_keeps_partial(monkeypatch, tmp_path, settings):
    async def fake_run(argv, timeout_s, cwd=None):
        shutil.copy(FIXDIR / "report_dana_levi_simple.json", out_dir(argv))
        raise asyncio.TimeoutError

    monkeypatch.setattr(tools, "resolve_cmd", lambda *a: ["fake"])
    monkeypatch.setattr(tools, "run_tool", fake_run)
    r = await maigret_src.run(inp(), settings, tmp_path)
    assert r.state == "done" and r.count == 1 and r.extra["sensitive_count"] == 1
    assert r.note == PARTIAL_NOTE and "חלקיות" in r.note


async def test_maigret_oserror_raises(monkeypatch, tmp_path, settings):
    async def boom(argv, timeout_s, cwd=None):
        raise FileNotFoundError("secret path")

    monkeypatch.setattr(tools, "resolve_cmd", lambda *a: ["x"])
    monkeypatch.setattr(tools, "run_tool", boom)
    with pytest.raises(RuntimeError) as ei:
        await maigret_src.run(inp(), settings, tmp_path)
    assert str(ei.value) == "maigret failed to run"


async def test_maigret_crash_without_reports_raises(monkeypatch, tmp_path, settings):
    async def crash(argv, timeout_s, cwd=None):
        return 1, "", "traceback with http://pii"

    monkeypatch.setattr(tools, "resolve_cmd", lambda *a: ["x"])
    monkeypatch.setattr(tools, "run_tool", crash)
    with pytest.raises(RuntimeError) as ei:
        await maigret_src.run(inp(), settings, tmp_path)
    assert str(ei.value) == "maigret exited with an error"


async def test_maigret_clean_exit_without_report_is_empty(monkeypatch, tmp_path, settings):
    async def nothing(argv, timeout_s, cwd=None):
        return 0, "", ""

    monkeypatch.setattr(tools, "resolve_cmd", lambda *a: ["x"])
    monkeypatch.setattr(tools, "run_tool", nothing)
    r = await maigret_src.run(inp(), settings, tmp_path)
    assert r.state == "done" and r.count == 0 and r.note == ""


async def test_maigret_one_crash_keeps_other_reports(monkeypatch, tmp_path, settings):
    async def fake_run(argv, timeout_s, cwd=None):
        if argv[1] == "bad":
            return 1, "", ""
        shutil.copy(FIXDIR / "report_dlevi88_simple.json", out_dir(argv))
        return 0, "", ""

    monkeypatch.setattr(tools, "resolve_cmd", lambda *a: ["x"])
    monkeypatch.setattr(tools, "run_tool", fake_run)
    r = await maigret_src.run(inp(usernames=["bad", "dlevi88"]), settings, tmp_path)
    assert r.count == 1


async def test_maigret_usernames_run_concurrently(monkeypatch, tmp_path, settings):
    async def slow(argv, timeout_s, cwd=None):
        assert timeout_s == 5
        await asyncio.sleep(0.5)
        return 0, "", ""

    monkeypatch.setattr(tools, "resolve_cmd", lambda *a: ["x"])
    monkeypatch.setattr(tools, "run_tool", slow)
    t = time.monotonic()
    await maigret_src.run(inp(usernames=["a", "b", "c"]), settings, tmp_path, timeout=5)
    assert time.monotonic() - t < 1.2


async def test_maigret_uses_tool_runner(fake_tool, tmp_path, settings):  # env safety itself: test_run_tool_no_keys
    await maigret_src.run(inp(usernames=["dl"]), settings, tmp_path, timeout=5)
    argv = fake_tool[0]["argv"]
    assert "dl" in argv and fake_tool[0]["timeout"] == 5
    assert argv[argv.index("--folderoutput") + 1] == str(tmp_path / "maigret" / "dl")


async def test_maigret_falls_back_to_python_module(fake_tool, monkeypatch, tmp_path, settings):
    """Render has no maigret launcher on PATH: run the installed package as a module."""
    monkeypatch.setattr(tools, "resolve_cmd", lambda c, n: None)
    await maigret_src.run(inp(usernames=["dl"]), settings, tmp_path, timeout=5)
    assert fake_tool[0]["argv"][:4] == [sys.executable, "-m", "maigret", "dl"]


async def test_maigret_uses_configured_cmd(fake_tool, monkeypatch, tmp_path, settings):
    calls = []
    monkeypatch.setattr(tools, "resolve_cmd", lambda c, n: calls.append((c, n)) or ["mg.exe"])
    settings.maigret_cmd = "C:/x/mg.exe"
    await maigret_src.run(inp(usernames=["dl"]), settings, tmp_path, timeout=5)
    assert calls == [("C:/x/mg.exe", "maigret")] and fake_tool[0]["argv"][:2] == ["mg.exe", "dl"]


async def test_maigret_derived_never_likely_you(fake_tool, tmp_path, settings):
    """A derived hit is a result of someone else's username: never likely_you, even when the name matches."""
    r = await maigret_src.run(ScanInput(name="Dana Levi", usernames=["dlevi88"]), settings, tmp_path)
    gh = next(a for a in r.extra["accounts"] if a["site"] == "GitHub")
    assert gh["via_username"] == "dana_levi" and gh["likely_you"] is False and gh["badge"] is True
    assert all(e.meta["likely_you"] is False for e in r.evidence if e.via == "derived")


async def test_maigret_argv_depth(fake_tool, tmp_path, settings):
    await maigret_src.run(inp(usernames=["dl"]), settings, tmp_path, timeout=5)
    seen = fake_tool[0]
    assert {"--enrich", "500", "10"} <= set(seen["argv"]) and "--no-recursion" not in seen["argv"]
    assert seen["argv"][seen["argv"].index("--top-sites") + 1] == "500"
    assert seen["argv"][seen["argv"].index("--timeout") + 1] == "10"
    assert maigret_src.TOP_SITES == 500 and maigret_src.ENRICH_ARGS == ["--enrich"]


async def test_maigret_derived_sensitive_dropped_from_dlevi88_recursion(monkeypatch, tmp_path, settings):
    """dlevi88 recursion leads to dana_levi, whose report has a sensitive (Tinder) hit: it is derived, so dropped."""
    async def fake_run(argv, timeout_s, cwd=None):
        folder = out_dir(argv)
        for f in FIXDIR.glob("report_*_simple.json"):
            shutil.copy(f, folder / f.name)
        return 0, "", ""

    monkeypatch.setattr(tools, "resolve_cmd", lambda *a: ["x"])
    monkeypatch.setattr(tools, "run_tool", fake_run)
    r = await maigret_src.run(inp(usernames=["dlevi88"]), settings, tmp_path)
    assert r.extra["sensitive_items"] == [] and r.extra["sensitive_count"] == 0
    blob = json.dumps([e.__dict__ for e in r.evidence], ensure_ascii=False) + json.dumps(r.extra["accounts"])
    assert "tinder" not in blob.lower()


async def test_maigret_searches_exact_instagram_handle(fake_tool, tmp_path, settings):
    await maigret_src.run(ScanInput(name="Dana Levi", instagram="dana.real"), settings, tmp_path, timeout=5)
    assert [c["argv"][1] for c in fake_tool] == ["dana.real"]


async def test_maigret_adds_exact_handle_to_usernames(fake_tool, tmp_path, settings):
    await maigret_src.run(ScanInput(usernames=["dl"], instagram="dana.real"), settings, tmp_path, timeout=5)
    assert sorted(c["argv"][1] for c in fake_tool) == ["dana.real", "dl"]


async def test_maigret_exact_handle_respects_cap_and_dupes(fake_tool, tmp_path, settings):
    await maigret_src.run(ScanInput(usernames=["a", "b", "c"], instagram="dana.real"), settings, tmp_path, timeout=5)
    assert sorted(c["argv"][1] for c in fake_tool) == ["a", "b", "c"]
    fake_tool.clear()
    await maigret_src.run(ScanInput(usernames=["Dana.Real"], instagram="dana.real"), settings, tmp_path, timeout=5)
    assert [c["argv"][1] for c in fake_tool] == ["Dana.Real"]


async def test_maigret_exact_handle_hits_are_not_derived(fake_tool, tmp_path, settings):
    r = await maigret_src.run(ScanInput(name="Dana Levi", instagram="dlevi88"), settings, tmp_path, timeout=5)
    assert {e.via for e in r.evidence if e.url == "https://gitlab.com/dlevi88"} == {"username"}
