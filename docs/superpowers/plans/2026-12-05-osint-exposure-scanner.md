# OSINT Exposure Scanner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local FastAPI app that takes optional name/phone/email/usernames, scans public sources, and streams a Hebrew "what do they know about me" report.

**Architecture:** Python FastAPI serves `static/index.html` (evolved from the prototype) and two routes. `/api/analyze` runs a staged async pipeline of independent source modules, each returning `Evidence` items, emits NDJSON events, then streams Claude's findings. Nothing persisted.

**Tech Stack:** Python 3.12, FastAPI 0.165, uvicorn 0.55, httpx 0.29, anthropic 2.17, maigret 0.6.7 (subprocess), holehe 1.61 (Python API), python-dotenv; tests: pytest 9, pytest-asyncio 1.5, respx 0.23.

**Spec:** `docs/superpowers/specs/2026-12-05-osint-exposure-scanner-design.md`

**Prototype (port source, read-only):** `../privacy-scan/privacy-scan/` — `netlify/shared/lib.js`, `netlify/edge-functions/analyze.js`, `public/index.html`.

## Global Constraints

- Windows 11, Python 3.12, no Docker; run via venv + `uvicorn app.main:app --host 127.0.0.1 --port 8000`.
- Server binds `127.0.0.1` only. Every scan requires `TEST_MODE_CODE`.
- Nothing persisted; logs contain at most masked phone + source counts. Per-request temp dirs deleted.
- Links shown to the user come only from collected evidence URLs, never AI text.
- Sensitive-category sites/breaches never named; collapsed to "registered on N site(s) in a sensitive category".
- Social URLs scraped only if found via phone, email, or a user-provided username (never name-only).
- Caps: 3 usernames, 2 Instagram accounts, 1 Facebook account, ~30 IG posts/account, 8 images, ~9 MB base64 images.
- Timeouts: Google 15 s, holehe 60 s, Maigret 120 s, HIBP 15 s, Apify 120 s each; overall deadline 150 s before analysis starts.
- Missing key → source `skipped` with note; error/timeout → `failed`; scan always continues.
- Default model `claude-sonnet-5-5` (`ANTHROPIC_MODEL` overrides).
- UI is Hebrew RTL, keep prototype look.
- Tests make no live network calls (respx / monkeypatch / recorded fixtures in `tests/fixtures/`).

## Review Focus

1. Same evidence URL from several sources (Google + Maigret both find instagram.com/x) → one evidence item / one scrape, not duplicates. Test in Task 2 (`test_dedupe_by_url`).
2. Usernames typed with `@`, spaces, or full URLs (`https://instagram.com/x`) → normalized to bare username. Test in Task 1 (`test_normalize_usernames`).
3. Claude cites an evidence ID that doesn't exist or emits a malformed line → line dropped / URL empty, stream continues. Test in Task 6 (`test_unknown_evidence_id_gives_no_url`, `test_malformed_line_ignored`).
4. Private Instagram account (Apify returns profile with `private: true`, no posts) → reported as "private — good", no places. Test in Task 5 (`test_private_account`).
5. Client disconnects mid-scan → pipeline tasks cancelled, temp dir removed. Test in Task 7 (`test_cancel_cleans_temp`).

---

### Task 1: Scaffold, config, phone, usernames, session token

**Files:**
- Create: `requirements.txt`, `.env.example`, `pytest.ini`, `app/__init__.py`, `app/config.py`, `app/phone.py`, `app/inputs.py`, `app/session.py`
- Test: `tests/test_phone.py`, `tests/test_inputs.py`, `tests/test_session.py`

**Interfaces:**
- Produces:
  - `config.Settings` (dataclass) fields: `token_secret, test_mode_code, anthropic_api_key, anthropic_model, serpapi_api_key, apify_token, hibp_api_key` (str, "" when missing); `config.get_settings() -> Settings` (loads `.env` via python-dotenv, cached).
  - `phone.normalize_israeli_phone(s: str) -> str | None` (→ `+9725XXXXXXXX`), `phone.mask_phone(e164) -> str`, `phone.local_formats(e164) -> list[str]` (`["0501234567","050-1234567"]`). Port from `lib.js`.
  - `inputs.ScanInput` dataclass: `name: str, phone: str | None, email: str | None, usernames: list[str]`; `inputs.normalize_usernames(raw: str | list[str]) -> list[str]`; `inputs.parse_scan_input(body: dict) -> ScanInput` raising `ValueError(hebrew_message)`.
  - `session.sign_token(payload: dict, secret: str, minutes=30) -> str`, `session.verify_token(token: str, secret: str) -> dict | None` (HMAC-SHA256, same format as `lib.js`).

