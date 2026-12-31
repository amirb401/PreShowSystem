# Handover — PreShowSystem (OSINT exposure scanner)

Last updated: 2026-12-31. Covers the work sessions of 2026-12-08 … 2026-12-13.

## Where things are

| What | Where |
|---|---|
| The real app (deployed) | branch **`build/scanner`** on GitHub — Render auto-deploys from it |
| Last pushed commit | `cf713cd` (all tests green: 431 passed) |
| Port work branch | `port/v2-onto-scanner` (identical to `build/scanner`; can be deleted) |
| Old parallel build | local-only branch `amirb401/PreShowSystem` (never pushed; everything useful was ported; delete after GHunt) |
| Design docs | `docs/superpowers/specs/2026-12-09-port-v2-onto-scanner-design.md` (owner decisions D1–D10, binding), `…-map.md` (technical map), plan `docs/superpowers/plans/2026-12-09-port-v2-onto-scanner.md` |

Local-only files that must never be committed (all git-ignored): `.env` (keys), `backup.txt`, `tools/` (installed CLI tools), `.superpowers/` (working notes).

## What was done

1. **FOSS OSINT tools chosen** (professor's request): Maigret (expanded), numint (phone), Gravatar, Wayback Machine, GHunt (pending). Rejected as duplicates or impractical: Sherlock, tookie-osint, social-analyzer, PhoneInfoga, Osintgram. megadose/ignorant is the numint fallback.
2. **Discovered two diverged builds**; `build/scanner` is the base. All v2 work was ported onto it in 17 planned tasks (15 done, each reviewed), then a whole-branch review and one fix wave.
3. **Added on `build/scanner`:**
   - Key safety: AI settings come only from the `.env` file when one exists (the laptop shell has work LiteLLM / Gemini variables that must never win); official API hosts are pinned for Claude and Gemini; tools run with a clean environment (no KEY/TOKEN/SECRET/PASSWORD variables).
   - Windows-safe tool runner (Popen in a thread, process-tree kill on timeout/cancel, off the event loop).
   - Third-party pages (Lens matches, LinkedIn mentions, Maigret recursive hits, name-only results) are never scraped, archived, or cited for relations.
   - Optional exact Instagram handle (overrides the picker; validated — post/share links are rejected with a Hebrew error).
   - Gravatar, numint (merged into the single phone section), Wayback archive section, expanded Maigret ("likely you" strict for scraping/archiving, fuzzy only for the badge; recursion; partial results on timeout), holehe hardening.
   - Sensitive sites: shown by name only inside the collapsed "⚠️ מידע רגיש" section, closed by default, excluded from the PDF; the AI only gets a count.
   - People around you (relations): only from the user's own posts (I/F/V/H, not someone else's post), max 5, partner always "בן/בת זוג" / "בן/בת זוג לשעבר", pets count; also named in the "how a stranger would describe you" portrait.
   - Posting habits section; Instagram comments + timestamps.
   - 210 s collection with early follow-ups (Instagram/Facebook/Wayback start as soon as a qualifying URL appears), 300 s whole-scan cap.
   - Pipeline hardening: cleanup survives a closed browser tab; a malformed source result fails only that source.
   - UI: Instagram handle shown in the checklist row; all "how to remove it" fixes moved to one collapsible section at the bottom (prints expanded).
   - Docs: README (Hebrew), `.env.example`, `render.yaml` (numint in the build command, `HOSTED`, `ENABLE_*`).

## Open items

### 1. GHunt (Task 16) — waiting on the owner
Owner steps (walkthrough was given in the session):
1. Create a **fresh project Gmail** (never personal / university).
2. Separate browser profile signed in to it + the **GHunt Companion** extension.
3. In your own PowerShell (login is interactive):
   ```powershell
   cd <repo>
   $env:PYTHONUTF8 = "1"   # GHunt prints emoji; the Windows console needs UTF-8
   .\tools\ghunt\Scripts\ghunt.exe login        # option 1 (Companion), or 2 (paste base64 cookies)
   .\tools\ghunt\Scripts\ghunt.exe email <address> --json ghunt-1.json   # for each of the 3 team emails (with their OK)
   ```
4. Don't paste the JSON anywhere — it holds teammates' real data.

