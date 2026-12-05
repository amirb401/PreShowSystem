# OSINT Exposure Scanner ("מה יודעים עליי?") — Design

Date: 2026-12-05
Status: draft, awaiting approval

## 1. Intent

An MBA final project. A person enters details about **themselves** (name, phone, email, usernames, all optional) and the system shows what a stranger could find about them in public sources. Results are grouped by category with examples, plus how to hide or remove each one. The goal is education: show people how exposed they are, in a way that makes them want to act.

A working prototype exists in `../privacy-scan/privacy-scan/` (Netlify edge functions + one HTML page, Hebrew/RTL). This project **evolves that prototype**. Its UX, report style, and AI prompt are kept. The backend moves to Python so it can run OSINT tools.

## 2. Goals

- Accept any combination of: full name, Israeli mobile number, email, one or more usernames. More input → richer report.
- Collect public information from:
  1. Google search (name, phone formats, email, each username) — SerpAPI, as in the prototype.
  2. Username enumeration across sites — **Maigret**.
  3. Sites the email is registered on — **holehe**.
  4. Data breaches for the email — **Have I Been Pwned** (optional, paid key).
  5. Instagram public profile + recent posts, including tagged locations and captions — **Apify**.
  6. Facebook public posts — **Apify**, best effort (expected to return little without login).
  7. User-uploaded screenshots of their own profiles as a stranger sees them (kept from the prototype, mainly for Facebook).
- Use Claude to turn all collected evidence into "mentalist-style" findings (category, risk, source, confidence, how to fix), including **locations, trips and routines** inferred from posts.
- Stream progress and findings to the page as they arrive.
- Nothing persisted: all data lives in memory for one request and is discarded.

## 3. Non-goals (for now)

- Real SMS / email verification. The prototype's **test-mode password** is the only gate during development (decision by the project owner; real verification of phone and email comes before the presentation).
- Deployment. Runs locally. Hosting (Render/Railway) is a later step.
- Accounts, history, database, payments.
- Non-Israeli phone numbers.
- Face recognition of any kind.

## 4. Anti-goals (failure even if it works)

- Becoming a lookup tool for other people. Until verification exists: the server binds to `127.0.0.1` only, and every scan requires the test password.
- Storing or logging personal data. Logs contain at most a masked phone and source counts.
- Inventing findings. Every finding must point to a piece of collected evidence; links shown to the user come only from real collected URLs, never from AI text (the prototype already enforces this for Google results; extend to all sources).
- Inferring sensitive traits (health, religion, sexual orientation, politics). Keep the prototype's rule: flag "a source may expose sensitive info" without details.

## 5. Approaches considered

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| A | **Python FastAPI backend + the existing single HTML page** | Small amount of frontend JS to extend; full control over the report look; Python OSINT tools plug in natively | **Chosen** |
| B | Streamlit | Fastest to build, but looks like a data tool and handles live streaming poorly → weaker demo | Rejected |
| C | Next.js frontend + Python worker | Most polished, but two runtimes to run and maintain | Rejected, overkill |
| — | Keep Netlify edge functions | Can't run Python tools; edge timeouts too short for Maigret/Apify (30–120 s) | Ruled out by the new sources |

## 6. Architecture

```
PreShowSystem/
  app/
    main.py            FastAPI app, routes, static files
    config.py          env/.env loading, which sources are enabled
    session.py         HMAC session token (port of lib.js signToken/verifyToken)
    phone.py           Israeli phone normalize/mask/local formats (port of lib.js)
    pipeline.py        orchestrates sources, emits NDJSON events
    evidence.py        Evidence item model + ID assignment (G1, A1, E1, B1, I1, F1, S1)
    analyze.py         Claude call, prompt, line parsing/cleaning (port of analyze.js)
    sources/
      google.py        SerpAPI
      maigret_src.py   Maigret
      holehe_src.py    holehe
      hibp.py          Have I Been Pwned
      instagram.py     Apify Instagram
      facebook.py      Apify Facebook
  static/index.html    evolved from prototype public/index.html
  requirements.txt
  .env.example
  README.md            setup + run on Windows
```

The prototype folder is left untouched.

### Routes
- `POST /api/start` — replaces send-code + verify-code while in test mode. Body: `{name?, phone?, email?, usernames?: string[], consent: true, test_code}`. Validates consent, test code, at least one identifier, phone format if given. Returns a signed token (30 min) carrying the inputs. The SMS/email verification routes are added later behind the same token.
- `POST /api/analyze` — `Authorization: Bearer <token>`, body `{images: [...]}` (same limits as prototype: 8 images, jpeg/png/webp, ~9 MB base64). Returns `application/x-ndjson` stream.

### Pipeline (inside `/api/analyze`)

**Overall deadline: ~150 s** from request to final summary (a live demo must not stall). Sources that miss their window are reported as `failed`/timed out and analysis proceeds. *(Builder-check call.)*

**Stage 1 — in parallel, each with its own timeout:**
- Google: up to 1 query per provided identifier: `"name"`, `"050…" OR "050-…"`, `"email"`, `"username"` per username (cap 3 usernames).
- Maigret on each username (cap 3), limited to top ~500 sites for speed. Keep only claimed accounts, with URL and any profile fields Maigret extracts (full name, bio, location, links).
- holehe on the email: list of sites where the email is registered.
- HIBP on the email: breach names, dates, data classes.

- Instagram for **user-provided** usernames starts here too (no need to wait for Stage 1).