- [ ] **Step 1:** Write `requirements.txt` (versions from Tech Stack, plus `respx`, `pytest`, `pytest-asyncio`), `.env.example` (all spec §8 vars), `pytest.ini` (`asyncio_mode = auto`). Create venv: `python -m venv .venv && .venv/Scripts/pip install -r requirements.txt`. Expected: install succeeds.
- [ ] **Step 2: Write failing tests**

```python
# tests/test_phone.py
@pytest.mark.parametrize("raw", ["050-1234567", "0501234567", "+972501234567", "972501234567", "50 123 4567"])
def test_normalize_ok(raw): assert normalize_israeli_phone(raw) == "+972501234567"
@pytest.mark.parametrize("raw", ["", "03-1234567", "12345", "+1 202 555 0100"])
def test_normalize_bad(raw): assert normalize_israeli_phone(raw) is None
def test_mask(): assert mask_phone("+972501234567") == "+97250****567"
def test_local_formats(): assert local_formats("+972501234567") == ["0501234567", "050-1234567"]

# tests/test_inputs.py
def test_normalize_usernames():
    assert normalize_usernames("@john_doe, https://www.instagram.com/jane.d/ ,  x  ,john_doe") == ["john_doe", "jane.d", "x"]
def test_usernames_capped_at_3(): assert len(normalize_usernames("a,b,c,d,e")) == 3
def test_requires_one_identifier():
    with pytest.raises(ValueError): parse_scan_input({"consent": True})
def test_bad_phone_rejected():
    with pytest.raises(ValueError): parse_scan_input({"phone": "123", "consent": True})
def test_bad_email_rejected():
    with pytest.raises(ValueError): parse_scan_input({"email": "nope", "consent": True})
def test_consent_required():
    with pytest.raises(ValueError): parse_scan_input({"name": "Dana Levi"})
def test_ok_minimal():
    s = parse_scan_input({"email": "A@B.co ", "consent": True})
    assert s.email == "a@b.co" and s.phone is None and s.usernames == []

# tests/test_session.py
def test_roundtrip(): assert verify_token(sign_token({"a": 1}, "s"*32), "s"*32)["a"] == 1
def test_wrong_secret(): assert verify_token(sign_token({"a": 1}, "s"*32), "t"*32) is None
def test_expired(): assert verify_token(sign_token({"a": 1}, "s"*32, minutes=-1), "s"*32) is None
def test_garbage(): assert verify_token("x.y", "s"*32) is None
```

- [ ] **Step 3:** Run `.venv/Scripts/pytest -q`. Expected: FAIL (imports missing).
- [ ] **Step 4:** Implement the modules per Interfaces. Usernames: strip `@`, take last path segment of URLs, keep `[A-Za-z0-9._-]{1,40}`, dedupe preserving order, cap 3. Email: lowercase/strip, simple `^[^@\s]+@[^@\s]+\.[^@\s]+$`.
- [ ] **Step 5:** Run `.venv/Scripts/pytest -q`. Expected: all PASS.
- [ ] **Step 6:** Commit `feat: scaffold, config, input parsing, session token`.

---

### Task 2: Evidence model, ownership rule, sensitive filter

**Files:**
- Create: `app/evidence.py`, `app/sensitive.py`
- Test: `tests/test_evidence.py`, `tests/test_sensitive.py`

