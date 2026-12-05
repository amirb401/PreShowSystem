# Candidates, Progress, Detailed Report — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use `- [ ]`.

**Goal:** Add the candidate-picker step, a timer/progress bar, and a source-by-source detailed report.
**Architecture:** New pure modules `app/matching.py` (scores) and `app/candidates.py` (discovery + enrichment); new route `/api/candidates`; `/api/analyze` accepts `confirmed`; pipeline emits `details` events; frontend adds a step and two report sections.
**Tech Stack:** as existing (FastAPI, httpx, respx, pytest-asyncio).
**Spec:** `docs/superpowers/specs/2026-12-05-candidates-progress-details-design.md`

## Global Constraints
- Caps unchanged: IG 2, FB 1 scraped. Candidates ≤ 6.
- Image fetch: hosts ending `.cdninstagram.com` or `.fbcdn.net` only, https only, ≤ 300 KB, 8 s; returned as `data:` URL.
- No new logging of identifiers. Tests make no live calls.
- UI text Hebrew, all DOM text via `textContent`, URLs through `safeUrl`, images only `data:image/` URLs.

## Review Focus
1. Hebrew name vs. English profile name → high name score (`test_hebrew_name_matches_english`).
2. `confirmed` containing a non-profile or foreign URL → ignored (`test_confirmed_filtered`).
3. Image host not allowlisted / oversized → no image, candidate still returned (`test_image_rejected_host_and_size`).
4. SerpAPI missing → empty candidates, 200 (`test_candidates_without_serpapi`).
5. Stage-2 sources added late → progress never decreases (frontend; manual check).

### Task 1: matching.py
**Files:** Create `app/matching.py`; Test `tests/test_matching.py`
**Produces:** `translit(s: str) -> str` (Hebrew letters → Latin approximation, lowercase, other chars kept); `name_score(entered: str, profile_name: str) -> float` (0..1, token-order insensitive, uses translit on both, difflib ratio max over orderings, plus first-name-only partial); `username_score(handle: str, hints: list[str]) -> float` (0..1, ignores `._-` and digits); `match(entered_name, hints, handle, profile_name, bio, strong: bool) -> tuple[int, list[str]]` → score 0–99 = round(55·name + 25·user + (20 if strong) + (5 if Israel signal)) capped 99, and Hebrew reason strings for each signal that contributed.
- [ ] Tests: `test_hebrew_name_matches_english` ("עמיר בליזובסקי" vs "Amir Blizovsky" ≥ 0.75), `test_reordered_names`, `test_unrelated_low` (< 0.4), `test_username_score` ("amir.b92" vs ["amirb"] ≥ 0.7), `test_match_strong_and_reasons`, `test_cap_99`. Run → FAIL → implement → PASS → commit.

### Task 2: candidates.py
**Files:** Create `app/candidates.py`; Modify `app/evidence.py` (export `profile_handle(url, platform)`); Test `tests/test_candidates.py`
**Consumes:** `google._search`, `apify.run_actor`, `matching.match`, `ScanInput`, `Settings`.
**Produces:** `async discover(inp, settings, client) -> list[dict]` with keys `platform, url, handle, name, bio, followers, private, image, score, reasons`; sorted by score desc, ≤ 6; excludes handles equal to provided usernames. `async fetch_image(url, client) -> str` (data URL or "").
- [ ] Tests (respx): `test_discover_merges_and_scores`, `test_strong_via_phone`, `test_excludes_provided`, `test_candidates_without_serpapi`, `test_image_rejected_host_and_size`, `test_apify_failure_still_returns_candidates`. Run → FAIL → implement → PASS → commit.

### Task 3: API + pipeline confirmed accounts
**Files:** Modify `app/main.py`, `app/pipeline.py`; Test `tests/test_api.py`, `tests/test_pipeline.py`
**Produces:** `POST /api/candidates` → `{candidates}` (401 bad token); `/api/analyze` body `confirmed: list[str]` filtered by `filter_confirmed(urls) -> (ig: list[str], fb: list[str])` in pipeline (caps applied); `run_scan(..., confirmed: list[str] = ())`; confirmed IG joins stage-1 IG urls, confirmed FB starts facebook in stage 1; stage-2 skips handles already scraped.
- [ ] Tests: `test_candidates_route`, `test_candidates_requires_token`, `test_confirmed_filtered`, `test_confirmed_ig_and_fb_scraped_in_stage1`. Run → FAIL → implement → PASS → commit.

### Task 4: details events + richer evidence meta + sensitive Google filter
**Files:** Modify `app/pipeline.py`, `app/sources/google.py`, `app/sources/instagram.py`; Tests.
**Produces:** event `{"type":"details","source": key, "items":[...]}` after google/instagram/facebook `done`; Google items `{title,url,snippet,via}`; IG items `{kind:"profile",url,name,bio,followers,private,image?}` / `{kind:"post",url,date,place,caption,tagged}`; FB `{url,date,text}`. Google drops results whose host is sensitive.
- [ ] Tests: `test_details_event_google_grouped_fields`, `test_details_instagram_structured`, `test_google_drops_sensitive_domains`. Run → FAIL → implement → PASS → commit.

### Task 5: Frontend
**Files:** Modify `static/index.html`
- [ ] Step "Which of these is you?" between details and screenshots (4 steps): spinner while `/api/candidates` runs; cards with picture (only `data:image/`), name, @handle, bio, followers, link, match % badge, reasons; checkbox; enforce max 2 IG + 1 FB; "continue"/"none of these".
- [ ] Progress bar + timer + "now running" line; monotonic %.
- [ ] "What we found, source by source" section rendering `details`.
- [ ] Manual check in Chrome: full flow with synthetic data; no console errors. Commit.

### Task 6: Live check + docs
- [ ] Live: candidates on a public brand name (no private person); README update; full suite; commit + push.
