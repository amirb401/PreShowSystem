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
    assert time.monotonic() - t < 10  # taskkill can take seconds on a loaded machine


async def test_run_tool_cancel_kills():
    task = asyncio.create_task(run_tool([sys.executable, "-c", "import time; time.sleep(30)"], 60))
    await asyncio.sleep(0.5)
    t = time.monotonic()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert time.monotonic() - t < 10  # taskkill can take seconds on a loaded machine


# The parent spawns a grandchild (like the pip launcher stub tools/<n>/Scripts/<n>.exe -> python).
# The grandchild bumps a heartbeat file every 0.1 s; once killed, the heartbeat must stop.
_GRANDCHILD = ("import sys, time; from pathlib import Path; f = Path(sys.argv[1]) / 'beat'; "
               "[(f.write_text(str(i)), time.sleep(0.1)) for i in range(600)]")
_TREE = (
    "import subprocess, sys, time; "
    f"subprocess.Popen([sys.executable, '-c', {_GRANDCHILD!r}, sys.argv[1]]); "
    "time.sleep(60)"
)


async def _wait_for(path: Path, seconds: float) -> None:
    end = time.monotonic() + seconds
    while not path.exists() and time.monotonic() < end:
        await asyncio.sleep(0.05)


def _beat(d: Path) -> str:
    try:
        return (d / "beat").read_text()
    except OSError:  # being rewritten right now
        return ""


async def _heartbeat_stops(d: Path, within: float = 15) -> bool:
    """True once the beat stays unchanged for 1 s (tolerates a slow taskkill on a loaded machine)."""
    end = time.monotonic() + within
    last = _beat(d)
    while time.monotonic() < end:
        await asyncio.sleep(1)
        now = _beat(d)
        if now and now == last:
            return True
        last = now
    return False


async def test_run_tool_timeout_kills_grandchild(tmp_path):
    t = time.monotonic()
    with pytest.raises(asyncio.TimeoutError):
        await run_tool([sys.executable, "-c", _TREE, str(tmp_path)], 2)
    assert time.monotonic() - t < 12
    assert (tmp_path / "beat").exists()
    assert await _heartbeat_stops(tmp_path)


async def test_run_tool_cancel_kills_grandchild(tmp_path):
    task = asyncio.create_task(run_tool([sys.executable, "-c", _TREE, str(tmp_path)], 60))
    await _wait_for(tmp_path / "beat", 5)
    assert (tmp_path / "beat").exists()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await _heartbeat_stops(tmp_path)


def _slow_kill(monkeypatch, seconds=0.5):
    import app.tools as t
    real = t._kill_tree
    def slow(proc):
        time.sleep(seconds)  # a slow taskkill must not freeze the event loop
        real(proc)
    monkeypatch.setattr(t, "_kill_tree", slow)


async def test_run_tool_cancel_keeps_loop_responsive(monkeypatch):
    _slow_kill(monkeypatch)
    ticks = 0
    async def ticker():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1
    task = asyncio.create_task(run_tool([sys.executable, "-c", "import time; time.sleep(30)"], 60))
    await asyncio.sleep(0.5)
    tick_task = asyncio.create_task(ticker())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    tick_task.cancel()
    assert ticks >= 10


async def test_run_tool_second_cancel_still_kills(tmp_path, monkeypatch):
    _slow_kill(monkeypatch)
    task = asyncio.create_task(run_tool([sys.executable, "-c", _TREE, str(tmp_path)], 60))
    await _wait_for(tmp_path / "beat", 5)
    assert (tmp_path / "beat").exists()
    task.cancel()
    await asyncio.sleep(0.1)  # cleanup is running (slow kill)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await _heartbeat_stops(tmp_path)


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
    monkeypatch.setattr(t, "_IS_NT", os_name == "nt")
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
    monkeypatch.setattr(t, "_IS_NT", False)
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


def test_clean_env_keeps_proxy_and_ca_settings(monkeypatch):
    keep = ["HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"]
    for k in keep:
        monkeypatch.setenv(k, "v-" + k)
    monkeypatch.setenv("PROXY_TOKEN", "x")
    env = clean_env()
    if os.name == "nt":  # Windows env names are case-insensitive: the lowercase ones are the same variables
        keep = [k for k in keep if k.upper() == k]
    assert all(env.get(k) for k in keep) and "PROXY_TOKEN" not in env