**Interfaces:**
- Produces:
  - `evidence.Evidence` dataclass: `source: str` (`google|accounts|email|breaches|instagram|facebook|screenshot`), `title: str`, `url: str`, `text: str`, `via: str` (`name|phone|email|username|provided|screenshot`), `meta: dict`, `id: str = ""`.
  - `PREFIX = {"google":"G","accounts":"A","email":"E","breaches":"B","instagram":"I","facebook":"F","screenshot":"S"}`.
  - `evidence.EvidenceStore`: `add(items: list[Evidence]) -> list[Evidence]` (assigns IDs per prefix `G1, G2…`, dedupes by normalized URL — lowercase host, strip `www.`, trailing `/`, query; first one wins, but a stronger `via` upgrades it), `get(id) -> Evidence | None`, `all() -> list[Evidence]`.
  - `evidence.STRONG_VIA = {"phone","email","username","provided"}`.
  - `evidence.social_candidates(store, platform: "instagram"|"facebook", provided: list[str]) -> list[str]` — returns profile URLs (provided usernames first for instagram as `https://www.instagram.com/<u>/`), plus store URLs on that platform's domain whose `via` is strong; excludes non-profile paths (`/p/`, `/reel/`, `/explore/`, `/stories/` for IG; `/groups/`, `/events/`, `/watch` for FB); deduped; caps IG 2, FB 1.
  - `sensitive.is_sensitive(site_name: str, tags: list[str] = []) -> bool` — True if any tag in `{"dating","adult","porn","health","medical","religion","politics","lgbt"}` or name in a hand list (include at least: tinder, okcupid, badoo, bumble, hinge, grindr, match, plentyoffish, adultfriendfinder, onlyfans, pornhub, xvideos, fetlife, ashleymadison).
  - `sensitive.split_sensitive(items: list[dict], name_key="site", tags_key="tags") -> tuple[list[dict], int]` → (safe items, sensitive count).

- [ ] **Step 1: Write failing tests**

```python
def test_ids_per_prefix():
    s = EvidenceStore(); out = s.add([ev("google","https://a.com"), ev("accounts","https://b.com"), ev("google","https://c.com")])
    assert [e.id for e in out] == ["G1", "A1", "G2"]
def test_dedupe_by_url():
    s = EvidenceStore(); s.add([ev("google","https://www.instagram.com/x/?hl=en", via="name")])
    s.add([ev("accounts","https://instagram.com/x", via="username")])
    assert len(s.all()) == 1 and s.all()[0].via == "username"
def test_name_only_social_not_scraped():
    s = EvidenceStore(); s.add([ev("google","https://instagram.com/stranger", via="name")])
    assert social_candidates(s, "instagram", []) == []
def test_strong_social_included_and_capped():
    s = EvidenceStore(); s.add([ev("google",f"https://instagram.com/u{i}", via="phone") for i in range(4)])
    assert social_candidates(s, "instagram", ["me"]) == ["https://www.instagram.com/me/", "https://instagram.com/u0"]
def test_post_urls_excluded():
    s = EvidenceStore(); s.add([ev("google","https://instagram.com/p/abc", via="email")])
    assert social_candidates(s, "instagram", []) == []
def test_sensitive():
    assert is_sensitive("Tinder") and is_sensitive("SomeSite", ["dating"]) and not is_sensitive("GitHub", ["coding"])
    assert split_sensitive([{"site":"GitHub","tags":[]},{"site":"Grindr","tags":[]}]) == ([{"site":"GitHub","tags":[]}], 1)
```
(`ev(source, url, via="name")` is a test helper building an `Evidence`.)

- [ ] **Step 2:** Run tests. Expected: FAIL.
- [ ] **Step 3:** Implement per Interfaces.
- [ ] **Step 4:** Run tests. Expected: PASS.
- [ ] **Step 5:** Commit `feat: evidence store, ownership rule, sensitive filter`.

---

### Task 3: HTTP sources — Google (SerpAPI) and HIBP

**Files:**
- Create: `app/sources/__init__.py`, `app/sources/base.py`, `app/sources/google.py`, `app/sources/hibp.py`
- Test: `tests/test_google.py`, `tests/test_hibp.py`, `tests/fixtures/serpapi.json`, `tests/fixtures/hibp.json`