**Stage 2 — social scraping of accounts discovered in Stage 1, Instagram and Facebook in parallel:**
- **Ownership rule** *(builder-check call)*: a discovered social URL is only scraped if it was found through a *strong* identifier — the phone, the email, or a user-provided username (Google query on that identifier, or Maigret on that username). URLs found only through a name search are **never scraped**; they appear only as low-confidence "possibly you" Google findings. This prevents scraping a namesake's posts.
- Instagram candidates = user-provided usernames (already started in Stage 1) + Instagram URLs that pass the ownership rule. Cap 2 accounts total.
- Apify Instagram profile + last ~30 posts per account: bio, follower counts, privacy flag, post captions, timestamps, `locationName`, tagged users.
- Facebook candidates = facebook.com profile URLs from Stage 1. Cap 1. Apify Facebook posts actor; any failure/empty result is reported as "Facebook: not publicly visible" (that itself is a positive message to the user).

**Stage 3 — analysis:**
- All evidence is numbered by source prefix (G=Google, A=accounts/Maigret, E=email/holehe, B=breaches, I=Instagram, F=Facebook, S=screenshot) and sent to Claude together with the screenshots, using the prototype's prompt extended with: the new evidence types; explicit instruction to extract places, trips (place + approximate date), home area and routines from Instagram/Facebook posts; the rule that findings must cite evidence IDs.
- Claude streams JSON lines as in the prototype; the server validates/cleans each line and resolves the cited evidence ID to the real URL.

### Stream events (NDJSON, one object per line)
Existing: `status`, `fact`, `tip`, `summary`, `error`, `done`.
New:
- `source` — `{type:"source", key:"google|accounts|email|breaches|instagram|facebook", state:"running|done|skipped|failed", count?:n, note?:"…"}`. Drives a live checklist.
- `accounts` — deterministic list of found accounts `{site, url}` (from Maigret + holehe), shown even if the AI fails.
- `breaches` — deterministic list `{name, date, data}`.
- `places` — deterministic list from Instagram `locationName` + post date + post URL.

`fact` gains categories `accounts` and `breaches` alongside the prototype's list.

Rules for the deterministic lists *(builder-check calls)*:
- **Accounts:** Maigret results are labeled in the UI as "accounts using your username — not all may be you". holehe results (email-based) are shown as certain.
- **Sensitive sites:** sites in sensitive categories (dating, adult, health, religion, politics — use Maigret's site tags plus a small hand-kept list for holehe) are **never named**. They are collapsed into one line: "registered on N site(s) in a sensitive category". Same rule for breach names that reveal a sensitive site.
- **Places:** only from accounts that passed the ownership rule.

### Source behavior rules
- Missing API key → source emits `skipped` with a note ("no key configured"); scan continues.
- Timeout or error → `failed`, scan continues. Suggested timeouts: Google 15 s, holehe 60 s, Maigret 120 s, HIBP 15 s, Apify 120 s each.
- Analysis runs with whatever evidence was collected. If there is no evidence and no screenshots, send the prototype's "we found almost nothing" summary.
- Name-only Google results may be another person with the same name; keep the prototype's low-confidence handling.

## 7. Frontend changes (static/index.html)

Keep: look, Hebrew RTL, steps, screenshot step, streamed fact cards, tips, sources list, PDF export, "extra things to check" section.

Change:
- **Step 1:** fields for name, phone, email, usernames (comma-separated) — all optional, at least one required; consent checkbox reworded to cover email and usernames; test password field on the same card (the SMS step returns later).
- **Step 4 (report):** add a live checklist of sources (Google ✓ 12 results · Accounts ✓ 14 sites · Email ✓ 6 sites · Breaches ✓ 3 · Instagram ✓ 30 posts, 7 places · Facebook — not public). Under the AI findings, add three deterministic sections: "Where you have accounts", "Breaches your email appeared in", "Places you posted from" (with dates and links).
- Remove the static HIBP tip from "extra" when the breach check actually ran.

## 8. Configuration (.env)

| Variable | Required | Notes |
|---|---|---|
| `TOKEN_SECRET` | yes | ≥32 random chars |
| `TEST_MODE_CODE` | yes (for now) | test password gate |
| `ANTHROPIC_API_KEY` | yes | |
| `ANTHROPIC_MODEL` | no | default `claude-sonnet-5-5` (as prototype) |
| `SERPAPI_API_KEY` | no | Google source disabled without it |
| `APIFY_TOKEN` | no | Instagram/Facebook disabled without it |
| `HIBP_API_KEY` | no | breach source disabled without it |

## 9. Constraints

- Windows 11, Python 3.12, no Docker. Must run with `pip install -r requirements.txt` + `uvicorn` in a venv.
- Maigret and holehe are invoked through their Python APIs or as subprocesses — builder's choice; subprocess with JSON output is acceptable if the API is unstable. Any temp files go to a per-request temp dir that is deleted afterwards.
- Cost per scan should stay within free tiers during testing (SerpAPI 250/month: ~4–6 queries per scan; Apify free monthly credit).

## 10. Deferred decisions

- **What verification will gate** (e.g. whether a username-only scan is allowed once SMS/email verification exists). The owner decided this will be reworked later; for now `/api/start` accepts any one identifier behind the test password. Keep validation in one place (`/api/start` + one frontend function) so it is cheap to tighten.

## 11. Left to the builder

- Exact Apify actor IDs and input shapes (verify current ones; e.g. `apify/instagram-scraper`, `apify/facebook-posts-scraper`).
- Maigret vs. Sherlock invocation details (Maigret chosen because it is a Sherlock fork with more sites and profile parsing; Sherlock not included).
- Exact prompt wording changes, within the rules above.
- Test approach: unit tests for phone normalization, token, evidence ID resolution, AI-line cleaning, and each source's parsing with recorded sample outputs; no live API calls in tests.
