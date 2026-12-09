# Port v2 additions onto build/scanner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bring the reviewed v2 additions (key-safe config, hardened tool runner, Gravatar, Wayback, numint, Maigret expansion, people around you, posting habits, pipeline hardening, GHunt) into build/scanner's staged pipeline without removing anything build/scanner has, following owner decisions D1–D10.

**Architecture:** build/scanner stays the base. Its `run_scan` keeps its stage structure until Task 14, which turns stages 2/2b/2c into an early follow-up hook under the 210 s budget. New sources plug in as `DEFAULT_SOURCES[key](ctx)` with new evidence letters N/V/W/H. All CLI tools run through one `app/tools.py` runner (Popen-in-thread, clean env). v2 source files are copied from `amirb401/PreShowSystem` (`git show amirb401/PreShowSystem:<path>`), with imports switched to relative and call shapes adapted as each task says.

**Tech Stack:** Python 3.12.6, FastAPI 0.165.1, uvicorn 0.55.0, httpx 0.29.0, anthropic 2.17.0, google-genai 3.7.0, python-dotenv 1.2.4, maigret 0.6.7, holehe 1.61, truststore 0.10.5, pytest 9.2.0, pytest-asyncio 1.5.0 (`asyncio_mode = auto`), respx 0.23.1. Added in Task 3: anyio 4.16.0, tzdata 2026.6. numint is installed from `git+https://github.com/whoamitang/numint@9186c35ad0836e8094bfa1a0e264fe6e01a82823` into its own venv under `tools/`. GHunt is installed the same way, on the laptop only.

**Spec:**
- `docs/superpowers/specs/2026-12-09-port-v2-onto-scanner-design.md` (D1–D10, binding, wins over everything)
- `docs/superpowers/specs/2026-12-09-port-v2-onto-scanner-map.md` (the "map": plug-in points, bugs B1–B14, slices P1–P15)
- Feature behavior: the v2 design doc `git show amirb401/PreShowSystem:docs/superpowers/specs/2026-12-05-osint-exposure-scanner-design.md`

## Global Constraints