**Interfaces:**
- Consumes: `Evidence`, `ScanInput`, `Settings`, `local_formats`.
- Produces:
  - `base.SourceResult` dataclass: `key: str, state: "done"|"skipped"|"failed", evidence: list[Evidence], count: int = 0, note: str = "", extra: dict = {}`.
  - `base.SkipSource(Exception)` (raised for missing key/input; pipeline maps to `skipped`).
  - `google.build_queries(inp: ScanInput) -> list[tuple[str, str]]` → `(query, via)`: `('"name"', "name")`, `('"0501234567" OR "050-1234567"', "phone")`, `('"email"', "email")`, `('"user"', "username")` per username.
  - `async google.run(inp, settings, client: httpx.AsyncClient) -> SourceResult` — key `google`; SerpAPI params as prototype (`google.co.il`, `gl=il`, `hl=iw`, `num=10`); queries in parallel; evidence `source="google"`, `via` from query. Raises `SkipSource` if no key or no queries.
  - `async hibp.run(inp, settings, client) -> SourceResult` — key `breaches`; `GET https://haveibeenpwned.com/api/v3/breachedaccount/{email}?truncateResponse=false` with headers `hibp-api-key`, `user-agent: exposure-scanner`; 404 → `done` with count 0; evidence per breach (`title=Name`, `url=https://haveibeenpwned.com/PwnedWebsites#<Name>`, `text` = date + DataClasses, `via="email"`, `meta={"date","data","sensitive": IsSensitive or is_sensitive(Name)}`); `extra={"breaches":[{name,date,data}] (non-sensitive), "sensitive_count": n}`.

- [ ] **Step 1: Write failing tests** (respx-mocked)

```python
def test_build_queries():
    q = build_queries(ScanInput(name="Dana Levi", phone="+972501234567", email="d@x.co", usernames=["dl"]))
    assert q == [('"Dana Levi"', "name"), ('"0501234567" OR "050-1234567"', "phone"), ('"d@x.co"', "email"), ('"dl"', "username")]
async def test_google_parses(respx_mock): ...  # fixture → evidence with via set, only http(s) links, snippet ≤400
async def test_google_skips_without_key(): with pytest.raises(SkipSource): await google.run(inp, Settings(serpapi_api_key=""), client)
async def test_hibp_404_is_zero(respx_mock): assert (await hibp.run(...)).count == 0
async def test_hibp_hides_sensitive(respx_mock):  # fixture has "Adobe" and "AshleyMadison"(IsSensitive=true)
    r = await hibp.run(...); assert [b["name"] for b in r.extra["breaches"]] == ["Adobe"] and r.extra["sensitive_count"] == 1
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement per Interfaces.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: google and hibp sources`.

---

### Task 4: Tool sources — Maigret and holehe

**Files:**
- Create: `app/sources/maigret_src.py`, `app/sources/holehe_src.py`
- Test: `tests/test_maigret.py`, `tests/test_holehe.py`, `tests/fixtures/maigret_simple.json`

**Interfaces:**
- Produces:
  - `maigret_src.parse_report(data: dict, username: str) -> list[dict]` → `[{site, url, tags, fields}]` only for status `Claimed`; `fields` = Maigret's parsed `ids` subset (fullname, bio, location, links) if present.
  - `async maigret_src.run(inp, settings, tmp_dir: Path) -> SourceResult` — key `accounts`; per username: `sys.executable -m maigret <user> --json simple --top-sites 500 --timeout 10 --no-progressbar --no-color --folderoutput <tmp_dir>/<user>` via `asyncio.create_subprocess_exec`, read `report_<user>_simple.json`. Evidence `source="accounts"`, `via="username"`, `text` = site + fields. `extra={"accounts":[{site,url,certain:False}], "sensitive_count": n}`. Kill subprocess on cancel. `SkipSource` if no usernames.
  - `holehe_src.parse_results(out: list[dict]) -> list[dict]` → `[{site, domain}]` where `exists is True`.
  - `async holehe_src.run(inp, settings, client) -> SourceResult` — key `email`; use holehe's Python API (`holehe.core.import_submodules("holehe.modules")`, `get_functions`, call each `module(email, client, out)` concurrently with its own httpx client per holehe's API). Evidence `source="email"`, `via="email"`, `url=https://<domain>`. `extra={"accounts":[{site,url,certain:True}], "sensitive_count": n}`. `SkipSource` if no email.
  - If the installed holehe API differs, fall back to subprocess `holehe <email> --only-used --no-color` and parse `[+] domain` lines — record which in a code comment.

- [ ] **Step 1: Write failing tests**

```python
def test_parse_maigret_claimed_only():  # fixture: GitHub Claimed, Tinder Claimed, Reddit Available
    accts = parse_report(json.load(open("tests/fixtures/maigret_simple.json")), "dl")
    assert {a["site"] for a in accts} == {"GitHub", "Tinder"}
async def test_maigret_hides_sensitive(monkeypatch, tmp_path):  # monkeypatch subprocess to write fixture
    r = await maigret_src.run(ScanInput(name="", phone=None, email=None, usernames=["dl"]), settings, tmp_path)
    assert [a["site"] for a in r.extra["accounts"]] == ["GitHub"] and r.extra["sensitive_count"] == 1
def test_parse_holehe(): assert parse_results([{"name":"spotify","domain":"spotify.com","exists":True},{"name":"x","domain":"x.com","exists":False}]) == [{"site":"spotify","domain":"spotify.com"}]
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Generate the Maigret fixture shape by running Maigret once locally on a throwaway username (e.g. `torvalds --top-sites 20`) and trimming it.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: maigret and holehe sources`.

