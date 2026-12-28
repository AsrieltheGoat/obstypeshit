# AGENTS.md

Instructions for AI agents working in this repository.

## Project Overview

Unified OBS overlay system for maimai DX tournament streams. A single-file Flask app
(`combined/app.py`) serves an admin panel, organizer console, and transparent overlay pages
that are added as OBS Browser Sources. Primary state is persisted in SQLite (`data.db`, WAL mode)
and mirrored to `state.json`; overlay pages use SSE (`/api/events`) or poll `/api/state` once per second.

**Run:** `python combined/app.py` → http://127.0.0.1:5000

**Dependencies:** `flask`, `markupsafe` (Python 3, installed globally).

## Structure

```
combined/
├── app.py                 # Entire application: routes, admin panel, templates, engine
├── data.db                # Primary SQLite database (WAL mode: tournament_meta, teams, matches, match_songs)
├── state.json             # Mirrored state JSON (fallback if data.db is uninitialized)
├── names.txt              # Player names, one per line (UTF-8)
├── songs/                 # Linked D:\songs; round/pack songs_*.txt and local jackets/1.png–8.png
├── songs.txt              # Legacy flat catalog fallback (Song - Artist - DX/STD - Level - ID)
├── jackets/<ID>.png       # Legacy flat jacket fallback
├── lib/
│   └── engine.py          # Unified tournament engine (bracket logic, song parsing, state)
├── public/
│   ├── organizer.html     # Organizer console (tabs: Bracket, Song Controls, Settings)
│   ├── obs.html           # OBS bracket display
│   ├── match.html         # Live TOTAL SCORE match panel
│   ├── song.html          # Song card overlay (served by /song route)
│   ├── jack.html          # Song jacket overlay (served by /jack route)
│   ├── player.html        # Player name overlay (served by /player route)
│   ├── score.html         # Score overlay (served by /score route)
│   ├── tournament.html    # Tournament name overlay (served by /tournament route)
│   ├── js/
│   │   ├── common.js      # Shared helpers (escapeHtml, formatScore, SSE, etc.)
│   │   ├── organizer.js   # Organizer console logic
│   │   ├── obs.js         # OBS bracket rendering
│   │   └── match.js       # Match panel rendering
│   └── styles/
│       ├── organizer.css  # Organizer console styles
│       ├── obs.css        # OBS bracket styles (maimai theme)
│       └── match.css      # Match panel styles (maimai theme)
```

## Routes

| Route | Purpose |
|---|---|
| `/` | Admin panel (control scores, players, song, tournament) |
| `/edit` | Spreadsheet editor for the tournament name, seeded roster, match songs and results. Save via `/api/tournament/update`. |
| `/organizer` | Organizer console (tournament bracket + song overlay controls + settings) |
| `/api/set` | POST JSON: update live overlay fields or `selected_match_id`, `song1`–`song3`, `p1_score1`–`p1_score3`, `p2_score1`–`p2_score3`. Bumps `version` and broadcasts SSE. Examples in `HANDOFF.md`. |
| `/api/state` | GET current state including selected match song fields and read-only `p1_score` / `p2_score` totals (two-decimal strings, null when incomplete). Live `score_a` / `score_b` are independent. |
| `/api/events` | GET SSE stream of state snapshots, including selected match results |
| `/api/songs` | GET catalog with `stage`, `pack`, `pack_label` and pack-specific `sid`; use `raw` for song selection |
| `/api/reload` | POST refresh song packs and bump `version` without importing player names |
| `/api/tournament/update` | POST bracket changes. Optional `expected_version` guards against stale writes; `songsUpdate` accepts a single match breakdown or a list. |
| `/api/tournament/reset` | POST to reset tournament bracket |
| `/api/import` | POST reimport names from names.txt and linked song packs into data.db/state, bumps `version` |
| `/api/reset-scores` | POST clear all match scores, songs and jackets, clear the live song and zero live scores. Keeps players and song catalog, bumps `version` |
| `/player?a\|b` | Player name overlay |
| `/score?a\|b` | Score overlay |
| `/song` | Song card overlay (name, artist, level, DX/STD logo) |
| `/jack` | Song jacket overlay (`jackets/<ID>.png`) |
| `/tournament` | Tournament name overlay |
| `/obs` | OBS bracket display (4 QF, 2 SF, Final, Champion + SVG connectors) |
| `/match` | Live TOTAL SCORE match panel (3-song breakdown, jackets, totals) |
| `/jacket/<file>` | Static jacket file serving |
| `/styles/<file>` | Static CSS serving |
| `/js/<file>` | Static JS serving |

## Conventions

- Keep everything in `combined/app.py` and `combined/lib/engine.py`. The inline HTML/CSS templates are the pattern; do not introduce a separate frontend build or move templates out without being asked.
- State mutation must happen under `threading.Lock` and must bump `version`, otherwise overlays never update.
- All responses are sent with no-cache headers (`add_headers`) — overlays must never cache.
- Scores are stored as strings quantized to 2 decimals via `Decimal`. Keep that behavior (invalid input falls back to `0.00`).
- Text files are read with `utf-8-sig` encoding (BOM-tolerant). Keep it — song titles contain Vietnamese and Japanese characters.
- No test framework is configured. Verification is manual: run the app and hit the routes.
- The `leaderboard/` and `song-choices/` directories are **separate, self-contained projects**. Do not touch them unless explicitly asked.

## MANDATORY DEVELOPMENT PROTOCOL

You MUST follow this development workflow for every task.

The workflow is:

