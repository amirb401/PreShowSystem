# Port map: amirb401/PreShowSystem (v2 additions) → build/scanner (base)

Date: 2026-12-09 · Read-only analysis · Base = `build/scanner` (30 commits since `main`, tip `4517539`) · Source = `amirb401/PreShowSystem` (tip `d14cdc8`).
build/scanner's own designs: `candidates-progress-details-design.md` (picker, progress, details), `own-username-phone-checks-byok-design.md` (entered-username cards, phone_checks, access codes, BYOK, Render).

Short names: **BS** = build/scanner, **OURS** = amirb401/PreShowSystem.

---

## 0. How the two codebases differ (context for every feature)

| Aspect | BS | OURS | Port impact |
|---|---|---|---|
| Import style | relative (`from ..config import Settings`) | absolute (`from app.config ...`) | Rewrite imports when copying files. Keep `from app import tools` (or `from .. import tools`) **module** import so tests can monkeypatch `tools.resolve_cmd/run_tool` (our ruling R2). |
| Pipeline shape | **Staged**: Stage 1 → `drain()` → Stage 2 (IG/FB from strong evidence) → 2b (Google Lens `photos`) → phone event → birthday → Stage 3 AI. `DEADLINE_S=110` (sources), `TOTAL_DEADLINE_S=170` (incl. AI). asyncio tasks only. | **Event-driven**: `_Scan` class, follow-ups launched as soon as candidates appear, `deadline_s=210` collection, AI not deadline-bound, anyio-shielded cleanup. | Do **not** replace BS's pipeline. Port behaviors into it (see §5). |
| Source call shape | `DEFAULT_SOURCES[key](ctx: dict) -> SourceResult`; ctx keys `inp, settings, client, tmp_dir, urls, via` | `STAGE1[key](inp, settings, ctx)` / `FOLLOWUPS[key](urls, settings, ctx, via)` | New sources register as `lambda c: X.run(c["inp"], c["settings"], ...)`. Test fakes in BS's `tests/test_pipeline.py::make_sources` use `(ctx)`. |
| Input | `ScanInput(name="", phone=None, email=None, usernames=[], name_en="")` + `names()`; token payload `{"inp": asdict(inp)}` | adds `instagram` (exact handle); token payload = `asdict(inp)` | BS's picker (`confirmed` URLs) replaces our exact-IG field (owner decision D1). |
| Ownership | `STRONG_VIA={"phone","email","username","provided"}`; `social_candidates(store, platform, provided: list[str])`; picker-confirmed IG/FB/LinkedIn scraped with `via="provided"` | same STRONG_VIA + `derived` (non-strong); `social_candidates(store, platform, inp)`; `archive_candidates(store, inp)`; exact-IG exclusivity | Port `derived` + `archive_candidates` adapted to BS's provided/confirmed model (§2, §3). |
| Evidence IDs | `PREFIX = G A E B I F S R(photos/Lens) L(linkedin)`; prompt also uses **P** for portrait photo image blocks (not in store) | `G A E B I F S P(phone) R(gravatar) W(wayback) H(google_account)` | **P and R collide.** Use new letters on BS: numint **N**, Gravatar **V**, Wayback **W**, GHunt **H** (W/H free on BS). |
| Event field names | `accounts {items, sensitive_count}`, `breaches {items, sensitive_count}`, `places {items, private}`, `phone {items:[{kind,where,url,detail}]}`, `details`, `birthday`, `portrait` | `accounts {accounts,…}`, `breaches {breaches,…}`, `places {places}`, `phone {phone:{line_type,carrier,sites}}`, `habits {habits}`, `archive {archive}` | Keep BS names (`items`). `phone` event must be **merged**, not duplicated (§1). New events: `habits` (spread fields like BS's `birthday`) and `archive {items}`. |
| AI | Provider abstraction: `_text_stream` (Anthropic, server-side fallback beta, max_tokens 8000) / `_gemini_text_stream` (gemini-3.5-flash, thinking low); `portrait` lines; Render defaults to **gemini** | Claude only, effort medium, max_tokens 16000, refusal → error event, `relations` category + cap | Port provider-agnostic rules into `clean_line`/`stream_findings`; Claude-only knobs into `_text_stream` (§4, §6). |
| Hosting | Render (Linux, public internet, BYOK, `ALLOW_SERVER_KEYS=false`), access codes + brute-force guard | Windows laptop, 127.0.0.1, `TEST_MODE_CODE` | Our Windows-only tool paths (`tools/<x>/Scripts/<x>.exe`) and `.env`-only config need hosted variants (§1, §6). |
| Subprocess | Maigret via `subprocess.Popen` + `asyncio.to_thread(proc.wait)` "so it works under any Windows event loop" | `asyncio.create_subprocess_exec` in `tools.run_tool` | asyncio subprocesses raise `NotImplementedError` on a Windows **SelectorEventLoop** (uvicorn `--reload`). Combine: keep BS's Popen-in-thread mechanism inside our `tools.run_tool` (§1). |

---

## 1. numint phone source + `app/tools.py` + `scripts/setup_tools.ps1`

**(a) Exists on BS?** Partly, and complementary, not overlapping.
- BS `app/phone_checks.py` derives phone exposure **from data already collected**: `text_exposure(store, phone)` (exact number in Google/IG/FB text; any IL mobile in own profiles), `partial_items(phone_partial)` (holehe masked phone on password reset), `breach_items(phone_breaches)` (HIBP, currently off: `HIBP_ENABLED=False`). Emitted once as `{"type":"phone","items":[{kind,where,url,detail}]}` after Stage 2b.
- BS has **no** numint, no carrier/line-type, no "sites the number is registered on".
- BS has **no** `tools.py`. Maigret's runner `maigret_src._run_maigret` builds `env = {**os.environ, "PYTHONIOENCODING": "utf-8"}` → **leaks every key** (see bug B4).
- **Better:** combine. numint adds a new kind of fact ("anyone with your number sees you have Instagram"); BS's phone_checks stays as is.

**(b) Plug-in points on BS**
- New `app/tools.py` (copy, adapt): `clean_env() -> dict`, `resolve_cmd(configured: str, name: str) -> list[str] | None`, `run_tool(argv, timeout_s, cwd=None) -> tuple[int,str,str]`, `extract_json(text) -> dict|list`.
- New `app/sources/numint_src.py` (copy): `parse_numint(data) -> dict`, `run(inp, settings) -> SourceResult` key `"phone"`, `Evidence(source="phone", ...)`.
- `app/evidence.py::PREFIX` add `"phone": "N"`.
- `app/config.py::Settings` add `numint_cmd: str = ""` (+ `maigret_cmd`, `ghunt_cmd`); `get_settings()` reads `NUMINT_CMD` etc. **Not** in `USER_KEY_FIELDS` (server-only; `request_settings` uses `dataclasses.replace`, so extra fields survive).
- `app/pipeline.py`: `TIMEOUTS["phone"]=45`; `DEFAULT_SOURCES["phone"] = lambda c: numint_src.run(c["inp"], c["settings"])`; Stage-1 start tuple in `run_scan` (`starts = [start(k) for k in ("google","accounts","email", ...)]`) add `"phone"` only when `inp.phone` (or let SkipSource report "לא הוזן מספר טלפון" — BS currently starts every Stage-1 source and lets it skip; follow that).
- `run_scan.result_events(r)`: on `r.key == "phone"` store `phone_extra["numint"] = r.extra["phone"]`, and extend `accounts.extend(r.extra["accounts"])` (BS merges accounts for keys `("accounts","email")` — add `"phone"` and `"gravatar"`; `acc_sensitive` dict likewise).
- The single phone event: `yield {"type":"phone","items": text_exposure(...) + partial_items(...) + breach_items(...) + numint_items(phone_extra["numint"]), "line": {carrier, line_type} }` — add `numint_items()` to `phone_checks.py` producing `{"kind":"registered","where":site,"url":SITE_URLS[site],"detail":"…"}` and `{"kind":"unchecked",…}` for unknown/rate_limited.
- `app/prompt.py::_ORDER` add `"phone"` (BS **drops any evidence whose source is not in `_ORDER`**), SYSTEM_PROMPT evidence legend add `N = …` with our P-explanation text (caller-ID/contact-sync, ask for removal).
- `app/analyze.py::clean_line` source-prefix strip regex `^\[?[GAEBIFS]\d+\]?` → generic `[A-Z]\d+` (ours).
- Frontend: `SOURCES.phone = "מספר הטלפון"`; `renderPhone(o)` handle kinds `registered` / `unchecked` and an optional `o.line` header.
- `scripts/setup_tools.ps1` (copy) + `.gitignore` add `tools/` (BS doesn't ignore it).
- `requirements.txt`: numint stays **out** (per-tool venv).

**(c) Conflicts**
- **Windows event loop:** our `run_tool` uses `asyncio.create_subprocess_exec`; BS deliberately avoided it. Re-implement `run_tool` with `subprocess.Popen(..., stdout=PIPE, stderr=PIPE, env=clean_env())` + `await asyncio.to_thread(proc.communicate, timeout=…)`; on `TimeoutExpired`/`CancelledError`/any BaseException → `proc.kill()` then re-raise (`asyncio.TimeoutError` for timeouts so callers keep our semantics). Keep our public signature and tests (`tests/test_tools.py`, adapt the fake).
- **Linux/Render:** `clean_env._ENV_KEEP` is Windows-only (no `HOME`, `LANG`); `resolve_cmd` only looks for `tools/<n>/Scripts/<n>.exe`. Add POSIX keep-list (`PATH, HOME, LANG, LC_ALL, TMPDIR`) and `tools/<n>/bin/<n>`.
- **Is numint wanted on the hosted site?** Its presence checks hit Instagram/Amazon/etc. from Render's shared IPs (likely rate-limited), and installing from a git commit in a second venv needs a custom Render build command. Owner decision D4.
- Event name `phone` already taken with a different shape → merge (above), never a second `phone` event.
- `.env.example` on BS ships no `*_CMD`; our earlier bug (bare names unresolvable) — keep our "empty = tools/ then PATH" convention.

**(d) Approach / size:** copy `tools.py` with Popen rewrite + POSIX paths (≈80 lines + adapt 99-line test); copy `numint_src.py` unchanged except imports/prefix; ~25 lines pipeline + ~15 phone_checks + ~20 frontend. **M (½ day).** Do tools.py first and switch BS's Maigret to it in the same slice (fixes B4).

---

## 2. Gravatar source, Wayback source, `archive_candidates`

**(a) Exists on BS?** No. Nothing comparable (Lens reverse-image is different: third-party pages showing your photo).

**(b) Plug-in points**
- `app/sources/gravatar.py` (copy): `email_hash(email)`, `run(inp, settings, client) -> SourceResult` key `"gravatar"`, evidence `source="gravatar"` `via="email"`; verified accounts as separate evidence (feed Stage 2 social candidates — BS `social_candidates` accepts any STRONG_VIA evidence, so `via="email"` just works).
  - `PREFIX["gravatar"]="V"`; `TIMEOUTS["gravatar"]=10`; `DEFAULT_SOURCES["gravatar"]=lambda c: gravatar.run(c["inp"], c["settings"], c["client"])`; Stage-1 list; `result_events` account merge (`accounts`, `sensitive`); `_ORDER`; prompt legend; frontend `SOURCES.gravatar`.
  - `Settings.enable_gravatar: bool = True`, `enable_wayback: bool = True` (non-secret; may come from env on Render).
  - Note BS's shared client is `httpx.AsyncClient(follow_redirects=True)` with no default timeout — gravatar/wayback pass explicit timeouts already.
- `app/sources/wayback.py` (copy): `parse_cdx(rows)`, `run(urls, settings, client) -> SourceResult` key `"wayback"`, evidence `via="provided"`.
  - `PREFIX["wayback"]="W"`; `TIMEOUTS["wayback"]=20`; `DEFAULT_SOURCES["wayback"]=lambda c: wayback.run(c["urls"], c["settings"], c["client"])`.
  - Launch point in BS `run_scan`: a new **Stage 2c** right after Stage 2b (`photos`) and before the phone event: `if (arch := archive_candidates(store, inp, confirmed_urls)) and loop.time() < deadline: yield start("wayback", urls=arch); async for e in drain(): yield e`. Emit `{"type":"archive","items":r.extra["archive"]}` from `result_events`.
- `archive_candidates` → `app/evidence.py`, **rewritten for BS's model** (our version keys off `inp.instagram`):
  ```
  archive_candidates(store, usernames: list[str], confirmed: list[str]) -> list[str]   # cap 5
  order: confirmed IG/FB/LinkedIn profile URLs (filter_confirmed/filter_linkedin output)
       → IG URLs of typed usernames
       → maigret accounts with meta.likely_you (and via in STRONG_VIA, never "derived")
       → gravatar verified-account URLs
       → other maigret accounts with via=="username"
  only profile pages (profile_handle(...) for IG/FB/LinkedIn; maigret url as-is); never via "derived"/"name";
  never Lens matches (source "photos") or LinkedIn mentions.
  ```
- Frontend: new `archiveWrap` section + `renderArchive(o)` reading `o.items`; add ids to `resetReport()`'s two id arrays; `SOURCES.wayback = "ארכיון האינטרנט"`.

**(c) Conflicts**
- **Ownership:** on BS, `via="provided"` is also given to Lens matches and LinkedIn *mentions* (third-party pages), so "strong via" alone is not safe for archiving — filter by source + profile_handle as above (and fix B9).
- Our ruling R5 (exact IG handle excludes other IG URLs from archive) only applies if D1 keeps the exact-handle field. With the picker: confirmed IG accounts are "mine"; unconfirmed name-only candidates are never archived.
- Our early follow-up launch (wayback started as soon as a URL qualifies) doesn't fit BS's staged drain; Stage 2c is the simple fit (≤20 s extra inside the 110 s source deadline — may need D2).

**(d) Approach / size:** Gravatar **S** (copy + ~15 lines wiring + test). Wayback + archive_candidates + section **M** (rewrite archive_candidates + tests against BS fixtures/`tests/helpers.ev`).

---

## 3. Maigret expansion + holehe sensitivity

**(a) Exists on BS?** Partly.
- BS `maigret_src`: `_run_maigret(username, out_dir, timeout)` (Popen, `--top-sites 300 --timeout 7`, no `--enrich`), `parse_report(data, username) -> [{site,url,tags,fields}]` with `FIELD_KEYS=("fullname","bio","location","links")` (strings, `[:300]`), `run(inp, settings, tmp_dir, timeout=115)`; pipeline passes `timeout=TIMEOUTS["accounts"]-5` (=95 s, the "deadline fix" dd99604). Usernames run concurrently via `asyncio.gather`. Fields are put into evidence text. **No** `username`/recursion handling, **no** `likely_you`, **no** derived, sensitive sites **dropped** (count only, no evidence).
- BS `holehe_src`: in-process module API, gathers **all** modules with no semaphore/total cap, `parse_phone_leaks(out)` (**BS-only, keep**), sensitivity by hand list + module name check; sensitive dropped (count only).
- BS `matching.py::name_score(entered, profile_name) -> float` — fuzzy Hebrew-consonant-skeleton vs Latin matching (used by the picker). OURS `inputs.name_matches(fullname, names) -> bool` — strict all-tokens-present, needs `name_en` for Hebrew users.
- **Better:** OURS for Maigret parsing/derived/R8/partial-on-timeout; BS for runtime budget and holehe phone leaks. Combine.

**(b) Plug-in points**
- `maigret_src.run(inp, settings, tmp_dir, timeout=115)` keep BS signature (pipeline passes the budget). Inside: our logic — `tools.resolve_cmd(settings.maigret_cmd, "maigret")` with a final fallback `[sys.executable, "-m", "maigret"]` (BS installs maigret into the app venv via `requirements.txt`; keep that working on Render), `tools.run_tool(...)` per username concurrently, `_read_reports(folder)` for **all** `report_*_simple.json` (recursion writes one file per discovered username), `parse_report` with `_FIELD_ALIASES` + `username`, `via="derived"` + `meta.via_username` for non-typed usernames, `likely_you`, partial results on timeout with note, crash → `RuntimeError` (pipeline → "error").
- Keep BS's `TOP_SITES=300 --timeout 7`; add `--enrich` only if measured to fit 95 s (we measured +1 s at 500 sites).
- `likely_you`: `name_matches(fullname, inp.names())` (put `name_matches` in `matching.py`), optionally OR `max(name_score(n, fullname) for n in inp.names()) >= 0.85` — D5.
- Link-based `likely_you` (account `fields.links` hits a strong URL in the store): BS `EvidenceStore` lacks `has_strong_url`; add it, and change `EvidenceStore.add` merge so `meta["likely_you"]` is OR-merged (BS does `old.meta = {**old.meta, **e.meta}` → a later False overwrites True). Do the link check in `result_events` when building the `accounts` event (port `_accounts_event` logic, including dedupe by normalized URL).
- Accounts dicts gain `likely_you`, `fields`, `via_username` (additive; BS frontend ignores unknown keys).
- R8: sensitive Maigret/holehe hits → `Evidence(title="אתר בקטגוריה רגישה", url="", text=generic, meta={"sensitive": True})` (BS's `hibp.py` already does exactly this for breaches). `_ORDER` already contains accounts/email.
- holehe: keep BS file; add `_tag_for(fn)` category tag (porn→adult, medical→medical) to the sensitivity check (also for `parse_phone_leaks`), `asyncio.Semaphore(20)`, `TOTAL_TIMEOUT_S` with partial results + note, use `core.launch_module` (or keep BS's per-module try/except), R8 evidence.
- `sensitive.py`: BS's list is larger (incl. `.app`, `xxx/sex` tags, more dating sites); ours normalizes punctuation (`re.sub(r"[^a-z0-9]","")`) so "plenty of fish"/"Adult-Friend-Finder" variants match. Merge: BS's lists + our normalization; add `parler`, `babeshows` from ours.
- `prompt.py`: `_VIA_HE["derived"]="שם משתמש שנמצא דרך חשבון אחר"`; render `likely_you` / `via_username` tags in each evidence line (BS renders only `(נמצא לפי …)`); legend line for A: "likely_you = probably the user; otherwise 'ייתכן ש…' + confidence low"; mention redacted sensitive evidence → `sensitive` fact.
- Frontend `renderAccounts(o)`: likely-you first + "כנראה שלך" badge; derived chain groups ("שם המשתמש X … הוביל ל-N חשבונות נוספים") — port `accountItem`, `originSite`, grouping from OURS, reading `o.items`.

**(c) Conflicts**
- **Deadline:** our 120 s concurrent budget doesn't fit BS's `DEADLINE_S=110`/`TIMEOUTS["accounts"]=100`. Use the passed `timeout`. Recursion adds time — measure; if it overflows, cap recursion (`--no-recursion` exists in maigret) or raise BS's deadlines (D2).
- **Ownership bug on BS today (B9b):** recursive maigret hits are labeled `via="username"` (strong), so an IG/FB URL under a *discovered* username can be scraped in Stage 2. Our `derived` fixes it — high priority.
- BS `test_maigret.py` monkeypatches `_run_maigret(username, out_dir, timeout)`; switching to `tools.run_tool` changes the seam — rewrite those 4 tests (use our fixtures `tests/fixtures/maigret/report_*_simple.json`).
- Sensitive evidence now reaches the AI (as redacted lines) → BS reports may gain a "⚠️ מידע רגיש" card they don't show today (D6).

**(d) Approach / size:** Maigret **L** (~150 lines source + store/pipeline/prompt/frontend touches + tests). holehe **S**. sensitive merge **S**.

---

## 4. People around you (relations), posting habits, Instagram tagged/mentions/comments

**(a) Exists on BS?** Partly.
- Instagram: BS already reads `taggedUsers[].username|full_name`, `mentions[]`, nested `location.name` (commit eb15d6e — verified against live Apify output, better than our guessed field handling). BS keeps `meta.date` (YYYY-MM-DD only), `caption`, `tagged`, `image`, `kind`. **Missing:** `latestComments`, full `timestamp` (needed for hours), `extra.timestamps`.
- Facebook: BS `meta.date/text`, no full timestamp.
- Relations category: **absent** (BS `CATEGORIES` has no `relations`; prompt says "family and friends: tagged people, birthday wishes" under the generic `family` category).
- Habits: **absent**. (BS has `birthday.py`, a related deterministic "from your own posts" feature — keep.)

**(b) Plug-in points**
- `sources/instagram.py::run(urls, settings, client, via: dict|None)`: in the post loop add `comments` (≤5 × `ownerUsername: text[:150]`) to text + `meta["comments"]`, `meta["timestamp"]=str(p.get("timestamp") or "")`, collect `timestamps` → `extra["timestamps"]`. Don't touch BS's field names (`date`, `caption`, `tagged`) — `birthday.detect_birthday`, `details_event`, `portrait_photos` read them.
- `sources/facebook.py::run`: `meta["timestamp"]`, `extra["timestamps"]`.
- `app/habits.py` (copy unchanged; needs `tzdata` on Windows — add to requirements).
- `pipeline.run_scan`: collect timestamps in `result_events` for instagram/facebook; after Stage 2 (2c) `habits = compute_habits(timestamps)`; `yield {"type":"habits", **habits}`; pass `habits=habits` to the analyzer.
- `analyze.stream_findings(store, images, inp, settings, photos=(), habits=None)`; `prompt.build_user_content(store, images, inp, photos=(), habits=None)` + `_habits_line(habits)`.
- Relations (provider-agnostic, in `analyze.py`): `CATEGORIES |= {"relations"}`; in `clean_line`: drop relations facts whose `e` doesn't start with an allowed prefix; in `stream_findings`: `keep()` counter, cap 5. Allowed prefixes on BS = **I, F, V (Gravatar), H (GHunt)** — **not R** (on BS R = Lens matches = third-party pages) and not L (LinkedIn mentions are third-party).
- `prompt.SYSTEM_PROMPT`: add the "אנשים סביבך" block (OURS) with the prefix list fixed, partner = "בן/בת זוג", scam framing, fix guidance; add `relations` to the fact JSON category list. Keep BS's portrait, birthday, L/R/P text.
- Frontend: `CAT.relations = ["👨‍👩‍👧","אנשים סביבך"]`; habits section (`habitsWrap`, `renderHabits(o)` reading top-level fields), add to `resetReport()` arrays; `handle()` cases.

**(c) Conflicts**
- **Portrait vs. relations:** BS's prompt already asks for a two-paragraph portrait including "family" in `life`. Make sure relations facts and the portrait don't double-list people (prompt wording, builder call).
- **Gemini:** Render default provider is Gemini flash with low thinking; relations quality there is untested. The I/F/V/H restriction and cap are enforced in code, so safety holds on both providers.
- BS's IG `via_for()` defaults unknown owners to `"provided"` (B10) — collab/other-owner posts would count as "own" for relations/birthday/portrait. Fix while touching the file: default to the batch's via, or skip posts whose `ownerUsername` is not one of the scraped handles.
- Spec anti-goal: third parties appear only by name as written; never scraped. BS scrapes nothing from tagged users — OK.

**(d) Approach / size:** IG/FB timestamps+comments **S**; habits **S**; relations **S–M** (mostly prompt merge + 3 code guards + tests).

---

## 5. Pipeline behaviors

| Behavior | BS today | Recommendation |
|---|---|---|
| Early follow-ups (start IG/FB/Wayback as soon as a qualifying URL arrives) | No — Stage 2 waits for all Stage 1 (incl. Maigret ~95 s). Typed + confirmed IG start in Stage 1 already, so the main case is covered. | **Optional (D2).** Implementing needs `drain()` to iterate `tasks` live (`while tasks:` instead of a `pending` snapshot) and a `launch_followups()` hook in `result_events`. M. Skip unless the owner wants the longer budget/faster discovery. |
| Caps | `IG_CAP=2`, `FB_CAP=1`, LinkedIn 1, Lens 2 photos/30 matches, candidates 6 | Add Wayback 5, relations 5. Same IG/FB caps as ours. |
| Shielded cleanup under anyio cancellation | `finally:` cancels tasks then `await asyncio.gather(*tasks)` **unshielded**, and the `httpx.AsyncClient` `__aexit__` sits outside the finally. Starlette cancels the response task via an anyio scope that re-cancels every await → gather/aclose can be skipped; `tmp.cleanup()` (sync) still runs while Maigret may still be writing. | Port: `with anyio.CancelScope(shield=True): await asyncio.wait(tasks, timeout=CANCEL_WAIT_S)` + client close inside the shield; `tmp.cleanup()` in an inner `finally`. Add `anyio` pin. Test from OURS `test_pipeline` (cancellation test). S. |
| Failed notes never contain exception text | **Already true**: `_run_one` → `note="error"`/`"timeout"`, logs `type(e).__name__`; analysis error constant. | Nothing to port; keep a regression test (`str(exc)` with a fake key never appears in events). Maigret `subprocess.TimeoutExpired` currently becomes `"error"`, not `"timeout"` → fixed by §3. |
| Guarded extras | `result_events` trusts `r.extra` (`accounts.extend(r.extra.get("accounts", []))`, etc.). A malformed extra raises inside `drain()` → **the whole stream dies** (no done event). | Port a slim `_parse(key, res)` validator: run it in `_run_one` after the source returns (bad → `failed/"error"`). S. |
| Deadlines | 110 s sources, 170 s total incl. AI; AI streamed under `total_deadline` | Keep BS's (hosted, presentation). Our 210 s is a D2 decision. |
| Bounded cancel wait | none (gather can wait forever on a stubborn task) | Part of shielded-cleanup slice. |
| Follow-up `source` events repeating running→done | n/a (single launch per stage) | Only relevant if early follow-ups are ported. BS frontend overwrites `prog.states[key]`, progress never goes backwards → compatible. |

---

## 6. Config safety, requirements, logging, middleware

**(a) Exists on BS?** Partly; the dangerous part is **missing**.
- `config.get_settings()` calls `load_dotenv()` (**no override**) then `os.getenv` for everything → shell `ANTHROPIC_MODEL`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `AI_PROVIDER` beat `.env` (B1). With `ALLOW_SERVER_KEYS=true` on the owner's laptop, the owner's **work** `GEMINI_API_KEY` from the shell becomes the server key.
- `analyze._text_stream`: `anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key or None)` — no `base_url` → SDK reads `ANTHROPIC_BASE_URL` (work LiteLLM) (B2); `or None` → SDK falls back to env `ANTHROPIC_API_KEY`.
- `analyze._gemini_text_stream`: `genai.Client(api_key=settings.gemini_api_key)` — verified in installed google-genai: reads `GOOGLE_GENAI_USE_VERTEXAI` (could switch to Vertex), `GOOGLE_GEMINI_BASE_URL` (base URL override), `GOOGLE_CLOUD_PROJECT/LOCATION`, and `GOOGLE_API_KEY`/`GEMINI_API_KEY` when the key is empty (B3).
- Requirements: pinned, single file incl. pytest/respx (no dev split); has `google-genai`, `truststore`, `maigret`; missing `anyio`, `tzdata`.
- Logging: `logging.basicConfig(level=INFO, …)` at import in `main.py`, `httpx/httpcore/anthropic` quieted → **equivalent to ours; nothing to port** (add `google_genai` to the quiet list).
- Middleware: pure-ASGI `SecurityHeaders` (adds `cache-control: no-store`) — **exists**; **no body-size guard** (B11) — matters more on a public Render URL.

**(b) Plug-in points**
- `config.get_settings()`: `path = find_dotenv(usecwd=True)` (behind `_env_path()` for tests); `load_dotenv(path, override=True)`; `file_vals = dotenv_values(path)`; AI/key vars (`ANTHROPIC_API_KEY, ANTHROPIC_MODEL, ANTHROPIC_BASE_URL, GEMINI_API_KEY, GEMINI_MODEL, AI_PROVIDER`) read **only from `file_vals` when a .env file exists**; when no .env file exists (Render), read them from `os.environ` (hosted config lives in Render env vars: `render.yaml` sets `AI_PROVIDER=gemini`, `GEMINI_MODEL`) — D3.
- `Settings.anthropic_base_url = "https://api.anthropic.com"`, `Settings.gemini_base_url = "https://generativelanguage.googleapis.com/"`; neither user-settable via BYOK (`USER_KEY_FIELDS` unchanged).
- `_text_stream`: `AsyncAnthropic(api_key=settings.anthropic_api_key, base_url=settings.anthropic_base_url)`; plus our Claude knobs: `max_tokens=16000`, `output_config={"effort":"medium"}`, `get_final_message()` → `stop_reason=="refusal"` → yield an `error` line (needs the stream fn to yield events or a sentinel; simplest: make `_text_stream` yield a final `'{"type":"error",...}\n'` text line which `clean_line` must then accept — or handle refusal in `stream_findings` via a callback). Keep `betas=["server-side-fallback-2026-07-01"], fallbacks="default"` (BS already has them).
- `_gemini_text_stream`: `genai.Client(api_key=…, vertexai=False, http_options=gtypes.HttpOptions(base_url=settings.gemini_base_url))`.
- `requirements.txt` (runtime) / `requirements-dev.txt` (`-r requirements.txt` + pytest, pytest-asyncio, respx); add `anyio`, `tzdata`. Render's `buildCommand` keeps `pip install -r requirements.txt`.
- `main.SecurityHeaders.__call__`: add our Content-Length > `MAX_BODY_BYTES` → 413 before the app reads the body (12 MB; BS no longer sends screenshots, `images: []`, so even 1–2 MB would do — builder call).

**(c) Conflicts**
- "Only from .env" breaks Render (no .env there) unless the fallback rule above is used.
- BS `tests/test_provider.py::test_settings_read_provider` and `tests/test_byok.py::test_access_codes_parse` set env vars and stub `config.load_dotenv` (lambda with **no args** — will break when called with `(path, override=True)`). Rewrite them to write a tmp `.env` and monkeypatch `_env_path` (as OURS `tests/test_config.py`).
- `request_settings` + BYOK: user keys from the request body are fine; base URLs must stay server-pinned (otherwise a server env var could redirect *users'* keys).

**(d) Approach / size:** **S–M**. First slice of the port (it protects the owner's keys during every later live test).

---

## 7. Frontend sections

BS `static/index.html` structure: login (`step0`) → details (`step1`, keys panel `keysBox`, `myKeys()`) → candidate picker (`stepC`, `renderCands()`, `CAPS={instagram:2,facebook:1,linkedin:1}`) → report (`step3`): progress bar/timer (`setProgress`, `sourcesProgress`), `checklist` (`setSource(o)` with `SOURCES` labels), portrait, facts (`addFact(f)`, `CAT`), "source by source" (`renderDetails`), phone (`phWrap`/`renderPhone`), birthday, accounts (`accWrap`/`renderAccounts`, **sensitive count line already exists**: `accSensitive`), breaches, places (incl. private-account line), tips, sources, extra. Dispatcher `handle(o)` (if/else chain). Reset lists in `resetReport()`.

| OURS section | On BS | Port |
|---|---|---|
| Phone section (numint basics + registered/unchecked sites) | `renderPhone` exists for phone_checks items | Extend `renderPhone(o)` for `kind: registered|unchecked` + `o.line`; keep "not exposed" logic. S |
| Archive section | absent | New `archiveWrap` + `renderArchive(o.items)`. S |
| Habits section | absent | New `habitsWrap` + `renderHabits(o)` (+ `DAY_HE`). S |
| Relations category | absent | `CAT.relations`. XS |
| Accounts likely_you / derived chain | flat list, "· לפי שם משתמש, ייתכן שלא שלך" for !certain | Port `accountItem` + `originSite` + grouping into `renderAccounts`. S |
| Sensitive count line | **exists** (`accSensitive`, breaches line) | none |
| Exact Instagram handle field | absent (picker instead) | Don't port unless D1 says keep. |
| Checklist labels | `SOURCES` lacks phone/gravatar/wayback/google_account | add labels. XS |
| `PLACE_LABELS` (instagram/facebook/google_maps) | `renderPlaces` shows no source label | add when GHunt lands. XS |

Use BS's DOM helpers (`el`, `link`, `safeUrl`) and `textContent` only. Total **M** for the frontend, spread across the feature slices (each slice ships its own section).

---

## 8. GHunt (Task 13, not built) — plug-in points on BS

- New `app/sources/ghunt_src.py` per plan Task 13 (`creds_present()`, `parse_ghunt(data)`, `run(inp, settings, tmp_dir)` key `"google_account"`, via `tools.run_tool`, clean env).
- `evidence.PREFIX["google_account"]="H"`; `pipeline.TIMEOUTS["google_account"]=60`; `DEFAULT_SOURCES["google_account"]=lambda c: ghunt_src.run(c["inp"], c["settings"], Path(c["tmp_dir"]))`; Stage-1 start list; `result_events`: merge `r.extra["places"]` (source `google_maps`) into the `places` list/event.
- `prompt._ORDER` + legend (H: Maps reviews → places/home/routine); relations allowed prefix H.
- Frontend `SOURCES.google_account = "חשבון הגוגל"`, places source label.
- `Settings.ghunt_cmd` (server-only). **Hosted:** the searcher-account cookie file must never be on Render → GHunt is laptop-only (`creds_present()` false → skipped) unless the owner decides otherwise (D4). Its timeout (60 s) fits inside Stage 1 (Maigret is the long pole).
- Spike (fresh Gmail + `ghunt login`) is still the gate.

---

## 9. Bug classes we fixed that also exist on build/scanner

| # | Bug | Where on BS | Severity | Fixed by slice |
|---|---|---|---|---|
| B1 | `load_dotenv()` without override; shell env beats `.env` for `ANTHROPIC_*`, `GEMINI_API_KEY`, `AI_PROVIDER` | `config.get_settings` | **High** on the owner's machine (work LiteLLM URL/model + work Gemini key in shell) | P1 |
| B2 | Anthropic SDK reads base URL from env; `api_key or None` → env key fallback | `analyze._text_stream` | **High** (personal/BYOK key sent to work proxy — the incident we already had) | P1 |
| B3 | google-genai reads `GOOGLE_GENAI_USE_VERTEXAI`, `GOOGLE_GEMINI_BASE_URL`, `GOOGLE_API_KEY` from env | `analyze._gemini_text_stream` | Medium–High | P1 |
| B4 | Tool subprocess inherits full env incl. API keys (`.env` values are in `os.environ` after `load_dotenv`) | `maigret_src._run_maigret` (`{**os.environ}`) | High (same class as numint printing a Gemini key) | P2 |
| B5 | Maigret `subprocess.TimeoutExpired` → source "error", all partial reports (all usernames) lost | `maigret_src._run_maigret`/`run` | Medium | P2/P7 |
| B6 | Failed notes containing exception text | — | **Not present** on BS (constant notes) | keep test |
| B7 | Cleanup not shielded from anyio cancellation; unbounded gather | `pipeline.run_scan` finally | Medium | P8 |
| B8 | Malformed `extra` crashes the whole stream | `pipeline.run_scan.result_events` | Low–Medium | P8 |
| B9 | Ownership leaks: (a) Lens matches and LinkedIn mentions are third-party pages labeled `via="provided"` → a facebook.com/instagram.com profile URL among them becomes a Stage-2 scrape target; (b) Maigret recursive hits labeled `via="username"` (strong) | `lens.run`, `linkedin.run`, `maigret_src.run`, consumed by `evidence.social_candidates` | **High** (scrapes third parties — spec anti-goal) | P4 (a), P7 (b) |
| B10 | IG posts from unknown owners default to `"provided"` (counted as the user's own for birthday/portrait/relations) | `instagram.run.via_for` | Low–Medium | P9 |
| B11 | No request-body size guard on a public URL | `main.SecurityHeaders` | Medium (hosted) | P3 |
| B12 | holehe has no total cap; source timeout drops every result | `holehe_src.run` | Low | P6 |
| B13 | `tools/` not in `.gitignore` | `.gitignore` | Low (once tools are installed) | P2 |
| B14 | asyncio subprocesses unsupported on Windows SelectorEventLoop (BS avoided it; OURS has it) | OURS `tools.run_tool` | Medium (would break on `--reload`) | P2 (port with Popen) |

---

## 10. Recommended porting order (small, safe, each testable)

Each slice = one commit on a branch off `build/scanner`, full `pytest -q` green, no live calls.

| # | Slice | Contents | Test focus | Size |
|---|---|---|---|---|
| P1 | Config & AI-client safety | `.env`-file-only AI vars with "no .env → env" fallback, `override=True`, pinned Anthropic + Gemini base URLs, `vertexai=False`, no `or None`; rewrite BS config tests to tmp `.env` | shell `ANTHROPIC_BASE_URL/MODEL`, `GEMINI_API_KEY`, `GOOGLE_GENAI_USE_VERTEXAI` ignored; clients point at official hosts; BYOK keys still win | S–M |
| P2 | `tools.py` + Maigret on it | Popen-in-thread `run_tool`, cross-platform `clean_env`/`resolve_cmd` (+ `python -m maigret` fallback), `extract_json`; Maigret uses it (behavior otherwise unchanged); `setup_tools.ps1`; `.gitignore tools/` | no KEY/TOKEN/SECRET/PASSWORD in child env; kill on timeout and cancel; missing tool → skipped | M |
| P3 | Hardening basics | body-size guard in `SecurityHeaders`; `requirements-dev.txt` split; `anyio`, `tzdata` pins; quiet `google_genai` logger | 413 on large Content-Length; headers kept | S |
| P4 | Evidence plumbing + ownership fix | new PREFIX letters N/V/W/H; generic source-ID regex; `has_strong_url`; `likely_you` OR-merge; `_ORDER`/legend scaffolding; Lens + LinkedIn-mention evidence get a non-strong via (e.g. `"photo_match"`, `"mention"`) and prompt/birthday/details adjusted | third-party FB URL from Lens/LinkedIn mention never scraped | S–M |
| P5 | Gravatar | source + wiring + accounts merge + checklist label | 200/404 fixtures; verified account feeds Stage 2 | S |
| P6 | holehe + sensitive merge | category tags, R8 redacted evidence, semaphore + partial timeout, merged sensitive lists | sensitive never named in evidence/events | S |
| P7 | Maigret expansion | fields, recursion → derived, likely_you, R8, partial on timeout, crash raise; accounts event fields; frontend badges + chain | derived URL never scraped/archived; Hebrew name + `name_en` → likely_you | L |
| P8 | Pipeline hardening | shielded cleanup + bounded wait; `_parse` guard in `_run_one` | cancel mid-scan cleans temp dir and tasks; bad extra → failed, stream ends with done | S |
| P9 | IG/FB timestamps + comments, habits | IG comments/timestamp, FB timestamp, `habits.py`, habits event/prompt/section; fix `via_for` default | ≥10 posts → habits; collab post not "provided" | S–M |
| P10 | numint + merged phone section | numint source, `numint_items`, `phone` event merge, frontend | garbage/non-zero → failed; missing → skipped; one `phone` event | M |
| P11 | Relations | category, I/F/V/H guard, cap 5, prompt block, Claude knobs (16000 tokens, effort medium, refusal → error), frontend CAT | relations citing G/A/R/L dropped; 6th dropped; both providers | S–M |
| P12 | Wayback + archive | `archive_candidates` (BS model), Stage 2c, archive event + section | cap 5; never Lens/mentions/derived/name-only | M |
| P13 | (optional, D2) early follow-ups / longer budget | live `drain`, launch hook | follow-up starts before Maigret ends | M |
| P14 | Docs/config | README (tools, numint, privacy notes), `.env.example` (`*_CMD`, `ENABLE_*`), `render.yaml` (what's off on hosted) | — | S |
| P15 | GHunt (spike-gated) | Task 13 on BS plug-in points (§8) | per plan | M |
| — | Live E2E (old T12 step 3) | laptop, `.env` keys, `env -u` not needed after P1 | Apify field check for comments | — |

Dependencies: P1 → everything live. P2 before P7/P10/P15. P4 before P5/P7/P11/P12. P7 before P12 (likely_you/derived feed archive). P9 before P11 (comments are relations signals).

---

## 11. Decisions only the owner can make

| # | Question | Options | Recommendation |
|---|---|---|---|
| D1 | Keep our "exact Instagram handle" field? | A: drop — the picker's confirmed IG (max 2) + typed usernames replace it · B: keep, and when filled it is the *only* IG scraped (overrides picker) | A (one ownership model; the picker already says "this is mine") |
| D2 | Time budget / Stage 2 timing | A: keep BS's 110 s sources + 170 s total, staged · B: our ~210 s collection with early follow-ups (Maigret 500 sites + recursion + `--enrich`) | A for the hosted demo; measure Maigret recursion inside 95 s first |
| D3 | Where AI settings come from | A: `.env` file only on the laptop, Render env vars when no `.env` exists · B: `.env` only everywhere (Render needs a secret file) | A |
| D4 | Which CLI tools run on the hosted site | numint (git install, outbound checks from Render IPs), GHunt (searcher cookies — must not live on a shared server), Maigret (already there) | Maigret yes; numint + GHunt laptop-only (skipped on hosted) |
| D5 | "Likely you" matching | A: strict tokens + English name (ours) · B: BS fuzzy Hebrew-skeleton `name_score` · C: strict for archiving, fuzzy only for the badge | C (false positives in archiving touch third parties) |
| D6 | Sensitive sites reaching the AI as redacted lines | A: yes — AI may add a "⚠️ מידע רגיש" card · B: no — count line only (BS today) | A (spec §4 wants the warning) |
| D7 | People-around-you on the public shared site | A: on everywhere · B: laptop only | Owner's call (shows relatives' names to anyone with an access code who scans *themselves*; still only self-scan) |
| D8 | Phone section | one merged section "📞 איפה מספר הטלפון שלך חשוף" with numint sites inside (also listed as certain accounts?) | merged; list numint "yes" sites in accounts too |
| D9 | AI provider for the demo | Gemini flash (BS Render default) vs Claude Sonnet 5.5 (our tuning: refusal fallback, effort, relations tested) | test both on the owner's data after P11 |
| D10 | Gravatar / Wayback on hosted | default on (no keys) or off | on; drop later if they rarely find anything (spec) |