---

### Task 5: Apify sources — Instagram and Facebook

**Files:**
- Create: `app/sources/apify.py`, `app/sources/instagram.py`, `app/sources/facebook.py`
- Test: `tests/test_instagram.py`, `tests/test_facebook.py`, `tests/fixtures/ig_details.json`, `tests/fixtures/ig_posts.json`, `tests/fixtures/fb_posts.json`

**Interfaces:**
- Produces:
  - `async apify.run_actor(actor: str, payload: dict, token: str, client, timeout_s=110) -> list[dict]` — `POST https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items?timeout={timeout_s}` with `Authorization: Bearer <token>`. (Verify actor IDs/inputs against current Apify docs; defaults below.)
  - `async instagram.run(urls: list[str], settings, client) -> SourceResult` — key `instagram`; actor `apify~instagram-scraper`; one call `resultsType:"details"` and one `resultsType:"posts", resultsLimit:30` with `directUrls=urls`, in parallel. Evidence: one per profile (bio, followers, `private`), one per post (`url`, caption ≤300, `timestamp`, `locationName`, tagged users), `via="provided"` or `"username"`. `extra={"places":[{place, date, url}] , "private":[username...]}`. `SkipSource` if no token or no urls.
  - `async facebook.run(urls, settings, client) -> SourceResult` — key `facebook`; actor `apify~facebook-posts-scraper`, `{"startUrls":[{"url":u}], "resultsLimit":20}`; empty/error → `done` with count 0 and `note="לא נראה פומבית"`.

- [ ] **Step 1: Write failing tests**

```python
async def test_places_extracted(respx_mock):  # ig_posts has 3 posts, 2 with locationName
    r = await instagram.run(["https://www.instagram.com/me/"], settings, client)
    assert [p["place"] for p in r.extra["places"]] == ["Tel Aviv, Israel", "Bangkok, Thailand"]
    assert all(p["url"].startswith("https://www.instagram.com/p/") for p in r.extra["places"])
async def test_private_account(respx_mock):  # details private:true, posts []
    r = await instagram.run([...], settings, client); assert r.extra["private"] == ["me"] and r.extra["places"] == []
async def test_facebook_empty_is_not_public(respx_mock):
    r = await facebook.run(["https://facebook.com/me"], settings, client); assert r.state == "done" and r.count == 0
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: apify instagram and facebook sources`.

---

### Task 6: Claude analysis

**Files:**
- Create: `app/analyze.py`, `app/prompt.py`
- Test: `tests/test_analyze.py`

**Interfaces:**
- Consumes: `EvidenceStore`, `Settings`.
- Produces:
  - `prompt.SYSTEM_PROMPT: str` — the prototype prompt from `analyze.js`, extended: evidence IDs with prefixes G/A/E/B/I/F/S; field `"e"` (evidence ID) replaces `"g"`; categories add `accounts|breaches`; instruction to extract places, trips (place + approximate date), home area and routines from I/F evidence; Maigret accounts (A) may be someone else with same username → low confidence unless corroborated; never name sensitive-category sites.
  - `prompt.build_user_content(store, images: list[dict], inp: ScanInput) -> list[dict]` — screenshots as `S1..Sn` image blocks, then evidence text blocks grouped by source, truncated to ~60k chars total (posts truncated first).
  - `analyze.clean_line(line: str, store) -> dict | None` — port of `handleLine`: validates `fact|tip|summary`; `url` = `store.get(e).url` or `""`; category/risk/confidence whitelists; score clamp 1–10; a fact citing an unknown `e` is kept with an empty url (prototype behavior); any `url` field from the AI is ignored.
  - `async analyze.stream_findings(store, images, inp, settings) -> AsyncIterator[dict]` — anthropic `AsyncAnthropic().messages.stream(model, max_tokens=6000, system, messages)`, buffer text deltas into lines, yield `clean_line` results.