Then the implementer: gate (drop GHunt if outputs only have name + photo) → scrubbed fixture → `app/sources/ghunt_src.py` per plan Task 16 (laptop only: `settings.hosted` → skipped; add `hosted` to config; evidence letter H; Maps review places merged into the places section labeled Google Maps; checklist label "חשבון הגוגל"; README login section) → tests → review → live check → push. Note for the implementation: the tool env must also carry `PYTHONUTF8=1` (GHunt crashes on cp1252 consoles otherwise).

### 2. Live checks still to do (Task 17)
- Claude vs Gemini on the same scan (owner decision D9) — add `GEMINI_API_KEY` to `.env`, restart, compare; then set `AI_PROVIDER` in Render if needed.
- Verify the "fixes" section prints expanded in the PDF and the sensitive section does not print.
- Phone-width (375 px) check with real data.
- One hosted scan on Render: build log shows numint installed; numint may show "couldn't check" from a cloud IP (expected).

### 3. Known minor issues (non-blocking)
- `find_dotenv` walks parent folders — run the app from the repo root.
- Request size guard doesn't catch chunked uploads without Content-Length (fine for an access-code site; fix before any fully public site).
- holehe sensitive category tag is keyed by the module function name (matches holehe 1.61).
- Gravatar URL scheme check is case-sensitive (fails safe).
- Maigret "origin site" label uses a substring match (cosmetic); an unexpected exception type loses partial Maigret results.
- Missing-`url` account dicts are accepted; temp dir could leak if the HTTP client constructor itself raises (very unlikely).
- Posting habits also count stage-2 guessed Instagram accounts and all Facebook posts.
- Phone section's "nothing found" line is hidden when only "couldn't check" items exist.
- Wayback slots are first-come under early follow-ups (not strictly priority-ordered).
- Under `pytest -W error`, a few older tests warn about unclosed fixture files; one deadline test has a 0.2 s timing margin.
- Linux: a hard server crash can orphan a running tool process (new session); Maigret's per-username gather doesn't cancel siblings when one raises.

### 4. Cleanup after GHunt
- Delete local branch `amirb401/PreShowSystem` and `port/v2-onto-scanner`.
- Delete `C:\Users\amir.blizovsky\osint-spike\` (holds raw numint output with the owner's real number) and the `.superpowers/` working notes.
- Consider rotating the Gemini key that lives in the Windows environment (it was printed once by numint when run by hand, before the app stripped keys from tools).

## Decisions made on the owner's behalf (review these)
Owner decisions D1–D10 are in the design doc. Calls made by the assistant during implementation, each with what it costs if wrong:
- AI never receives sensitive site names, even though the UI shows them (D6) — cost: the AI can only add a generic warning card.
- Partner always gender-neutral, including "בן/בת זוג לשעבר" — cost: slightly less natural Hebrew.
- The bottom "how to remove it" section prints fully expanded in the PDF — cost: longer PDF; easy to change to hidden.
- Claude path: `max_tokens` 16000 (plan said 6000; adaptive thinking shares the budget), effort "medium", server-side refusal fallback — cost: slightly higher token spend.
- numint runs on the hosted site too (only GHunt was restricted to the laptop) — cost: numint mostly "couldn't check" from Render IPs.
- Maigret runs up to 3 usernames concurrently under one 120 s budget — cost: heavier parallel network load.
- holehe sensitivity uses the module category (porn/medical) plus a hand list — cost: none observed.
- When the exact Instagram handle is set, other Instagram URLs are never archived and the picker drops Instagram look-alikes before its 6-candidate cap — cost: fewer archived pages / picker suggestions.
- Link-based "likely you" counts only phone/email/picker-confirmed accounts, never Maigret's own hits; recursive (derived) hits are never "likely you" — cost: fewer "probably yours" badges.
- Maigret hits enter the Wayback archive only when "likely you" (corrects a plan step that contradicted D5) — cost: fewer archived pages.
- Follow-up launches are skipped in the last 15 s of collection — cost: a very late account isn't scraped.
- No "skipped" row for follow-ups that never launched (matches build/scanner's UI) — cost: those sources don't appear in the checklist.
- Test fixtures were scrubbed of the owner's phone number and a leaked key line — cost: none.
