# Port v2 additions onto build/scanner — Design

Date: 2026-12-09
Status: approved by owner (decisions below)

## Why
Two implementations diverged: `build/scanner` (the team's real, improved version: candidate picker, Gemini/Claude provider, BYOK, login codes, LinkedIn, Lens, portrait, birthday, phone checks, Render) and `amirb401/PreShowSystem` (built separately from `main` with the v2 design `2026-12-05-osint-exposure-scanner-design.md`: numint, Gravatar, Wayback, Maigret expansion, people around you, posting habits, hardened tool runner, key-safety fixes). `build/scanner` is the base; v2 additions are ported onto it on branch `port/v2-onto-scanner`. Nothing on `build/scanner` is removed unless a decision below says so.

Technical mapping, conflicts, bug list and slice order: `2026-12-09-port-v2-onto-scanner-map.md` (the "map"). Feature behavior: the v2 design doc. Where the three disagree, this document wins, then the map, then the v2 doc.

## Owner decisions (2026-12-09)
| # | Decision |
|---|---|
| D1 | Keep the **exact Instagram handle** field as an optional override: when filled, it is the ONLY Instagram account scraped (overrides picker-confirmed and discovered IG accounts); when empty, build/scanner's picker + typed usernames decide as today. |
| D2 | Use the v2 **~210 s collection budget with early follow-ups** (depth over speed): Maigret 500 sites + recursion + `--enrich` if it fits; follow-ups (Instagram/Facebook/Wayback) start as soon as a qualifying URL arrives. Replace build/scanner's 110 s / 170 s budget accordingly (whole scan target ~4 min). |
| D3 | AI/key settings come from the `.env` file only when a `.env` exists (laptop); when no `.env` exists (Render), from environment variables. Explicit official base URLs for Anthropic and Gemini clients; never Vertex/proxy unless explicitly configured. BYOK request keys still win. |
| D4 | GHunt runs on the laptop only (skipped on hosted, with a note). numint and Maigret run everywhere. Revisit GHunt hosting later. |
| D5 | "Likely you": strict token match on Hebrew name OR English name for anything that triggers scraping/archiving; build/scanner's fuzzy Hebrew `name_score` only for the "probably yours" badge/ranking. |
| D6 | **Sensitive sites change (supersedes v2 R8 for the UI):** sensitive accounts/breaches are shown BY NAME to the person, but only inside a collapsible "⚠️ מידע רגיש" section, closed by default. The AI never receives sensitive site names (only a generic count line) and may add a generic warning card. Sensitive names are excluded from the PDF export. |
| D7 | People around you (relations) is on everywhere (laptop and hosted). Still only from the user's own I/F (+ Gravatar/GHunt) evidence; relatives' accounts never scraped; cap 5; partner "בן/בת זוג". |
| D8 | One merged phone section: build/scanner's phone checks + numint registered sites; numint "yes" sites also appear as certain accounts. |
| D9 | AI provider for the demo: test both Claude Sonnet 5.5 and Gemini on the owner's data after relations is ported, then choose. Claude path keeps v2 settings (server-side fallback default, effort medium, 16000 max tokens, refusal → error). |
| D10 | Gravatar and Wayback on by default everywhere (`ENABLE_*` switches); drop later if they rarely find anything. |

## Evidence letters (map §0)
Keep build/scanner's existing letters. New: N = numint/phone registrations, V = Gravatar, W = Wayback, H = GHunt.

## Must hold after the port (non-negotiable, from both specs)
- Tool subprocesses (Maigret, numint, GHunt) get a clean env with no KEY/TOKEN/SECRET/PASSWORD variables; Windows-safe subprocess handling (Popen-in-thread, as build/scanner does); killed on timeout/cancel.
- Third-party pages (Lens matches, LinkedIn mentions, Maigret recursive hits) are never scrape or archive targets.
- Failed notes/logs never contain exception text; logs at most masked phone + counts.
- Cleanup (temp dirs, clients) survives anyio cancellation; malformed source output fails one source, not the stream.
- Links shown only from collected evidence URLs; nothing persisted.