- [ ] **Step 1: Write failing tests**

```python
def test_fact_gets_real_url():
    store = EvidenceStore(); store.add([ev("instagram","https://www.instagram.com/p/abc/", via="provided")])
    f = clean_line('{"type":"fact","category":"travel","text":"היית בתאילנד","source":"I1 – פוסט","e":"I1","risk":"high","confidence":"high","fix":"x"}', store)
    assert f["url"] == "https://www.instagram.com/p/abc/" and f["category"] == "travel"
def test_unknown_evidence_id_gives_no_url():
    assert clean_line('{"type":"fact","text":"t","e":"G9"}', EvidenceStore())["url"] == ""
def test_ai_url_ignored():
    assert clean_line('{"type":"fact","text":"t","e":"","url":"https://evil"}', EvidenceStore())["url"] == ""
def test_malformed_line_ignored(): assert clean_line('{"type":"fact", oops', EvidenceStore()) is None
def test_bad_category_becomes_other(): assert clean_line('{"type":"fact","text":"t","category":"zzz"}', EvidenceStore())["category"] == "other"
def test_summary_clamped(): assert clean_line('{"type":"summary","score":42}', EvidenceStore())["score"] == 10
def test_content_truncated():
    store = EvidenceStore(); store.add([ev("instagram", f"https://i/{i}", text="x"*2000) for i in range(100)])
    assert sum(len(b.get("text","")) for b in build_user_content(store, [], ScanInput("", None, None, []))) <= 62000
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: claude analysis with evidence-linked findings`.

---

### Task 7: Pipeline orchestration

**Files:**
- Create: `app/pipeline.py`
- Test: `tests/test_pipeline.py`

**Interfaces:**
- Consumes: all source `run` functions, `EvidenceStore`, `social_candidates`, `stream_findings`.
- Produces: `async pipeline.run_scan(inp: ScanInput, images: list[dict], settings, *, sources=None, analyzer=None) -> AsyncIterator[dict]` (injectable `sources`/`analyzer` for tests). Event order:
  1. `source` `running` for each source that will run (Stage 1: google, accounts, email, breaches; instagram if usernames provided).
  2. As each finishes (`asyncio.as_completed` under per-source `asyncio.wait_for` timeouts from Global Constraints): `source` `done|skipped|failed` with count/note; add evidence to store; emit `accounts` / `breaches` / `places` events from `extra` (accounts merged from Maigret+holehe with combined `sensitive_count`).
  3. Stage 2: `social_candidates` for IG (minus already-scraped) and FB → run in parallel.
  4. Overall 150 s deadline on stages 1–2: unfinished sources cancelled → `failed` with `note="timeout"`.
  5. If store empty and no images → prototype's "almost nothing" `summary`, then `done`. Else `status` "מנתחים…", then analyzer events, then `done`.
  - Per-request `tempfile.TemporaryDirectory()` for Maigret, removed in `finally` (also on cancellation). Exceptions in any source → `failed`, logged with masked phone only.

- [ ] **Step 1: Write failing tests** (fake sources returning canned `SourceResult`s, fake analyzer)

```python
async def test_events_order_and_done(): evs = [e async for e in run_scan(inp, [], s, sources=fakes, analyzer=fake_an)]
    assert evs[0]["type"] == "source" and evs[-1]["type"] == "done" and any(e["type"]=="fact" for e in evs)
async def test_failing_source_does_not_stop_scan(): ...  # one fake raises → its event state=="failed", done still emitted
async def test_skip_source(): ...  # fake raises SkipSource → state=="skipped"
async def test_stage2_uses_strong_urls_only(): ...  # google fake returns IG url via="name" → instagram fake never called
async def test_timeout_marks_failed(monkeypatch): ...  # patch deadline to 0.1s, slow fake → failed/"timeout"
async def test_nothing_found_summary(): ...  # all fakes empty, no images → summary score 1, analyzer not called
async def test_cancel_cleans_temp(): ...  # start run_scan, aclose() mid-way → temp dir no longer exists
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: staged scan pipeline with deadlines`.

---

### Task 8: FastAPI routes

**Files:**
- Create: `app/main.py`
- Test: `tests/test_api.py`