- Precedence: design doc D1–D10 > map > v2 doc. Nothing build/scanner has today is removed unless a D-decision says so.
- Evidence letters: keep G A E B I F S R(Lens) L(LinkedIn) and P (portrait image blocks). New: `phone`→**N** (numint), `gravatar`→**V**, `wayback`→**W**, `google_account`→**H**.
- Event names keep build/scanner's field names (`items`, `sensitive_count`). There is exactly one `phone` event per scan. New events: `habits` (fields spread at top level), `archive {items}`.
- D3: AI vars (`AI_PROVIDER, ANTHROPIC_API_KEY, ANTHROPIC_MODEL, ANTHROPIC_BASE_URL, GEMINI_API_KEY, GEMINI_MODEL, GEMINI_BASE_URL`) come only from the `.env` file when one exists, and from `os.environ` only when no `.env` exists (Render). `load_dotenv(path, override=True)`.
- D3: client hosts are pinned. Anthropic `base_url="https://api.anthropic.com"`. Gemini `vertexai=False` with `HttpOptions(base_url="https://generativelanguage.googleapis.com/")`. These change only if the AI-var source above sets them explicitly. Base URLs are never settable through BYOK. BYOK request keys still win.
- Tool subprocesses (Maigret, numint, GHunt) get `tools.clean_env()`: only a keep-list of variables, never a name containing KEY/TOKEN/SECRET/PASSWORD, plus `PYTHONIOENCODING=utf-8`. They run Popen-in-thread and are killed on timeout and on cancel.
- Failed source notes are only `"error"` / `"timeout"` / a fixed Hebrew string. They never contain exception text. Logs hold at most `mask_phone(...)`, counts and `type(e).__name__`.
- Third-party pages are never scrape or archive targets: Lens matches (`via="photo_match"`), LinkedIn mentions (`via="mention"`) and Maigret recursive hits (`via="derived"`).
- D1: when the exact Instagram handle is filled, it is the ONLY Instagram account scraped or archived. When it is empty, the picker plus typed usernames decide, as today.
- D2: collection deadline `DEADLINE_S = 210`. Whole-scan cap `TOTAL_DEADLINE_S = 300`. Follow-ups start as soon as a qualifying URL arrives (Task 14). Maigret runs `--top-sites 500 --timeout 10 --enrich` with recursion on, tool timeout 120 s.
- D2 timeouts (s): google 15, email 60 (holehe total 50), accounts 125, breaches 15, phone 45 (numint tool 40), gravatar 10, instagram 120, facebook 120, photos 50, linkedin 30, wayback 20 (CDX total 18, per URL 15), google_account 60.
- Caps: IG 2, FB 1, LinkedIn 1, Lens 2 photos / 30 matches, candidates 6, Wayback 5 URLs, relations 5 facts, holehe concurrency 20.
- D4: GHunt runs only on the laptop. `settings.hosted` → skipped with a note. numint and Maigret run everywhere, including Render.
- D5: anything that triggers scraping or archiving uses a strict token match (`name_matches`) on the Hebrew OR English name. The fuzzy `name_score >= 0.85` is used only for the "כנראה שלך" badge and its ordering.
- D6: sensitive accounts and breaches go to the frontend by name, in a separate `sensitive_items` field. The page shows them only in `<details id="sensWrap">` "⚠️ מידע רגיש", closed by default and hidden in print/PDF. The AI receives only one generic count line, never a sensitive site name.
- D7: relations is on everywhere. Its facts must cite existing evidence whose ID starts with I, F, V or H and whose `via` is not `"derived"` (never someone else's post). At most 5 relations facts. A partner is always "בן/בת זוג". Relatives' accounts are never scraped.
- D8: one merged phone section. numint `registered == "yes"` sites also appear in accounts as `certain: True`.
- D9: the Claude path uses `max_tokens=16000`, `output_config={"effort": "medium"}`, `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`. `stop_reason == "refusal"` gives an `error` event. Gemini keeps `thinking_level="low"`.
- D10: `ENABLE_GRAVATAR` and `ENABLE_WAYBACK` default to true everywhere.
- Frontend: build/scanner DOM helpers only (`el`, `link`, `safeUrl`, `textContent`). `innerHTML` count in `static/index.html` stays 0. Every new section id goes into both `resetReport()` arrays.
- Nothing is persisted. Links in the report come only from collected evidence URLs (sensitive items show names only, no links).
- Each task ends with `pytest -q` fully green and no live network calls. Never read or print `.env` or `backup.txt`.

## Review Focus

1. A shell `ANTHROPIC_BASE_URL` / `GEMINI_API_KEY` / `GOOGLE_GENAI_USE_VERTEXAI` on the owner's laptop silently wins over `.env` and sends a personal or BYOK key to the work proxy. Pinned by Task 1 `test_shell_env_ignored_when_dotenv_exists` and `test_gemini_client_pinned_not_vertex`.
2. A sensitive site name reaches the AI prompt or the printed PDF. Pinned by Task 7 `test_sensitive_names_never_reach_ai` and `test_sensitive_section_closed_and_not_printed`.
3. A third-party URL (a Lens match, a LinkedIn mention, a derived Maigret hit, or another IG account when the exact handle is set) becomes a scrape or archive target. Pinned by Task 4 `test_lens_and_mention_urls_never_scraped`, Task 8 `test_derived_ig_never_scraped`, Task 13 `test_archive_never_third_party` and `test_archive_exact_handle_only`.
4. `uvicorn --reload` on Windows (SelectorEventLoop) breaks every tool, or a cancelled scan leaves Maigret running. Pinned by Task 2 `test_run_tool_under_selector_loop` and `test_run_tool_cancel_kills`.
5. A closed browser tab (Starlette anyio cancel) skips cleanup, so the temp dir and HTTP client leak, or a stubborn task hangs the stream. Pinned by Task 9 `test_anyio_cancel_scope_cleans_up` and `test_cancel_wait_is_bounded`.

---

### Task 1: Config and AI-client safety (P1)

**Files:**
- Modify: `app/config.py`, `app/analyze.py` (`_text_stream`, `_gemini_text_stream`)
- Create: `tests/test_config.py`
- Modify tests: `tests/test_provider.py` (`test_settings_read_provider`, `test_gemini_call_config`), `tests/test_byok.py` (`test_access_codes_parse`). Both currently stub `config.load_dotenv` with a no-arg lambda. Rewrite them to write a tmp `.env` and monkeypatch `config._env_path`.

**Interfaces:**
- Produces: `config._env_path() -> str` (returns `find_dotenv(usecwd=True)`, `""` when none). `config.AI_VARS: tuple[str, ...]` (the 7 names in Global Constraints). `config._flag(name: str, default: bool = True) -> bool`. New `Settings` fields: `anthropic_base_url: str = "https://api.anthropic.com"`, `gemini_base_url: str = "https://generativelanguage.googleapis.com/"`. `USER_KEY_FIELDS` is unchanged.

- [ ] **Step 1: Write failing tests** in `tests/test_config.py` (helper `def write_env(tmp_path, text) -> str` returns the path):

```python
def test_shell_env_ignored_when_dotenv_exists(monkeypatch, tmp_path):
    p = write_env(tmp_path, "AI_PROVIDER=anthropic\nANTHROPIC_API_KEY=file-key\n")
    monkeypatch.setattr(config, "_env_path", lambda: p)
    for k, v in {"ANTHROPIC_BASE_URL": "https://work-proxy", "ANTHROPIC_MODEL": "work-model",
                 "GEMINI_API_KEY": "work-gem", "AI_PROVIDER": "gemini"}.items():
        monkeypatch.setenv(k, v)
    config.get_settings.cache_clear(); s = config.get_settings(); config.get_settings.cache_clear()
    assert (s.ai_provider, s.anthropic_api_key, s.anthropic_model) == ("anthropic", "file-key", "claude-sonnet-5-5")
    assert s.anthropic_base_url == "https://api.anthropic.com" and s.gemini_api_key == ""

def test_env_used_when_no_dotenv(monkeypatch):  # Render
    monkeypatch.setattr(config, "_env_path", lambda: "")
    monkeypatch.setenv("AI_PROVIDER", "Gemini"); monkeypatch.setenv("GEMINI_API_KEY", "g")
    ...; assert s.ai_provider == "gemini" and s.gemini_api_key == "g" and s.gemini_model == "gemini-3.5-flash"

def test_dotenv_overrides_non_ai_shell_vars(monkeypatch, tmp_path):  # override=True
    # .env TOKEN_SECRET=fromfile, shell TOKEN_SECRET=fromshell -> s.token_secret == "fromfile"

def test_byok_cannot_set_base_url():
    s = request_settings(Settings(), {"anthropic_base_url": "https://evil", "gemini_api_key": "u"})
    assert s.anthropic_base_url == "https://api.anthropic.com" and s.gemini_api_key == "u"

async def test_anthropic_client_pinned(monkeypatch):  # FakeAsyncAnthropic(**kw) records kw; stream raises after recording
    # monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://work-proxy"); consume analyze._text_stream(Settings(anthropic_api_key="k"), [])
    assert captured == {"api_key": "k", "base_url": "https://api.anthropic.com"}

async def test_gemini_client_pinned_not_vertex(monkeypatch):
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true"); monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "https://x")
    # FakeClient(**kw) records kw
    assert kw["vertexai"] is False and kw["api_key"] == "g"
    assert kw["http_options"].base_url == "https://generativelanguage.googleapis.com/"
```

- [ ] **Step 2: Run** `pytest tests/test_config.py tests/test_provider.py tests/test_byok.py -q`. Expected: FAIL (`_env_path` missing, no base-URL fields, client kwargs differ).
- [ ] **Step 3: Implement.** In `get_settings()`: `path = _env_path()`, `load_dotenv(path, override=True)` when path is set, `file_vals = dotenv_values(path) if path else None`. AI var reader `ai = lambda k: (file_vals.get(k) or "") if file_vals is not None else os.getenv(k, "")`, stripped. All other vars keep `os.getenv`. `_text_stream`: `anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key, base_url=settings.anthropic_base_url)` (drop `or None`). `_gemini_text_stream`: `genai.Client(api_key=settings.gemini_api_key, vertexai=False, http_options=gtypes.HttpOptions(base_url=settings.gemini_base_url))`. Update the `FakeClient.__init__` in `test_gemini_call_config` to `(self, **kw)`.
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `fix: AI settings from .env only when present, pin Anthropic/Gemini hosts (B1-B3, D3)`

---

### Task 2: Tool runner and Maigret on it (P2)

**Files:**
- Create: `app/tools.py`, `tests/test_tools.py` (adapt v2's 12 tests), `scripts/setup_tools.ps1` (copy from v2)
- Modify: `app/config.py` (fields `maigret_cmd`, `numint_cmd`, `ghunt_cmd: str = ""`, read from `MAIGRET_CMD` / `NUMINT_CMD` / `GHUNT_CMD`), `app/sources/maigret_src.py`, `tests/test_maigret.py`
- `.gitignore` already contains `tools/`. Keep it (B13: verify only).

**Interfaces:**
- Produces: `tools.clean_env() -> dict[str, str]`. `tools.resolve_cmd(configured: str, name: str) -> list[str] | None`. `async tools.run_tool(argv: list[str], timeout_s: float, cwd: Path | None = None) -> tuple[int, str, str]` (raises `asyncio.TimeoutError` on timeout, re-raises `CancelledError`, child killed in both cases). `tools.extract_json(text: str) -> dict | list` (raises `ValueError`). `maigret_src.run(inp, settings, tmp_dir: Path, timeout: float = 115) -> SourceResult` keeps its signature. Maigret imports the module (`from .. import tools`) so tests can monkeypatch `tools.run_tool` / `tools.resolve_cmd`.

- [ ] **Step 1: Write failing tests.** Port v2 `tests/test_tools.py` (all 12, with `resolve_cmd` local paths parametrized by OS) and add:

```python
def test_run_tool_under_selector_loop():
    loop = asyncio.SelectorEventLoop()
    try:
        code, out, _ = loop.run_until_complete(run_tool([sys.executable, "-c", "print('ok')"], 10))
    finally:
        loop.close()
    assert code == 0 and out.strip() == "ok"

def test_clean_env_posix_keep_list(monkeypatch):
    monkeypatch.setenv("HOME", "/h"); monkeypatch.setenv("LANG", "C.UTF-8"); monkeypatch.setenv("APIFY_TOKEN", "x")
    env = clean_env(); assert env["HOME"] == "/h" and env["LANG"] == "C.UTF-8" and "APIFY_TOKEN" not in env

def test_resolve_cmd_posix_local(tmp_path, monkeypatch):  # tools/<n>/bin/<n> when os.name != "nt"

async def test_maigret_uses_tool_runner(monkeypatch, tmp_path, settings):  # env safety itself: test_run_tool_no_keys
    seen = {}
    async def fake_run(argv, timeout_s, cwd=None):
        seen["argv"] = argv; return 0, "", ""
    monkeypatch.setattr(tools, "run_tool", fake_run)
    await maigret_src.run(ScanInput(usernames=["dl"]), settings, tmp_path, timeout=5)
    assert "--top-sites" in seen["argv"] and "dl" in seen["argv"]

async def test_maigret_falls_back_to_python_module(monkeypatch, tmp_path, settings):
    monkeypatch.setattr(tools, "resolve_cmd", lambda c, n: None)  # argv starts [sys.executable, "-m", "maigret"]
```

Rewrite the 4 existing `test_maigret.py` tests to use a fake `tools.run_tool` that copies `tests/fixtures/maigret_simple.json` to `<--folderoutput>/report_<u>_simple.json`.
- [ ] **Step 2: Run** `pytest tests/test_tools.py tests/test_maigret.py -q`. Expected: FAIL (`app.tools` missing).
- [ ] **Step 3: Implement** `app/tools.py`. Copy v2 `clean_env`, `resolve_cmd`, `extract_json`. Keep-list = v2 Windows names + `HOME, LANG, LC_ALL, TMPDIR`. Local path is `tools/<n>/Scripts/<n>.exe` on `os.name == "nt"`, else `tools/<n>/bin/<n>`. `run_tool` replaces v2's asyncio subprocess with:

```python
proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        env=clean_env(), cwd=str(cwd) if cwd else None)
try:
    out, err = await asyncio.to_thread(proc.communicate, None, timeout_s)
except subprocess.TimeoutExpired:
    proc.kill(); await asyncio.to_thread(proc.communicate); raise asyncio.TimeoutError from None
except BaseException:
    proc.kill(); raise
return proc.returncode or 0, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
```

In `maigret_src`: delete `_run_maigret`. Use `cmd = tools.resolve_cmd(settings.maigret_cmd, "maigret") or [sys.executable, "-m", "maigret"]`. Argv: `[*cmd, u, "--json", "simple", "--top-sites", str(TOP_SITES), "--timeout", "7", "--no-progressbar", "--no-color", "--folderoutput", str(tmp_dir / "maigret" / u)]` through `tools.run_tool(argv, timeout)`. Parsing and evidence stay as they are (Task 8 expands them).
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: shared tool runner (clean env, Popen-in-thread, kill on cancel); Maigret uses it (B4, B13, B14)`

---

### Task 3: Hardening basics (P3)

**Files:**
- Modify: `app/main.py` (`SecurityHeaders`, quiet-logger list), `requirements.txt`, `tests/test_api.py`
- Create: `requirements-dev.txt`

**Interfaces:**
- Produces: `main.MAX_BODY_BYTES = 2_000_000`. Runtime `requirements.txt` without pytest/pytest-asyncio/respx, plus `anyio==4.16.0` and `tzdata==2026.6`. `requirements-dev.txt` = `-r requirements.txt` + `pytest==9.2.0`, `pytest-asyncio==1.5.0`, `respx==0.23.1`.

- [ ] **Step 1: Write failing tests** in `tests/test_api.py`:

```python
def test_large_body_rejected(client):
    r = client.post("/api/analyze", content=b"x", headers={"content-length": str(main.MAX_BODY_BYTES + 1)})
    assert r.status_code == 413 and r.headers["cache-control"] == "no-store" and r.headers["x-frame-options"] == "DENY"
def test_normal_body_passes(client): assert client.post("/api/login", json={"code": "pw"}).status_code == 200
def test_google_genai_logger_quiet(): assert logging.getLogger("google_genai").level == logging.WARNING
def test_requirements_split():
    run = Path("requirements.txt").read_text(); dev = Path("requirements-dev.txt").read_text()
    assert "pytest" not in run and "anyio==4.16.0" in run and "tzdata==2026.6" in run and "-r requirements.txt" in dev
```

- [ ] **Step 2: Run** `pytest tests/test_api.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** In `SecurityHeaders.__call__`, for `http` scopes whose `content-length` header is greater than `MAX_BODY_BYTES` (or not an int), send a JSON 413 `{"error": "הבקשה גדולה מדי"}` through `send_with_headers` without calling the app. Add `"google_genai"` to the quiet loop.
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: request body size guard, runtime/dev requirements split, anyio+tzdata pins (B11)`

---

### Task 4: Evidence plumbing and third-party ownership fix (P4)

**Files:**
- Modify: `app/evidence.py`, `app/analyze.py` (`clean_line` source regex), `app/prompt.py` (`_VIA_HE`), `app/sources/lens.py`, `app/sources/linkedin.py`
- Tests: `tests/test_evidence.py`, `tests/test_analyze.py`, `tests/test_lens.py`, `tests/test_linkedin.py`, `tests/test_pipeline.py`

**Interfaces:**
- Produces: `PREFIX` gains `"phone": "N", "gravatar": "V", "wayback": "W", "google_account": "H"`. Non-strong vias `"derived"`, `"photo_match"`, `"mention"` (rank 0 in `_VIA_RANK`, not in `STRONG_VIA`). `EvidenceStore.has_strong_url(url: str) -> bool`. In `EvidenceStore.add`, merging keeps `meta["likely_you"] = old or new` (OR-merge, never overwritten by False). `_VIA_HE` adds `derived: "שם משתמש שנמצא דרך חשבון אחר"`, `photo_match: "התאמת תמונה באתר אחר"`, `mention: "דף שמזכיר את המשתמש"`.

- [ ] **Step 1: Write failing tests**

```python
def test_new_prefixes():
    s = EvidenceStore(); s.add([ev("phone", ""), ev("gravatar", "https://g/1"), ev("wayback", "https://w/1"), ev("google_account", "")])
    assert [e.id for e in s.all()] == ["N1", "V1", "W1", "H1"]
def test_likely_you_or_merge():
    s = EvidenceStore(); s.add([ev("accounts", "https://x.com/a", via="username", meta={"likely_you": True})])
    s.add([ev("accounts", "https://x.com/a", via="username", meta={"likely_you": False})])
    assert s.all()[0].meta["likely_you"] is True
def test_has_strong_url():  # provided -> True; photo_match / mention / derived / name -> False; unknown -> False
def test_source_prefix_stripped_any_letter():
    assert clean_line('{"type":"fact","text":"t","source":"[V2] – Gravatar"}', EvidenceStore())["source"] == "Gravatar"
async def test_lens_evidence_is_photo_match(...):   # every r.evidence via == "photo_match"
async def test_linkedin_mentions_not_provided(...): # profile via "provided", mentions via "mention"
async def test_lens_and_mention_urls_never_scraped(settings):
    photos = SourceResult("photos", "done", [ev("photos", "https://www.facebook.com/someone.else", via="photo_match")], 1, extra={"matches": []})
    li = SourceResult("linkedin", "done", [ev("linkedin", "https://www.instagram.com/other_person/", via="mention")], 1, extra={"profile": None, "mentions": []})
    # run with confirmed linkedin + own IG pic so both stages run
    assert all("someone.else" not in u for c in calls.get("facebook", []) for u in c["urls"])
    assert all("other_person" not in u for c in calls.get("instagram", []) for u in c["urls"])
```

- [ ] **Step 2: Run** `pytest tests/test_evidence.py tests/test_analyze.py tests/test_lens.py tests/test_linkedin.py tests/test_pipeline.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Make the regex in `clean_line` `^\[?[A-Z]\d+\]?\s*[–\-:]?\s*` (case-insensitive). In `lens.run`, set evidence `via="photo_match"`. In `linkedin.run`, set mentions to `via="mention"`. Check `birthday`, `portrait_photos` and `phone_checks.text_exposure`: they filter on source `instagram`/`facebook`/`google`, so they need no change. A test asserts this.
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `fix: Lens matches and LinkedIn mentions are never scrape targets; new evidence letters N/V/W/H (B9a)`

---

### Task 5: Exact Instagram handle override (D1)

**Files:**
- Modify: `app/inputs.py`, `app/pipeline.py`, `static/index.html`
- Tests: `tests/test_inputs.py`, `tests/test_pipeline.py`, `tests/test_api.py`; create `tests/test_frontend.py` (static-text assertions on `static/index.html`)

**Interfaces:**
- Produces: `ScanInput.instagram: str = ""`. It goes into the token through `asdict`, and old tokens still load. `inputs.normalize_handle(raw) -> str` returns `""` when invalid (same `_USERNAME_RE`, URL and `@` handling as `normalize_usernames`). `pipeline.stage1_instagram(inp: ScanInput, conf_ig: list[str]) -> list[str]`.

- [ ] **Step 1: Write failing tests**

```python
def test_instagram_handle_parsed():
    assert parse_scan_input({"consent": True, "instagram": "https://instagram.com/Dana.Levi/"}).instagram == "Dana.Levi"
    assert parse_scan_input({"consent": True, "instagram": "@-bad"}) raises ValueError  # only identifier, invalid
def test_stage1_instagram_exact_wins():
    inp = ScanInput(usernames=["dl"], instagram="dana.real")
    assert pipeline.stage1_instagram(inp, ["https://www.instagram.com/picked/"]) == ["https://www.instagram.com/dana.real/"]
def test_stage1_instagram_without_exact_unchanged():
    assert pipeline.stage1_instagram(ScanInput(usernames=["dl"]), ["https://www.instagram.com/picked/"]) == \
        ["https://www.instagram.com/picked/", "https://www.instagram.com/dl/"]
async def test_exact_handle_blocks_discovered_ig(settings):  # google returns instagram.com/other via "phone"
    assert [c["urls"] for c in calls["instagram"]] == [["https://www.instagram.com/dana.real/"]]
def test_frontend_has_instagram_field():
    html = Path("static/index.html").read_text(encoding="utf-8")
    assert 'id="instagram"' in html and '"instagram"' in html.split("const fields")[1][:200] and html.count("innerHTML") == 0
```

- [ ] **Step 2: Run** `pytest tests/test_inputs.py tests/test_pipeline.py tests/test_frontend.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** `parse_scan_input`: `instagram = normalize_handle(body.get("instagram"))`, which counts toward "at least one identifier". `stage1_instagram`: when `inp.instagram` is set, return `[f"https://www.instagram.com/{inp.instagram}/"]`. Otherwise use the current Stage-1 merge (confirmed first, then typed, cap `IG_CAP`). Stage 2 sets `more_ig = []` when `inp.instagram`. Frontend: add an optional input `id="instagram"` labeled "שם המשתמש המדויק שלך באינסטגרם (לא חובה — אם תמלאו, רק החשבון הזה ייסרק)" to the `fields` list. `runScan` drops instagram.com URLs from `confirmed` when it is filled. The server enforces this rule anyway.
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: optional exact Instagram handle overrides picker and discovery (D1)`

---

### Task 6: Gravatar source (P5)

**Files:**
- Create: `app/sources/gravatar.py` (copy v2, relative imports), `tests/test_gravatar.py` (v2's 6 tests), `tests/fixtures/gravatar.json` (copy)
- Modify: `app/config.py` (`enable_gravatar: bool = True` ← `_flag("ENABLE_GRAVATAR")`), `app/pipeline.py`, `app/prompt.py`, `static/index.html`, `tests/test_pipeline.py` (`make_sources` gains `"gravatar"`)

**Interfaces:**
- Consumes: `PREFIX["gravatar"]="V"` (Task 4).
- Produces: `gravatar.run(inp, settings, client) -> SourceResult` key `"gravatar"`. Evidence `via="email"`. `extra={"accounts": [{site, url, certain: True}]}`. `pipeline.ACCOUNT_KEYS = ("accounts", "email", "gravatar")`. Tasks 8 and 11 extend this tuple. `acc_sensitive` becomes a dict keyed by any `ACCOUNT_KEYS` member. `TIMEOUTS["gravatar"]=10`. `DEFAULT_SOURCES["gravatar"] = lambda c: gravatar.run(c["inp"], c["settings"], c["client"])`. It joins the Stage-1 start tuple. `_ORDER` gains `"gravatar"` after `"email"`.

- [ ] **Step 1: Write failing tests.** v2 tests plus:

```python
async def test_gravatar_verified_ig_feeds_stage2(settings):
    g = SourceResult("gravatar", "done", [ev("gravatar", "https://www.instagram.com/dana_gv/", via="email")], 1,
                     extra={"accounts": [{"site": "Instagram", "url": "https://www.instagram.com/dana_gv/", "certain": True}]})
    # INP without usernames; assert ["https://www.instagram.com/dana_gv/"] in [c["urls"] for c in calls["instagram"]]
    # and the accounts event items include site "Instagram"
async def test_gravatar_disabled_skips():  # Settings(enable_gravatar=False) -> SkipSource
def test_prompt_legend_v(): assert "V = " in SYSTEM_PROMPT
def test_frontend_label(): assert 'gravatar: "Gravatar"' in html
```

- [ ] **Step 2: Run** `pytest tests/test_gravatar.py tests/test_pipeline.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the wiring above. In `result_events`, use `if r.key in ACCOUNT_KEYS and r.state == "done"`. Add the legend line `- V = פרופיל Gravatar של המייל וחשבונות שאומתו בו`. Add `SOURCES.gravatar`.
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: Gravatar source, on by default (D10)`

---

### Task 7: holehe hardening, sensitive merge and the sensitive section (P6 + D6)

**Files:**
- Modify: `app/sensitive.py`, `app/sources/holehe_src.py`, `app/sources/hibp.py`, `app/pipeline.py`, `app/analyze.py`, `app/prompt.py`, `static/index.html`
- Tests: `tests/test_sensitive.py`, `tests/test_holehe.py`, `tests/test_hibp.py`, `tests/test_pipeline.py`, `tests/test_analyze.py`, `tests/test_frontend.py`

**Interfaces:**
- Produces:
  - `sensitive.is_sensitive(site_name: str, tags: list[str] | str | None = None) -> bool`. Normalization: strip a TLD matching `\.(co\.il|com|net|org|io|co|il|app)$`, then `re.sub(r"[^a-z0-9]", "", ...)`. The name set is build/scanner's list plus `parler` and `babeshows`.
  - Source contract (holehe, hibp, Maigret in Task 8, numint in Task 11): a sensitive hit adds **no evidence**. It adds `extra["sensitive_items"]: list[{"site": str, "source": str}]` (hibp also `"date": "YYYY"`) and keeps `extra["sensitive_count"]`.
  - `holehe_src`: `CONCURRENCY = 20`, `TOTAL_TIMEOUT_S = 50`, `_tag_for(fn) -> str` (`porn`→`adult`, `medical`→`medical`), timeout note `"בדיקת המייל הופסקה מפאת זמן; מוצגות תוצאות חלקיות"`. `parse_phone_leaks` is kept and also uses the tag.
  - Events: `accounts {items, sensitive_count, sensitive_items}` and `breaches {items, sensitive_count, sensitive_items}`.
  - `analyze.stream_findings(store, images, inp, settings, photos=(), sensitive_count: int = 0)`, `prompt.build_user_content(store, images, inp, photos=(), sensitive_count: int = 0)`. The pipeline passes the sum of all sensitive counts.

- [ ] **Step 1: Write failing tests**

```python
def test_sensitive_normalized(): assert is_sensitive("Adult-Friend-Finder") and is_sensitive("plenty of fish") and is_sensitive("parler.com") and not is_sensitive("github")
async def test_holehe_sensitive_by_category(monkeypatch):  # module named "x" in holehe.modules.porn.x -> sensitive_items == [{"site": "x", "source": "email"}], no evidence named x
async def test_holehe_timeout_partial(monkeypatch):  # TOTAL_TIMEOUT_S=0.2, one fast module + one sleeping -> state done, note contains "חלקיות", fast site kept
async def test_hibp_sensitive_not_in_evidence(respx_mock, settings, client):  # IsSensitive breach -> no Evidence, sensitive_items[0]["site"] == its Title
async def test_sensitive_names_never_reach_ai(settings):
    email = SourceResult("email", "done", [], 0, extra={"accounts": [], "sensitive_count": 1,
                         "sensitive_items": [{"site": "tinder", "source": "email"}]})
    seen = {}
    async def an(store, images, inp, settings, **kw):
        seen["content"] = json.dumps(build_user_content(store, images, inp, sensitive_count=kw["sensitive_count"]), ensure_ascii=False)
        yield {"type": "summary", "score": 3, "headline": "h"}
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=make_sources(email={"result": email})[0], analyzer=an))
    acc = [e for e in evs if e["type"] == "accounts"][-1]
    assert acc["sensitive_items"] == [{"site": "tinder", "source": "email"}] and acc["sensitive_count"] == 1
    assert "tinder" not in seen["content"].lower() and "בקטגוריה רגישה" in seen["content"]
def test_sensitive_section_closed_and_not_printed():
    html = Path("static/index.html").read_text(encoding="utf-8")
    tag = re.search(r"<details[^>]*id=\"sensWrap\"[^>]*>", html).group(0)
    assert " open" not in tag and "noprint" in tag and "⚠️ מידע רגיש" in html
    assert re.search(r"@media print\s*\{[^}]*#sensWrap[^}]*display:\s*none", html, re.S)
    assert "sensList" in html.split("function resetReport")[1].split("}")[0]
```

- [ ] **Step 2: Run** the listed test files. Expected: FAIL.
- [ ] **Step 3: Implement.** holehe keeps build/scanner's per-module `try/except` inside `async with sem`. The modules run as `asyncio.wait_for(gather(...), TOTAL_TIMEOUT_S)`; leftover tasks are cancelled and awaited in `finally`. The pipeline collects `sensitive_items` per key (`acc_sens_items[r.key]`) and passes `sensitive_count=sum(acc_sensitive.values()) + breaches_sensitive` to the analyzer. Prompt: add one line in the user content when the count is above 0: `f"נמצאו {n} חשבונות או דליפות באתרים בקטגוריה רגישה. השמות לא נמסרים לך."`. Add one system rule: if that line exists, you may add one `sensitive` fact with the generic text "יש מקור שעלול לחשוף עליך מידע אישי רגיש" and `e` empty, and never name a site. Frontend: `<details id="sensWrap" class="card sens noprint hidden"><summary>⚠️ מידע רגיש</summary>` with an explanatory `<p class="muted">` ("רק את/ה רואה את זה; לא נכלל בקובץ ה-PDF") and `<ul id="sensList">`. `renderSensitive()` merges `state.sens.accounts` and `state.sens.breaches` (site names as text, no links). Change the `accSensitive` copy to "…(מופיעים בחלק 'מידע רגיש')". Add `#sensWrap { display: none !important; }` to `@media print`. Add `sensList` / `sensWrap` to the `resetReport()` arrays.
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: sensitive sites by name in a closed, unprinted section; AI gets only a count; holehe cap + partial (D6, B12)`

---

### Task 8: Maigret expansion (P7)

**Files:**
- Modify: `app/matching.py`, `app/sources/maigret_src.py`, `app/pipeline.py`, `app/prompt.py`, `static/index.html`
- Create: `tests/fixtures/maigret/report_dana_levi_simple.json`, `tests/fixtures/maigret/report_dlevi88_simple.json` (copy from v2)
- Tests: `tests/test_matching.py`, `tests/test_maigret.py` (port v2's 12), `tests/test_pipeline.py`, `tests/test_analyze.py`

**Interfaces:**
- Consumes: `tools.run_tool/resolve_cmd` (Task 2), `has_strong_url` and likely_you OR-merge (Task 4), the sensitive contract (Task 7).
- Produces:
  - `matching.name_matches(fullname: str, names: list[str]) -> bool`: casefolded `\W+` tokens. True if every token of any one entered name is in the fullname tokens (D5).
  - `maigret_src.parse_report(data: dict, searched: str) -> list[dict]` with `{site, url, tags, fields, username}`, using v2 `_FIELD_ALIASES`. `maigret_src._read_reports(folder: Path) -> list[tuple[str, list[dict]]]` reads every `report_*_simple.json`.
  - Account dicts: `{site, url, certain: False, likely_you: bool, badge: bool, fields: dict, via_username?: str}`. `likely_you = name_matches(fullname, inp.names())`. `badge = likely_you or max(name_score(n, fullname) for n in inp.names()) >= 0.85`.
  - Evidence `via="username"` for typed usernames and `via="derived"` + `meta.via_username` for recursive ones. `meta` holds `likely_you`, `tags`, `fields`.
  - Timeout of any username gives a partial result with note `"הסריקה של Maigret הופסקה מפאת זמן; מוצגות תוצאות חלקיות"`. An `OSError` raises `RuntimeError("maigret failed to run")`. All children with a non-zero exit and no reports raise `RuntimeError("maigret exited with an error")`.
  - `pipeline.accounts_items(accounts: list[dict], store: EvidenceStore) -> list[dict]`: dedupes by `norm_url` (or `site:` + name when there is no URL). It sets `likely_you=True` (and the store evidence meta) when any `fields.links` URL other than the account's own is `store.has_strong_url`.

- [ ] **Step 1: Write failing tests.** Port v2's `test_maigret.py` (fake `run_tool` writes both fixtures into the `--folderoutput` dir) and add:

```python
def test_name_matches_hebrew_or_english():
    assert name_matches("Dana Levi", ["דנה לוי", "Dana Levi"]) and not name_matches("Dana", ["Dana Levi"])
async def test_maigret_likely_you_and_derived(fake_tool, tmp_path, settings):
    r = await maigret_src.run(ScanInput(name="דנה לוי", name_en="Dana Levi", usernames=["dlevi88"]), settings, tmp_path)
    derived = [e for e in r.evidence if e.via == "derived"]
    assert derived and all(e.meta["via_username"] == "dana_levi" for e in derived)
    assert any(a["likely_you"] for a in r.extra["accounts"])
async def test_maigret_sensitive_items_not_evidence(...):  # fixture site tagged dating -> in sensitive_items, not in evidence titles
async def test_maigret_timeout_keeps_partial(...):  # fake raises asyncio.TimeoutError after writing a report -> done, note "חלקיות"
async def test_derived_ig_never_scraped(settings):
    acc = SourceResult("accounts", "done", [ev("accounts", "https://www.instagram.com/someone_else/", via="derived")], 1, extra={"accounts": [], "sensitive_count": 0})
    assert all("someone_else" not in u for c in calls.get("instagram", []) for u in c["urls"])
def test_accounts_items_link_marks_likely_you():
    s = EvidenceStore(); s.add([ev("instagram", "https://www.instagram.com/dl/", via="provided")])
    items = pipeline.accounts_items([{"site": "GitHub", "url": "https://github.com/dl", "likely_you": False,
                                      "fields": {"links": ["https://instagram.com/dl"]}}], s)
    assert items[0]["likely_you"] is True
def test_prompt_renders_likely_you_and_via_username():  # build_user_content line contains "likely_you" and "דרך שם המשתמש dana_levi"
def test_frontend_badge(): assert "כנראה שלך" in html and "a.badge" in html
```

- [ ] **Step 2: Run** `pytest tests/test_matching.py tests/test_maigret.py tests/test_pipeline.py tests/test_analyze.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Run usernames concurrently: `asyncio.gather(*(tools.run_tool(argv_for(u), timeout) for u in inp.usernames), return_exceptions=True)`. Dedupe accounts by `(site.lower(), url.lower())`. Keep `TOP_SITES=300` and `--timeout 7` here; Task 14 raises them. Prompt `_render`-style tags: `likely_you`, `דרך שם המשתמש X`. A-legend sentence: "אם ראיה A לא מסומנת likely_you, כתוב 'ייתכן ש...' וסמן confidence low". `renderAccounts`: badge items first with the "כנראה שלך" badge. `via_username` groups are shown as "שם המשתמש X, שנמצא דרך חשבון אחר, הוביל ל-N חשבונות נוספים" (port v2 `accountItem` / `originSite` reading `o.items`).
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: Maigret fields, recursion as derived, likely_you (strict) + badge (fuzzy), partial on timeout (B5, B9b, D5)`

---

### Task 9: Pipeline hardening (P8)

**Files:**
- Modify: `app/pipeline.py`
- Tests: `tests/test_pipeline.py`

**Interfaces:**
- Produces: `pipeline.validate_result(r: SourceResult) -> None`, which raises `TypeError` on bad data. Rules:
  - `extra` is a dict.
  - `evidence` is a list of `Evidence` with `source in PREFIX` and a `str` url.
  - For `ACCOUNT_KEYS`, `accounts` is a list of dicts with a `str` url and a dict `fields` when present.
  - `sensitive_count` is an int (`bool` is rejected).
  - `places`, `private`, `timestamps`, `archive`, `breaches`, `sensitive_items` and `matches` are lists when present.
  - `phone` is a dict when present.

  `_run_one` calls it on `done` results; on failure it returns `SourceResult(key, "failed", note="error")` and logs only `type(e).__name__`. `CANCEL_WAIT_S = 5`.

- [ ] **Step 1: Write failing tests** (adapt v2 to the `ctx` dict shape):

```python
async def test_malformed_extra_fails_that_source_only(settings, caplog):
    srcs, _ = make_sources(accounts={"result": SourceResult("accounts", "done", [], 0, extra={"accounts": "oops", "sensitive_count": 0})},
                           email={"result": SourceResult("email", "done", [], 0, extra={"accounts": [], "sensitive_count": "lots"})})
    evs = await collect(pipeline.run_scan(INP, [], settings, sources=srcs, analyzer=fake_analyzer))
    for k in ("accounts", "email"):
        assert [e for e in evs if e["type"] == "source" and e["key"] == k][-1] == {"type": "source", "key": k, "state": "failed", "count": 0, "note": "error"}
    assert evs[-1] == {"type": "done"} and "oops" not in caplog.text and "lots" not in caplog.text
async def test_exception_text_never_in_events_or_logs(settings, caplog):  # B6 regression
    srcs, _ = make_sources(google={"exc": RuntimeError("sk-ant-SECRET-123")})
    evs = await collect(...); assert "SECRET" not in json.dumps(evs) and "SECRET" not in caplog.text
async def test_anyio_cancel_scope_cleans_up(settings, monkeypatch):
    # FakeClient replaces pipeline.httpx.AsyncClient (records aclose); slow accounts source records tmp_dir and CancelledError
    async with anyio.create_task_group() as tg:
        tg.start_soon(consume); await asyncio.sleep(0.05); tg.cancel_scope.cancel()
    assert not seen["tmp"].exists() and cancelled == [True] and FakeClient.instances[0].closed
async def test_cancel_wait_is_bounded(settings, monkeypatch):
    monkeypatch.setattr(pipeline, "CANCEL_WAIT_S", 0.2); monkeypatch.setattr(pipeline, "DEADLINE_S", 0.1)
    async def stubborn(ctx):
        while True:
            try: await asyncio.sleep(10)
            except asyncio.CancelledError: pass
    t = time.monotonic(); await collect(pipeline.run_scan(INP, [], settings, sources=make_sources(accounts=stubborn)[0], analyzer=fake_analyzer))
    assert time.monotonic() - t < 3
```

- [ ] **Step 2: Run** `pytest tests/test_pipeline.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Replace `async with httpx.AsyncClient(...)` with an explicit `client = httpx.AsyncClient(follow_redirects=True)`. `finally:` does `try: with anyio.CancelScope(shield=True): cancel all tasks; await asyncio.wait(tasks, timeout=CANCEL_WAIT_S) if tasks; await client.aclose()` and then, in an inner `finally:`, `tmp.cleanup()` and the "scan end" log. The deadline path in `drain()` stops awaiting cancelled tasks (they are awaited, bounded, in `finally`).
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS (including the existing `test_cancel_cleans_temp`).
- [ ] **Step 5: Commit** `fix: shielded, bounded cleanup under anyio cancel; malformed source output fails one source (B7, B8, B6 test)`

---

### Task 10: Instagram/Facebook timestamps and comments, posting habits (P9)

**Files:**
- Create: `app/habits.py` (copy v2), `tests/test_habits.py` (v2's 3 tests)
- Modify: `app/sources/instagram.py`, `app/sources/facebook.py`, `app/pipeline.py`, `app/analyze.py`, `app/prompt.py`, `static/index.html`
- Tests: `tests/test_instagram.py`, `tests/test_facebook.py`, `tests/test_pipeline.py`, `tests/test_analyze.py`; extend `tests/fixtures/ig_posts.json` with a `latestComments` array (2 items) and a full ISO `timestamp` on each post

**Interfaces:**
- Produces:
  - Instagram post `meta["comments"]: list[str]` (≤5, each `f"{ownerUsername}: {text[:150]}"`), also appended to the text as `" | comments: a / b"`. `meta["timestamp"]: str` is the full Apify timestamp. `extra["timestamps"]: list[str]`. The `date`, `caption`, `tagged`, `image` and `kind` names are unchanged.
  - Facebook `meta["timestamp"]` and `extra["timestamps"]`.
  - `habits.compute_habits(timestamps: list[str]) -> dict | None` with `{n_posts, top_days, top_hours, share}`, `MIN_POSTS = 10`, TZ `Asia/Jerusalem`.
  - Event `{"type": "habits", **habits}`.
  - `stream_findings(..., habits: dict | None = None)` and `build_user_content(..., habits: dict | None = None)`. `prompt._habits_line(habits) -> str` (copy v2).
  - `instagram.run.via_for(owner)`: a known owner maps to its via. An empty owner in a single-handle batch gets that handle's via. Anything else gets `"derived"` (never defaults to `"provided"`).

- [ ] **Step 1: Write failing tests**

```python
async def test_comments_and_timestamps(respx_mock, settings, client):
    post = ...; assert len(post.meta["comments"]) == 2 and post.meta["comments"][0].startswith("noa_levi: ")
    assert "comments: " in post.text and r.extra["timestamps"][0].startswith("2025-")
async def test_collab_post_not_provided(respx_mock, settings, client):  # ownerUsername "brand_x", via={"https://www.instagram.com/dl/": "provided"} -> post via "derived"
async def test_facebook_timestamps(respx_mock, settings, client): assert r.extra["timestamps"] and r.evidence[0].meta["timestamp"]
async def test_habits_event_and_analyzer(settings):  # instagram extra timestamps = 12 Thursday-evening ISO strings
    h = next(e for e in evs if e["type"] == "habits"); assert h["n_posts"] == 12 and h["top_days"][0] == "Thursday"
    assert seen_kw["habits"]["n_posts"] == 12
async def test_no_habits_under_10_posts(settings): assert not [e for e in evs if e["type"] == "habits"]
def test_habits_line_in_content(): assert "הרגלי פרסום" in build_user_content(EvidenceStore(), [], ScanInput(name="D"), habits=H)[-1]["text"]
def test_frontend_habits(): assert 'id="habitsWrap"' in html and "habitsWrap" in html.split("function resetReport")[1].split("}")[0]
```

- [ ] **Step 2: Run** the listed test files. Expected: FAIL.
- [ ] **Step 3: Implement.** The pipeline gathers `timestamps` from instagram/facebook `done` results. After the last collection stage, before the phone event: `habits = compute_habits(timestamps)`, `if habits: yield {"type": "habits", **habits}`, then pass `habits=habits` to the analyzer. Frontend: `habitsWrap` section "🕒 מתי את/ה מפרסם/ת", `renderHabits(o)` with `DAY_HE = {Sunday: "ראשון", …}`, and a `handle()` case.
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: Instagram comments + timestamps, posting habits; unknown post owners are not "provided" (B10)`

---

### Task 11: numint and the merged phone section (P10)

**Files:**
- Create: `app/sources/numint_src.py` (copy v2, relative imports, `from .. import tools`), `tests/test_numint.py` (v2's 5 tests), `tests/fixtures/numint_output.txt` (copy)
- Modify: `app/phone_checks.py`, `app/pipeline.py`, `app/prompt.py`, `static/index.html`, `render.yaml` (buildCommand), `tests/test_pipeline.py` (`make_sources` gains `"phone"`), `tests/test_phone_checks.py`

**Interfaces:**
- Consumes: `tools.*` (Task 2), `settings.numint_cmd` (Task 2), `PREFIX["phone"]="N"` (Task 4), `ACCOUNT_KEYS` (Task 6).
- Produces:
  - `numint_src.run(inp, settings) -> SourceResult` key `"phone"`, with `SOURCE_TIMEOUT_S = 40` and `extra={"phone": {line_type, carrier, formats, sites}, "accounts": [...certain True]}`. `numint_src.SITE_URLS` and `parse_numint(data) -> dict` are unchanged from v2. Not installed raises `SkipSource("numint לא מותקן")`. No phone raises `SkipSource("לא הוזן מספר טלפון")`.
  - `phone_checks.numint_items(numint: dict | None) -> list[dict]`:
    - `registered == "yes"` → `{"kind": "registered", "where": site, "url": SITE_URLS.get(site, ""), "detail": f"המספר שלך מקושר לחשבון ב-{site}"}`
    - `unknown` / `rate_limited` → `{"kind": "unchecked", "where": site, "url": "", "detail": f"לא הצלחנו לבדוק את {site}"}`
    - `no` → omitted.
  - `ACCOUNT_KEYS` gains `"phone"`. `TIMEOUTS["phone"]=45`. `_ORDER` gains `"phone"`.
  - The single phone event is `{"type": "phone", "items": text_exposure + partial_items + breach_items + numint_items, "line": {"carrier", "line_type"}}`. `line` is present only when numint was `done`.

- [ ] **Step 1: Write failing tests**

```python
def test_numint_items():
    items = numint_items({"sites": [{"site": "instagram", "registered": "yes", "hint": None},
                                    {"site": "amazon", "registered": "rate_limited", "hint": None},
                                    {"site": "snapchat", "registered": "no", "hint": None}]})
    assert [(i["kind"], i["where"]) for i in items] == [("registered", "instagram"), ("unchecked", "amazon")]
    assert items[0]["url"] == "https://www.instagram.com/"
async def test_one_merged_phone_event(settings):
    phone = SourceResult("phone", "done", [ev("phone", "", via="phone")], 1, extra={"phone": {"carrier": "Partner", "line_type": "mobile", "formats": [], "sites": [{"site": "instagram", "registered": "yes", "hint": None}]}, "accounts": [{"site": "instagram", "url": "https://www.instagram.com/", "certain": True}]})
    phs = [e for e in evs if e["type"] == "phone"]
    assert len(phs) == 1 and phs[0]["line"] == {"carrier": "Partner", "line_type": "mobile"} and phs[0]["items"][-1]["kind"] == "registered"
    assert any(a["site"] == "instagram" and a["certain"] for a in [e for e in evs if e["type"] == "accounts"][-1]["items"])
async def test_numint_garbage_fails(monkeypatch): ...  # v2: output without JSON -> pipeline state failed, note "error"
def test_render_installs_numint(): assert "whoamitang/numint@9186c35ad0836e8094bfa1a0e264fe6e01a82823" in Path("render.yaml").read_text()
def test_frontend_phone_kinds(): assert '"registered"' in html and '"unchecked"' in html and 'phone: "מספר הטלפון"' in html
```

- [ ] **Step 2: Run** the listed test files. Expected: FAIL.
- [ ] **Step 3: Implement.** `phone_extra["numint"]` is set from `r.extra["phone"]` on a `done` phone result. Add the "phone" key to the Stage-1 start tuple (it skips itself without a phone number). Prompt legend: `- N = מידע על מספר הטלפון: ספק, סוג קו ואתרים שהמספר רשום בהם`. Guidance: "כל מי שיש לו את המספר יכול לגלות שיש לך חשבון ב-X; המלץ לכבות 'מציאה לפי מספר טלפון' בהגדרות הפרטיות". `render.yaml` buildCommand: `pip install -r requirements.txt && python -m venv tools/numint && tools/numint/bin/pip install "git+https://github.com/whoamitang/numint@9186c35ad0836e8094bfa1a0e264fe6e01a82823"`. `renderPhone(o)`: optional `o.line` header "ספק: X · סוג קו: Y (לפי הקידומת; ייתכן שהמספר הועבר)". `registered` items render as a link to `url`. `unchecked` items render muted.
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: numint phone registrations merged into the one phone section and accounts (D4, D8)`

---

### Task 12: People around you and the Claude settings (P11)

**Files:**
- Modify: `app/analyze.py`, `app/prompt.py`, `static/index.html`
- Tests: `tests/test_analyze.py`, `tests/test_provider.py`

**Interfaces:**
- Consumes: evidence letters I/F/V/H (Task 4), Instagram comments (Task 10).
- Produces:
  - `CATEGORIES` gains `"relations"`. `analyze.RELATION_PREFIXES = ("I", "F", "V", "H")`, `MAX_RELATIONS = 5`, `MAX_TOKENS = 16000`.
  - `analyze.REFUSAL_MESSAGE = "הניתוח נעצר לפני שהסתיים. הרשימות למטה עדיין נכונות. נסו שוב."`
  - `class AnalysisRefused(Exception)`: raised by `_text_stream` after the stream ends when `(await stream.get_final_message()).stop_reason == "refusal"`. `stream_findings` turns it into `{"type": "error", "text": REFUSAL_MESSAGE}`.
  - `clean_line` drops a `relations` fact unless ALL hold: its upper-cased `e` starts with a `RELATION_PREFIXES` letter; `store.get(e)` exists; and that evidence's `via` is not `"derived"` (posts owned by someone else, e.g. collab posts from Task 10's B10 fix, never feed relations). `stream_findings` keeps the first 5 relations facts and drops the rest. All rules hold for both providers.

- [ ] **Step 1: Write failing tests**

```python
def test_relations_only_from_own_profiles():
    store = EvidenceStore()
    store.add([ev("instagram", "https://www.instagram.com/p/a/", via="provided"),   # I1
               ev("facebook", "https://facebook.com/me/posts/1", via="username"),   # F1
               ev("gravatar", "https://gravatar.com/me", via="email"),              # V1
               ev("instagram", "https://www.instagram.com/p/collab/", via="derived")])  # I2: someone else's post
    for e in ("G1", "A1", "E1", "R1", "L1", "W1", "N1", "", "I9", "I2"):
        assert clean_line(f'{{"type":"fact","category":"relations","text":"t","e":"{e}"}}', store) is None
    for e in ("I1", "F1", "V1"):
        assert clean_line(f'{{"type":"fact","category":"relations","text":"t","e":"{e}"}}', store)["category"] == "relations"
async def test_relations_capped_at_5_both_providers(monkeypatch):  # fake stream yields 7 relations lines (e="I1") -> 5 kept, for ai_provider anthropic and gemini
async def test_refusal_gives_error(monkeypatch):  # fake _text_stream raises AnalysisRefused after one tip -> [tip, {"type": "error", "text": REFUSAL_MESSAGE}]
async def test_claude_call_settings(monkeypatch):  # fake client records stream kwargs
    assert kw["max_tokens"] == 16000 and kw["output_config"] == {"effort": "medium"}
    assert kw["betas"] == ["server-side-fallback-2026-07-01"] and kw["fallbacks"] == "default"
def test_prompt_relations_rules():
    assert "relations" in SYSTEM_PROMPT and "בן/בת זוג" in SYSTEM_PROMPT and "I, F, V או H" in SYSTEM_PROMPT
def test_frontend_relations_cat(): assert 'relations: ["👨‍👩‍👧", "אנשים סביבך"]' in html
```

- [ ] **Step 2: Run** `pytest tests/test_analyze.py tests/test_provider.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Copy v2's "אנשים סביבך" block, with the allowed IDs changed to "I, F, V או H" and the forbidden list changed to "G, A, E, B, L, R, N או W". Add `relations` to the fact JSON category list. Add the portrait rule "ב-life אל תחזור על שמות שכבר הופיעו בממצאי relations". Keep build/scanner's portrait, birthday and L/R/P text. Gemini `max_output_tokens` stays 8000.
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: people around you (own I/F/V/H evidence only, cap 5), Claude effort/tokens/refusal (D7, D9)`

---

### Task 13: Wayback and the archive section (P12)

**Files:**
- Create: `app/sources/wayback.py` (copy v2; `TOTAL_TIMEOUT = 18.0`), `tests/test_wayback.py` (v2's 9 tests), `tests/fixtures/wayback_cdx.json` (copy)
- Modify: `app/config.py` (`enable_wayback: bool = True` ← `_flag("ENABLE_WAYBACK")`), `app/evidence.py`, `app/pipeline.py`, `app/prompt.py`, `static/index.html`, `tests/test_pipeline.py` (`make_sources` gains `"wayback"`), `tests/test_evidence.py`

**Interfaces:**
- Consumes: `likely_you` / `derived` (Task 8), gravatar evidence (Task 6), `inp.instagram` (Task 5), `filter_confirmed` / `filter_linkedin`.
- Produces:
  - `wayback.run(urls, settings, client, via=None) -> SourceResult` key `"wayback"` (each W item takes the via of the URL it was looked up for, default `"username"`), `extra={"archive": [{url, count, oldest, newest, oldest_url}]}`.
  - `evidence.ARCHIVE_CAP = 5` and `evidence.archive_candidates(store: EvidenceStore, inp: ScanInput, confirmed: list[str]) -> list[str]`, deduped by `norm_url`, capped at 5. Order:
    1. confirmed IG/FB/LinkedIn profile URLs
    2. `https://www.instagram.com/<u>/` for typed usernames
    3. `accounts` evidence with `meta.likely_you` and `via in STRONG_VIA`
    4. `gravatar` evidence URLs
    5. likely_you only: an `accounts` (Maigret) hit enters only through step 3 (`meta.likely_you`, not `derived`); a plain `via == "username"` hit is never archived (D5 strict match)

    It never includes evidence with via `derived` / `name` / `photo_match` / `mention`, and never `photos` or LinkedIn-mention URLs. When `inp.instagram` is set, the only instagram.com URL is the exact handle's (it is placed first, and every other IG URL is dropped).
  - `TIMEOUTS["wayback"]=20`. `DEFAULT_SOURCES["wayback"] = lambda c: wayback.run(c["urls"], c["settings"], c["client"], via=c["via"])`. Stage 2c runs after 2b and before habits/phone. Event `{"type": "archive", "items": [...]}`. `_ORDER` gains `"wayback"`.

- [ ] **Step 1: Write failing tests**

```python
def test_archive_order_and_cap():  # 2 confirmed + 1 typed + likely_you acct + gravatar + 2 username accts (never archived: not likely_you) -> first 5 in documented order
def test_archive_never_third_party():
    s = EvidenceStore(); s.add([ev("photos", "https://x.com/a", via="photo_match"), ev("linkedin", "https://blog.com/m", via="mention"),
                                ev("accounts", "https://gh.com/d", via="derived", meta={"likely_you": True}),
                                ev("google", "https://www.instagram.com/namesake/", via="name")])
    assert archive_candidates(s, ScanInput(name="Dana"), []) == []
def test_archive_exact_handle_only():
    s = EvidenceStore(); s.add([ev("accounts", "https://www.instagram.com/dl/", via="username", meta={"likely_you": True})])
    out = archive_candidates(s, ScanInput(usernames=["dl"], instagram="dana.real"), ["https://www.instagram.com/picked/"])
    assert [u for u in out if "instagram.com" in u] == ["https://www.instagram.com/dana.real/"]
async def test_wayback_stage_and_archive_event(settings):
    assert calls["wayback"][0]["urls"][0] == "https://www.instagram.com/dl/"
    assert next(e for e in evs if e["type"] == "archive")["items"][0]["count"] == 3
def test_frontend_archive(): assert 'id="archiveWrap"' in html and 'wayback: "ארכיון האינטרנט"' in html
```

- [ ] **Step 2: Run** `pytest tests/test_wayback.py tests/test_evidence.py tests/test_pipeline.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Stage 2c: `if (arch := archive_candidates(store, inp, conf_ig + conf_fb + conf_li)) and loop.time() < deadline: yield start("wayback", urls=arch)`, then drain. Legend `- W = גרסאות ישנות של דפים שלו בארכיון האינטרנט`. Frontend: `archiveWrap` "🗄️ מה נשמר עליך בארכיון האינטרנט", and `renderArchive(o)` lists `url · count · oldest–newest` with a link to `oldest_url`. Add the ids to `resetReport()`.
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: Wayback archive of the user's own profiles, on by default (D10, D1)`

---

### Task 14: Early follow-ups and the 210 s budget (P13, required by D2)

**Files:**
- Modify: `app/pipeline.py`, `app/sources/maigret_src.py`
- Tests: `tests/test_pipeline.py`, `tests/test_maigret.py`

**Interfaces:**
- Consumes: `social_candidates`, `archive_candidates`, `stage1_instagram`, own-pic selection (Stage 2b logic).
- Produces:
  - `DEADLINE_S = 210.0`, `TOTAL_DEADLINE_S = 300.0`. `TIMEOUTS` as in Global Constraints.
  - `FOLLOWUP_CAPS = {"instagram": IG_CAP, "facebook": FB_CAP, "photos": lens.MAX_PHOTOS, "wayback": ARCHIVE_CAP}`.
  - `maigret_src.TOP_SITES = 500`, `ENRICH_ARGS = ["--enrich"]`, `--timeout 10`. The pipeline passes `timeout=TIMEOUTS["accounts"] - 5` (= 120).
  - Inside `run_scan`, `launch_followups() -> list[dict]` runs after every result while `loop.time() < deadline`. It starts any new URLs per key (`launched[key]` set of `norm_url`, cap per key):
    - instagram: `[]` if `inp.instagram`, else `social_candidates(store, "instagram", [])`
    - facebook: `[]` if confirmed FB, else `social_candidates(store, "facebook", [])`
    - photos: own IG profile pics
    - wayback: `archive_candidates(...)`

    Stage-1 IG/FB URLs pre-fill `launched`.
  - Follow-up keys report `running` once per idle-to-busy transition. When `inflight[key]` reaches 0, they report one aggregated final event: done if any batch was done (counts summed), else failed if any failed, else skipped. `drain()` iterates the live task set (`while tasks:`).

- [ ] **Step 1: Write failing tests**

```python
def test_budget_values():
    assert pipeline.DEADLINE_S == 210 and pipeline.TOTAL_DEADLINE_S == 300 and pipeline.TIMEOUTS["accounts"] == 125
    assert maigret_src.TOP_SITES == 500 and maigret_src.ENRICH_ARGS == ["--enrich"]
async def test_followup_starts_before_slow_source_ends(settings):
    # google (fast) returns instagram.com/dana_found via "phone"; accounts sleeps 0.5 s; fakes record loop.time() at call
    assert t_called["instagram_2nd"] < t_finished["accounts"]
async def test_followup_batches_aggregate_into_one_state(settings):
    # google -> ig url A at t=0, accounts -> ig url B (via username) at t=0.2; instagram fake returns count 1 each
    ig_final = [e for e in evs if e["type"] == "source" and e["key"] == "instagram" and e["state"] != "running"]
    assert ig_final[-1]["state"] == "done" and ig_final[-1]["count"] == 2
async def test_caps_and_each_url_once(settings):  # 3 strong IG URLs over 3 results -> instagram urls total == IG_CAP, no URL twice
async def test_wayback_relaunch_adds_only_new_urls(settings):  # typed IG first batch, likely_you acct later -> 2nd wayback call urls exclude 1st
async def test_maigret_argv_depth(fake_tool, tmp_path, settings):
    assert {"--enrich", "500", "10"} <= set(seen["argv"])
```

- [ ] **Step 2: Run** `pytest tests/test_pipeline.py tests/test_maigret.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Stages 2/2b/2c are replaced by `launch_followups()` inside `drain()`. Stage 1 and the post-collection order (habits → phone event → birthday → AI) stay. All earlier stage tests keep passing unchanged. Where one asserted a stage order only, update it to assert the URL sets.
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: 210 s collection with early follow-ups; Maigret 500 sites + recursion + enrich (D2)`

---

### Task 15: Docs and config (P14)

**Files:**
- Modify: `README.md`, `.env.example`, `render.yaml`
- Create: `tests/test_docs.py`

**Interfaces:**
- Consumes: every setting name above.
- Produces:
  - `.env.example` lists `MAIGRET_CMD=`, `NUMINT_CMD=`, `GHUNT_CMD=` (empty means `tools/` then PATH), `ENABLE_GRAVATAR=true`, `ENABLE_WAYBACK=true`, `ANTHROPIC_BASE_URL=` / `GEMINI_BASE_URL=` (comment: leave empty, set only to use a proxy deliberately), with no values for keys.
  - `render.yaml` adds `ENABLE_GRAVATAR: "true"`, `ENABLE_WAYBACK: "true"` and `HOSTED: "true"`.
  - README sections: tool install (`scripts/setup_tools.ps1`), the D3 `.env` rule, what runs on hosted vs laptop (D4), and privacy notes (sensitive section not printed, relatives never scraped, nothing persisted).

- [ ] **Step 1: Write failing tests**

```python
def test_env_example_lists_settings():
    t = Path(".env.example").read_text(encoding="utf-8")
    for k in ("MAIGRET_CMD=", "NUMINT_CMD=", "GHUNT_CMD=", "ENABLE_GRAVATAR=true", "ENABLE_WAYBACK=true", "ANTHROPIC_BASE_URL="):
        assert k in t
def test_render_yaml_hosted_flags():
    t = Path("render.yaml").read_text(); assert "key: HOSTED" in t and "key: ENABLE_WAYBACK" in t and "ALLOW_SERVER_KEYS" in t
def test_readme_mentions_d3_and_tools(): t = Path("README.md").read_text(encoding="utf-8"); assert "setup_tools.ps1" in t and ".env" in t
```

- [ ] **Step 2: Run** `pytest tests/test_docs.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the documentation and config edits above.
- [ ] **Step 4: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `docs: tools, .env rule, hosted vs laptop, new switches`

---

### Task 16: GHunt Google-account source (P15, spike-gated, laptop only)

**Files:**
- Create: `app/sources/ghunt_src.py`, `tests/test_ghunt.py`, `tests/fixtures/ghunt.json` (built from the spike, scrubbed)
- Modify: `app/config.py` (`hosted: bool` = `_flag("HOSTED", default=False) or bool(os.getenv("RENDER"))`), `app/pipeline.py`, `app/prompt.py`, `static/index.html`, `README.md` (GHunt login section), `tests/test_pipeline.py` (`make_sources` gains `"google_account"`)

**Interfaces:**
- Consumes: `tools.*`, `settings.ghunt_cmd`, `PREFIX["google_account"]="H"`, `RELATION_PREFIXES` (already includes H).
- Produces:
  - `ghunt_src.creds_present() -> bool`. Path confirmed in the spike; expected `Path.home() / ".malfrats/ghunt/creds.m"`.
  - `ghunt_src.parse_ghunt(data: dict) -> dict` returns `{name, photo, last_edit, reviews: [{place, date, url, text}], calendar: [{title, date}], services: [str]}`. Missing fields are empty.
  - `ghunt_src.run(inp, settings, tmp_dir: Path) -> SourceResult` key `"google_account"`. Checks, in this order:
    - `settings.hosted` → `SkipSource("GHunt פועל רק בגרסה המקומית")`
    - no email → `SkipSource("לא הוזן מייל")`
    - not installed → `SkipSource("GHunt לא מותקן")`
    - no creds → `SkipSource("GHunt לא מחובר")`

    It runs argv `[*cmd, "email", inp.email, "--json", str(tmp_dir / "ghunt.json")]` with tool timeout 55 s. An expired login (output mentions login, or no JSON plus a non-zero exit) raises `RuntimeError`; the pipeline note stays `"error"`, and the README explains re-login. "No Google account" gives `done` with count 0. Evidence `via="email"`. `extra={"places": [{place, date, url, source: "google_maps"}]}`.
  - `TIMEOUTS["google_account"]=60`. Stage-1 start tuple. Places merge into the `places` event. `_ORDER` + legend `H`. `SOURCES.google_account = "חשבון הגוגל"`, and `renderPlaces` shows a "Google Maps" label for `source == "google_maps"`.

- [ ] **Step 1 (owner, manual spike):** On the laptop, the owner signs in with the fresh project Gmail. Run `scripts/setup_tools.ps1`, then `tools/ghunt/Scripts/ghunt.exe login` (GHunt Companion in a browser profile signed in to the project Gmail). Run `ghunt email <address> --json out.json` for the 3 team members. Record the returned fields and the creds file path.
- [ ] **Step 2 (gate):** If all 3 outputs have only name and photo (no reviews, calendar or services), report to the owner and stop. Mark GHunt dropped in the design doc. Otherwise continue.
- [ ] **Step 3:** Build `tests/fixtures/ghunt.json` from one output, with fake name/email/IDs/photo URLs and 2 reviews (one with a place). Delete the spike outputs.
- [ ] **Step 4: Write failing tests**

```python
def test_parse_ghunt_reviews(): g = parse_ghunt(load("ghunt.json")); assert g["name"] == "Dana Levi" and g["reviews"][0]["url"].startswith("https://")
async def test_ghunt_places_in_extra(fake_tool, tmp_path, settings):  # fake writes the fixture to the --json path
    assert r.extra["places"][0]["source"] == "google_maps" and all(e.via == "email" for e in r.evidence)
async def test_ghunt_skipped_on_hosted(tmp_path):
    with pytest.raises(SkipSource, match="המקומית"): await ghunt_src.run(ScanInput(email="d@x.co"), Settings(hosted=True), tmp_path)
async def test_ghunt_not_logged_in(monkeypatch, tmp_path, settings): ...  # creds_present False -> SkipSource "לא מחובר"
async def test_ghunt_expired_fails_without_text(settings):  # fake returns (1, "please login", ""), via pipeline -> failed, note "error"
async def test_google_maps_places_merged(settings):  # places event includes the google_maps item next to the instagram one
```

- [ ] **Step 5: Run** `pytest tests/test_ghunt.py tests/test_pipeline.py -q`. Expected: FAIL.
- [ ] **Step 6: Implement** the source and wiring above. `render.yaml` sets `HOSTED=true` (Task 15).
- [ ] **Step 7: Run** `pytest -q`. Expected: all PASS.
- [ ] **Step 8: Live check (laptop):** scan the owner's email. Expected: the checklist shows "חשבון הגוגל" done, and any reviews appear under places with the Google Maps label.
- [ ] **Step 9: Commit** `feat: GHunt Google-account source, laptop only (D4)`

---

### Task 17: Live end-to-end check on the laptop (D2, D9)

**Files:** none changed unless a check fails. A failure becomes a new fix task with its own test.

- [ ] **Step 1:** `scripts/setup_tools.ps1`, then `pip install -r requirements-dev.txt`, then `pytest -q`. Expected: all PASS.
- [ ] **Step 2:** Start `uvicorn app.main:app --reload --host 127.0.0.1` (exercises the SelectorEventLoop path) with the owner's keys in `.env`, `ALLOW_SERVER_KEYS=true`, `AI_PROVIDER=anthropic`. In the same shell, set `ANTHROPIC_BASE_URL=https://example.invalid` and confirm the scan still reaches `api.anthropic.com` (D3).
- [ ] **Step 3:** Scan the owner's own name (Hebrew + English), phone, email and username, confirm their IG in the picker, and record:
  - collection time to the last `source` event (target ≤ 210 s) and total time (target ~4 min)
  - whether Maigret hit its 120 s timeout. If it did on 2 of 2 runs, remove `--enrich` first and re-measure (D2 "if it fits").
  - numint/Gravatar/Wayback states
  - one phone section
  - the "⚠️ מידע רגיש" section closed and absent from the print preview
  - archive ≤ 5, all the owner's own
- [ ] **Step 4 (Apify fields):** In the Apify console run for the owner's IG, confirm the post items carry `latestComments[].ownerUsername`, `latestComments[].text` and an ISO `timestamp`. If the names differ, open a fix task for `instagram.py` with an updated fixture.
- [ ] **Step 5 (D9):** Run the same scan twice more, with `AI_PROVIDER=anthropic` (Claude Sonnet 5.5) and with `AI_PROVIDER=gemini` (gemini-3.5-flash). Compare:
  - fact count
  - relations facts (≤5, correct people, "בן/בת זוג")
  - hallucinated facts (claims with no matching evidence)
  - portrait quality
  - refusal/error events
  - time to first fact

  Write a 5-line comparison to the owner and ask which provider the demo uses. Update the `render.yaml` `AI_PROVIDER` only after the owner answers.
- [ ] **Step 6:** Stop the server. Nothing to commit unless Step 5 changes `render.yaml` (`chore: demo AI provider per owner (D9)`).

---

## Traceability

| Item | Task(s) | Item | Task(s) |
|---|---|---|---|
| D1 exact IG handle | 5, 13, 14 | B1 dotenv override | 1 |
| D2 210 s + early follow-ups | 14, 17 | B2 Anthropic env base URL / key | 1 |
| D3 .env rule, pinned hosts | 1, 15, 17 | B3 google-genai env/Vertex | 1 |
| D4 GHunt laptop-only, numint everywhere | 11, 16 | B4 tool env leaks keys | 2 |
| D5 strict vs fuzzy | 8 | B5 Maigret timeout loses all | 2 (timeout note), 8 (partial) |
| D6 sensitive section | 7, 8 | B6 no exception text | 9 (regression test) |
| D7 relations | 12 | B7 unshielded cleanup | 9 |
| D8 merged phone | 11 | B8 malformed extra kills stream | 9 |
| D9 Claude settings + provider comparison | 12, 17 | B9 ownership leaks (a) Lens/mentions (b) derived | 4, 8 |
| D10 Gravatar/Wayback on | 6, 13, 15 | B10 unknown IG owner = provided | 10 |
| | | B11 body size guard | 3 |
| | | B12 holehe total cap | 7 |
| | | B13 `tools/` gitignored | 2 (already present; verified) |
| | | B14 asyncio subprocess on Selector loop | 2 |
