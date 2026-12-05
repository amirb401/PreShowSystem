# Own-username card, phone-exposure checks, bring-your-own-keys hosting — Design

Date: 2026-12-05 · Status: approved by owner in conversation

## 1. Entered Instagram usernames appear in the picker
- Problem: usernames the user typed were excluded from candidates (they are scraped anyway), so the user thought they were ignored.
- Change: each entered username is enriched (Apify details) and shown first as a card with `entered: true`, label "✓ הזנת אותו", checkbox locked on. Counts toward the IG cap of 2. If Apify returns nothing for it: card says no Instagram account was found with that name.

## 2. Phone-exposure checks (from data already collected)
New deterministic report section "📞 איפה מספר הטלפון שלך חשוף" + the same facts reach the AI.
1. **Your number in public text**: every collected evidence text (Google snippets, Instagram bio/captions, Facebook posts) is scanned for the entered phone in common formats (`050-1234567`, `0501234567`, `+972 50…`, `972501234567`, spaced). For the user's *own* accounts (via `provided`) any Israeli mobile number found is reported too ("a phone number appears in your bio").
2. **Partial number through password reset**: holehe's `phoneNumber` field (masked, e.g. `+972 •• ••• ••12`) for sites where the email exists → "site X reveals part of your phone number".
3. **Breaches with phone numbers**: HIBP breaches whose DataClasses include "Phone numbers" (needs HIBP key).
- Event: `{"type":"phone","items":[{"kind":"exact|own_profile|partial|breach","where":..., "url":..., "detail":...}]}`, cumulative.
- Sensitive-site rule still applies (no names of sensitive sites).

## 3. Shared website, bring-your-own-keys (for the presentation)
- **Access codes per person** instead of one test password: `ACCESS_CODES="amir:1234,dana:xxxx"` (name:code). `/api/start` accepts any valid code; consent log line records the code's *name* only. `TEST_MODE_CODE` still works as a single code (back-compat).
- **"⚙️ המפתחות שלי" panel**: Gemini / Claude / provider choice / SerpAPI / Apify / HIBP. Saved only in that browser (`localStorage`), sent with each `/api/candidates` and `/api/analyze` request in the JSON body (`keys`). Server builds per-request settings from them; never stored, never logged, never put in the token.
- **Server keys** from `.env` are used only when `ALLOW_SERVER_KEYS=true` (owner's laptop). On the hosted site it's off, so nobody spends the owner's keys by accident.
- **Hosting**: Render free web service from the private GitHub repo. `render.yaml` + `PORT`/`0.0.0.0` start command. HTTPS by Render. Owner signs up and connects the repo; owner sets `ACCESS_CODES` and `TOKEN_SECRET` in Render's dashboard.
- Known limits: free plan sleeps after inactivity (~1 min cold start); Maigret is the heaviest part (RAM) — fine for a handful of testers.
- This deliberately relaxes the original "127.0.0.1 only" rule (owner's decision for the presentation); per-person access codes are the gate until SMS/email verification.