**Interfaces:**
- Consumes: `parse_scan_input`, `sign_token`/`verify_token`, `run_scan`, `get_settings`.
- Produces:
  - `POST /api/start` body `{name?, phone?, email?, usernames?, consent, test_code}` → `{ok:true, token}`; 400 `{error}` (Hebrew) on `ValueError`; 401 if `test_code` ≠ `TEST_MODE_CODE` (compare with `hmac.compare_digest`); 500 if `TEST_MODE_CODE` or `TOKEN_SECRET` unset. Logs `consent <iso> <masked phone>`.
  - `POST /api/analyze` → 401 bad token; image validation as prototype (8, jpeg/png/webp, 9,000,000 base64 chars); `StreamingResponse(media_type="application/x-ndjson")` of `run_scan` events, `cache-control: no-store`.
  - `GET /` → `static/index.html`; security headers from `netlify.toml`.

- [ ] **Step 1: Write failing tests** (FastAPI `TestClient`, `run_scan` monkeypatched to yield 2 events)

```python
def test_start_wrong_code(): assert client.post("/api/start", json={**ok_body, "test_code":"no"}).status_code == 401
def test_start_ok_then_analyze_streams():
    tok = client.post("/api/start", json=ok_body).json()["token"]
    r = client.post("/api/analyze", json={"images":[]}, headers={"authorization": f"Bearer {tok}"})
    assert [json.loads(l)["type"] for l in r.text.splitlines()] == ["status", "done"]
def test_analyze_no_token(): assert client.post("/api/analyze", json={"images":[]}).status_code == 401
def test_too_many_images(): ...  # 9 images → 400
def test_index_served(): assert "מה" in client.get("/").text
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: api routes`.

---

### Task 9: Frontend

**Files:**
- Create: `static/index.html` (copy prototype `public/index.html`, then modify)

**Interfaces:**
- Consumes: `/api/start`, `/api/analyze`, events from Task 7.

- [ ] **Step 1:** Copy the prototype page. Step 1 card: name, phone, email, usernames ("שמות משתמש, מופרדים בפסיק") — all optional, button enabled when consent checked + any field filled + test password filled; consent text covers email and usernames ("…שהם שלי"); test password input; posts to `/api/start`; remove the SMS step 2 (keep step dots consistent: 3 steps).
- [ ] **Step 2:** Report: live checklist (`<ul id="checklist">`) driven by `source` events — Hebrew labels: google "גוגל", accounts "חשבונות לפי שם משתמש", email "אתרים שהמייל רשום בהם", breaches "דליפות מידע", instagram "אינסטגרם", facebook "פייסבוק"; states ⏳/✓ (count)/— skipped (note)/⚠️ failed.
- [ ] **Step 3:** Deterministic sections below facts: "איפה יש לך חשבונות" (from `accounts`; uncertain ones get "ייתכן שלא שלך"; plus "רשום/ה ב-N אתרים בקטגוריה רגישה" when count>0), "דליפות שהמייל שלך הופיע בהן" (`breaches`), "מקומות שפרסמת מהם" (`places`, date + link). Category labels add `accounts: ["🧾","חשבונות"]`, `breaches: ["🔓","דליפות"]`. Hide the static HIBP tip when a `breaches` source event arrived with state `done`.
- [ ] **Step 4:** Use `e` instead of `g` nowhere client-side (server already sends `url`). All text via `textContent` (no innerHTML with data).
- [ ] **Step 5:** Manual check: run `uvicorn app.main:app --host 127.0.0.1 --port 8000` with only `TOKEN_SECRET`, `TEST_MODE_CODE`, `ANTHROPIC_API_KEY` set; submit name only → checklist shows Google/others "skipped", report renders. Expected: no console errors.
- [ ] **Step 6:** Commit `feat: frontend for multi-source report`.

---

### Task 10: README and end-to-end run

**Files:**
- Create: `README.md`

- [ ] **Step 1:** README (Hebrew, matching prototype README style): what it is, setup on Windows (venv, pip, `.env` from `.env.example`, where to get each key — SerpAPI, Apify, Anthropic, HIBP), run command, test password usage, cost notes, "not for public hosting until SMS/email verification" warning.
- [ ] **Step 2:** Run full suite `.venv/Scripts/pytest -q`. Expected: all PASS.
- [ ] **Step 3:** Live run with real keys on the owner's own details; confirm each source reports a state and the report completes within ~3 minutes.
- [ ] **Step 4:** Commit `docs: readme` and push.
