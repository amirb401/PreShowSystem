# Candidate picker, progress, detailed report — Design

Date: 2026-12-05 · Status: approved by owner in conversation · Extends `2026-12-05-osint-exposure-scanner-design.md`

## Why
Owner's first real scan felt stuck (no progress feedback) and the report showed only counts ("16 on Google") — users must *see* what is exposed and how. Profiles found by name alone are never scraped automatically (ownership rule), so the user should be able to look at likely profiles and confirm which are theirs.

## 1. Timer + progress
- Report screen shows elapsed `m:ss` (client-side) and a progress bar with %.
- Sources share 0→80% equally (finished/started); AI findings move 80→99%; `done` = 100%. Never moves backwards.
- A line under the bar names what's running.

## 2. "Which of these is you?" step (after details, before screenshots/scan)
- `POST /api/candidates` (Bearer token from `/api/start`) → `{candidates: [...]}`, ≤ 6 items, ~20–40 s.
- Discovery via SerpAPI: `site:instagram.com "<name>"`, `site:facebook.com "<name>"`, and the same two for the email's local part when given; plus Instagram/Facebook profile URLs found by the phone/email Google queries. Profile URLs only (no posts/groups). Merge by platform+handle. User-provided usernames are already scanned and are not shown as candidates.
- Instagram candidates enriched with one Apify `details` call: picture, full name, bio, followers, private.
- Facebook candidates: name from the Google title, thumbnail from SerpAPI if present.
- Pictures are fetched by the server and returned inline as `data:` URLs (host allowlist: `*.cdninstagram.com`, `*.fbcdn.net`; ≤ 300 KB; 8 s). No open image proxy.
- **Match %** (0–99) from explainable signals, each producing a Hebrew reason line:
  - name similarity (Hebrew→Latin transliteration, token-order insensitive, fuzzy)
  - username similarity to the entered usernames / email local part
  - found through the phone or email (strong signal)
  - Israel signals in bio
- User ticks theirs (max 2 Instagram + 1 Facebook = existing scrape caps) → `/api/analyze` body gets `confirmed: [urls]`. Server accepts only Instagram/Facebook profile URLs. Confirmed accounts are scraped in stage 1 with `via="provided"`.
- Skippable. If SerpAPI is missing → step shows "no candidates" and continues.

## 3. Detailed report
- New stream event `details` after each Google / Instagram / Facebook source: structured items (title, url, snippet, via; for Instagram profile: name, bio, followers, private, picture; posts: date, place, caption, tagged).
- New always-visible section "What we found, source by source": Google grouped by what found it (phone / email / username / name), Instagram profile card + posts, Facebook posts. Existing accounts/breaches/places lists stay.
- Google results on sensitive-category domains are dropped at the source (also closes a deferred review minor).

## Non-goals
Face matching; scraping unconfirmed name-only profiles; more than the existing caps.