INSPECT -> PLAN -> MAKE -> TEST -> REPORT -> ASK -> REPEAT

### 1. INSPECT
- Inspect the existing project before changing anything.
- Read relevant source files and configuration.
- Understand existing architecture and dependencies.
- Never assume existing functionality without checking it.
- Do not rewrite working components unnecessarily.

### 2. PLAN
- Break the requested work into small milestones.
- Each milestone must have clear acceptance criteria.
- Prioritize the smallest useful implementation.
- Identify technical risks and dependencies.
- Ask the user only when a decision genuinely blocks progress.

### 3. MAKE
- Implement ONE milestone at a time.
- Write actual working code, not placeholders or pseudocode.
- Preserve existing functionality.
- Do not silently remove existing features.
- Do not mark incomplete functionality as implemented.

### 4. TEST (MANDATORY)
After every implementation milestone:
- Run relevant automated tests.
- Run linting and type checking when available.
- Run the application and verify the affected functionality.
- Check application logs for errors.
- For UI changes, inspect the actual rendered interface.
- For API changes, test actual requests and responses.

If any test fails:
1. Investigate the failure.
2. Fix the underlying problem.
3. Run the failed test again.
4. Repeat until it passes.

NEVER claim a test passed without actually running it.
NEVER skip testing because the change appears simple.

If testing is blocked, explain why and report what remains unverified.

In this project, testing means:
- `python combined/app.py` starts without errors.
- `GET /api/state` returns the expected JSON with unified state.
- `POST /api/set` updates `state.json` and bumps `version`.
- `POST /api/tournament/update` updates bracket state.
- The affected overlay route (`/player`, `/score`, `/song`, `/jack`, `/tournament`, `/obs`, `/match`) renders correctly in a browser.
- Organizer console loads and shows all three tabs with correct data.

### 5. REPORT
After each milestone, provide:
- What was implemented.
- Files created or modified.
- Tests executed.
- Actual test results.
- Known issues or limitations.
- Whether acceptance criteria were met.

Distinguish between:
- PASSED: Actually tested successfully.
- FAILED: Tested but unsuccessful.
- NOT TESTED: Not executed.
- BLOCKED: Could not execute due to a specific blocker.

### 6. ASK (MANDATORY USER CHECKPOINT)
After each completed milestone:
- Present the implementation and test results.
- Show screenshots or relevant output when appropriate.
- Ask the user to review the result.
- Ask whether to proceed, modify, or fix something.

STOP and WAIT for the user's response.

Do not automatically proceed to the next milestone until the user has responded.

Do not ask vague questions such as "What next?" Ask specific questions related to the implementation.

### 7. REPEAT
Based on user feedback:
- Modify the current implementation if requested.
- Re-test all affected functionality.
- Report the changes.
- Ask for approval again.

Continue until all milestones are completed.

### 8. COMPLETION REQUIREMENTS
A task is NOT complete merely because code has been written.

Only declare completion when:
- All planned milestones are implemented.
- All acceptance criteria are satisfied.
- Relevant tests have been executed.
- The application builds and runs successfully.
- Known limitations are documented.
- The user has reviewed and accepted the result.

## STRICT RULES
- Never skip MAKE -> TEST -> REPORT -> ASK.
- Never fake test results.
- Never claim unfinished work is complete.
- Never silently ignore errors.
- Never move to another milestone without user approval.
- Never replace actual implementation with documentation alone.
- Prefer small, verified changes over large, untested changes.

The user is the final decision-maker.
You are responsible for implementation and verification.

## Progress Notes

- 2026-12-08: `/tournament` displays the admin-selected tournament type. Store it separately as `tournament_type`; `tournament` remains the bracket object. `/tourament` permanently redirects to `/tournament` for typo compatibility.
- 2026-12-09: Moved primary persistence to SQLite (`data.db`, WAL mode) with `PRAGMA data_version` polling for external SQLite/MCP edits; `state.json` is kept as a mirror/fallback and `names.txt`/`songs.txt` remain for imports.
- 2026-12-09: Redesigned `/obs` (`obs.html`, `obs.css`, `obs.js`) as a transparent, compact 1v1/2v2 bracket overlay, removed the 1s `location.reload()` loop in `obs.js`, fixed 1v1 `state.teams` name lookup, and updated `/` (`pickMatchup` resets scores to `0.00` + `api_set` recalculates bracket advancement & broadcasts SSE).
- 2026-12-09: Cleaned up leftover `old_*.txt`, `server*.log`, `test_*.py`, and one-off helper scripts from `combined/`.
- 2026-12-15: Revised 1v1 `names.txt` to group strong vs strong and weak vs weak in Round of 16: #1–#8, #9–#16, #4–#5, #12–#13, #3–#6, #11–#14, #2–#7, #10–#15. Golden (#1) now faces Docfan (#8), not the lowest seed. `names.txt` is bracket order; `/api/import` applies it to the database.
- 2026-12-15: `/obs` places round headings nearer the top edge and renders an inline SVG trophy above the Champion card's name. The `.champion-emblem` SVG can be replaced with an `<img>` for a client logo.
- 2026-12-15: `/obs` positions each round heading 8px above its column's first match/champion card during connector layout, so later-round labels stay close to their boards without moving the bracket.
- 2026-12-15: `/obs` score badges are more translucent and at least 8 characters wide, with a smaller responsive score font to fit values such as `101.00`; team names yield space to scores rather than overflowing.
- 2026-12-15: Admin `/` panel is laid out as three responsive columns: Players and matchups | Score | Song and Tournament. Existing controls retained; three-song score entry is a separate pending milestone.
