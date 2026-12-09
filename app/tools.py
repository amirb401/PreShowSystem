"""Shared runner for external CLI tools (Maigret, NumInt, GHunt).

Children get a clean environment (no API keys). We use Popen in a worker thread instead of asyncio
subprocesses because those fail under Windows' SelectorEventLoop (uvicorn --reload). On timeout or
cancellation the whole process tree is killed: tools/<n>/Scripts/<n>.exe is a pip launcher stub
whose real work runs in a python child process.
"""
import asyncio
import json
import os
import shutil
import signal
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
_ENV_KEEP = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE",
             "HOMEPATH", "APPDATA", "LOCALAPPDATA", "HOME", "LANG", "LC_ALL", "TMPDIR",
             # corporate proxies and CA bundles, so the tools can reach the sites at all
             "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy",
             "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE")
_SECRET_WORDS = ("KEY", "TOKEN", "SECRET", "PASSWORD")
_IS_NT = os.name == "nt"


def clean_env() -> dict[str, str]:
    env = {k: os.environ[k] for k in _ENV_KEEP  # the secret-word filter stays the final guard
           if k in os.environ and not any(w in k.upper() for w in _SECRET_WORDS)}
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _local_path(name: str) -> Path:
    if _IS_NT:
        return REPO_ROOT / "tools" / name / "Scripts" / f"{name}.exe"
    return REPO_ROOT / "tools" / name / "bin" / name


def resolve_cmd(configured: str, name: str) -> list[str] | None:
    configured = (configured or "").strip()
    if configured:
        if Path(configured).is_file():
            return [configured]
        found_cfg = shutil.which(configured)
        if found_cfg:
            return [found_cfg]
    local = _local_path(name)
    if local.exists():
        return [str(local)]
    found = shutil.which(name)
    return [found] if found else None


def _kill_tree(proc: subprocess.Popen) -> None:
    if _IS_NT:
        taskkill = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "taskkill.exe")
        try:
            subprocess.run([taskkill, "/F", "/T", "/PID", str(proc.pid)], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=clean_env(), timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # child leads its own session (start_new_session)
        except OSError:
            pass
    try:
        proc.kill()
    except OSError:
        pass


async def _cleanup(proc: subprocess.Popen, reap) -> None:
    """Kill the tree and reap it off the event loop; bounded so a stray descendant can't hang us."""
    await asyncio.to_thread(_kill_tree, proc)
    try:
        await asyncio.to_thread(reap)
    except subprocess.TimeoutExpired:
        pass


async def run_tool(argv: list[str], timeout_s: float, cwd: Path | None = None) -> tuple[int, str, str]:
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=clean_env(), cwd=str(cwd) if cwd else None, start_new_session=not _IS_NT)
    try:
        out, err = await asyncio.to_thread(proc.communicate, None, timeout_s)
    except subprocess.TimeoutExpired:
        # shield: a cancellation arriving during cleanup must not skip the kill
        await asyncio.shield(_cleanup(proc, lambda: proc.communicate(timeout=5)))
        raise asyncio.TimeoutError from None
    except BaseException:  # cancellation: never leave the child running
        await asyncio.shield(_cleanup(proc, lambda: proc.wait(5)))
        raise
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def extract_json(text: str) -> dict | list:
    for i, ch in enumerate(text):
        if ch in "{[":
            try:
                return json.loads(text[i:])
            except json.JSONDecodeError:
                continue
    raise ValueError("no valid json found")
