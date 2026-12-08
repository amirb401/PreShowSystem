import asyncio
import os
import sys
import time
from pathlib import Path

import pytest

from app.tools import clean_env, extract_json, resolve_cmd, run_tool


def _local_exe(root: Path, name: str) -> Path:
    if os.name == "nt":
        return root / "tools" / name / "Scripts" / f"{name}.exe"
    return root / "tools" / name / "bin" / name


def test_clean_env_drops_secrets(monkeypatch):
    names = ["GEMINI_API_KEY", "ANTHROPIC_API_KEY", "APIFY_TOKEN", "TOKEN_SECRET", "DB_PASSWORD"]
    for k in names:
        monkeypatch.setenv(k, "x")
    env = clean_env()
    assert not any(k in env for k in names)
    assert env["PYTHONIOENCODING"] == "utf-8" and "PATH" in env


def test_clean_env_posix_keep_list(monkeypatch):
    monkeypatch.setenv("HOME", "/h")
    monkeypatch.setenv("LANG", "C.UTF-8")
    monkeypatch.setenv("APIFY_TOKEN", "x")
    env = clean_env()
    assert env["HOME"] == "/h" and env["LANG"] == "C.UTF-8" and "APIFY_TOKEN" not in env


def test_extract_json_skips_warnings():
    assert extract_json('[17:34] WARNING  AI analysis failed\n{"a": 1}') == {"a": 1}
    with pytest.raises(ValueError):
        extract_json("no json here")
    with pytest.raises(ValueError):
        extract_json("{broken")


def test_resolve_cmd_configured_wins(tmp_path):
    f = tmp_path / "my tool.exe"
    f.write_text("")
    assert resolve_cmd(str(f), "maigret") == [str(f)]


def test_resolve_cmd_missing(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: None)
    assert resolve_cmd("", "definitely_not_a_tool_xyz") is None


async def test_run_tool_timeout_kills():
    t = time.monotonic()
    with pytest.raises(asyncio.TimeoutError):
        await run_tool([sys.executable, "-c", "import time; time.sleep(30)"], 0.5)
    assert time.monotonic() - t < 5


async def test_run_tool_cancel_kills():
    task = asyncio.create_task(run_tool([sys.executable, "-c", "import time; time.sleep(30)"], 60))
    await asyncio.sleep(0.5)
    t = time.monotonic()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert time.monotonic() - t < 5


# The parent spawns a grandchild (like the pip launcher stub tools/<n>/Scripts/<n>.exe -> python),
# the grandchild marks "started", sleeps, then marks "done". Killing must take the grandchild too.
_TREE = (
    "import subprocess, sys, time\n"
    "d = sys.argv[1]\n"
    "subprocess.Popen([sys.executable, '-c', "
    "\"import sys, time; from pathlib import Path; d = Path(sys.argv[1]); "
    "(d / 'started').write_text('1'); time.sleep(3); (d / 'done').write_text('1')\", d])\n"
    "time.sleep(30)\n"
)


async def _wait_for(path: Path, seconds: float) -> None:
    end = time.monotonic() + seconds
    while not path.exists() and time.monotonic() < end:
        await asyncio.sleep(0.05)


async def test_run_tool_timeout_kills_grandchild(tmp_path):
    t = time.monotonic()
    with pytest.raises(asyncio.TimeoutError):
        await run_tool([sys.executable, "-c", _TREE, str(tmp_path)], 2)
    assert time.monotonic() - t < 6
    assert (tmp_path / "started").exists()
    await asyncio.sleep(3.5)
    assert not (tmp_path / "done").exists()


async def test_run_tool_cancel_kills_grandchild(tmp_path):
    task = asyncio.create_task(run_tool([sys.executable, "-c", _TREE, str(tmp_path)], 60))
    await _wait_for(tmp_path / "started", 5)
    assert (tmp_path / "started").exists()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(3.5)
    assert not (tmp_path / "done").exists()


async def test_run_tool_no_keys(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "leak")
    code, out, _ = await run_tool(
        [sys.executable, "-c", "import os; print(os.environ.get('GEMINI_API_KEY',''))"], 10)
    assert code == 0 and "leak" not in out


def test_run_tool_under_selector_loop():
    loop = asyncio.SelectorEventLoop()
    try:
        code, out, _ = loop.run_until_complete(run_tool([sys.executable, "-c", "print('ok')"], 10))
    finally:
        loop.close()
    assert code == 0 and out.strip() == "ok"


def _fake_local(tmp_path, monkeypatch, name="maigret"):
    import app.tools as t
    exe = _local_exe(tmp_path, name)
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    monkeypatch.setattr(t, "REPO_ROOT", tmp_path)
    return exe


def test_resolve_cmd_bare_name_not_on_path_uses_local(tmp_path, monkeypatch):
    import app.tools as t
    exe = _fake_local(tmp_path, monkeypatch)
    monkeypatch.setattr(t.shutil, "which", lambda n: None)
    assert resolve_cmd("maigret", "maigret") == [str(exe)]


@pytest.mark.parametrize("os_name,parts", [
    ("nt", ("Scripts", "maigret.exe")),
    ("posix", ("bin", "maigret")),
])
def test_resolve_cmd_local_path_by_os(tmp_path, monkeypatch, os_name, parts):
    import app.tools as t
    exe = tmp_path / "tools" / "maigret" / parts[0] / parts[1]
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    monkeypatch.setattr(t, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(t.os, "name", os_name)
    monkeypatch.setattr(t.shutil, "which", lambda n: None)
    assert resolve_cmd("", "maigret") == [str(exe)]


def test_resolve_cmd_posix_local(tmp_path, monkeypatch):
    import app.tools as t
    exe = tmp_path / "tools" / "maigret" / "bin" / "maigret"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    (tmp_path / "tools" / "maigret" / "Scripts").mkdir()
    (tmp_path / "tools" / "maigret" / "Scripts" / "maigret.exe").write_text("")
    monkeypatch.setattr(t, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(t.os, "name", "posix")
    monkeypatch.setattr(t.shutil, "which", lambda n: None)
    assert resolve_cmd("maigret", "maigret") == [str(exe)]


def test_resolve_cmd_existing_path_returned(tmp_path, monkeypatch):
    import app.tools as t
    f = tmp_path / "custom.exe"
    f.write_text("")
    monkeypatch.setattr(t, "REPO_ROOT", tmp_path / "none")
    monkeypatch.setattr(t.shutil, "which", lambda n: None)
    assert resolve_cmd(str(f), "maigret") == [str(f)]


def test_resolve_cmd_configured_found_by_which(tmp_path, monkeypatch):
    import app.tools as t
    monkeypatch.setattr(t, "REPO_ROOT", tmp_path / "none")
    monkeypatch.setattr(t.shutil, "which", lambda n: "C:/bin/mg.exe" if n == "mg" else None)
    assert resolve_cmd("mg", "maigret") == ["C:/bin/mg.exe"]


def test_resolve_cmd_nothing_found(tmp_path, monkeypatch):
    import app.tools as t
    monkeypatch.setattr(t, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(t.shutil, "which", lambda n: None)
    assert resolve_cmd("maigret", "maigret") is None
    assert resolve_cmd("", "maigret") is None
