# maimai Tournament OBS — Project Handoff

## Project
Single-file Flask server ([app.py](file:///D:/obs/web/combined/app.py)) for maimai DX 1v1 (16-player) and 2v2 (8-team) tournament overlays and bracket management.

**Run:** `python app.py` (or `start.bat`) → `http://127.0.0.1:5000`
Flask restarts automatically when Python source changes, with the debugger disabled. Refresh open pages to pick up HTML, CSS, or JavaScript edits.

## Current Architecture (Local SQLite Mode)
- **Primary Database:** `data.db` (SQLite, WAL mode) with tables:
  - `tournament_meta` (overlay fields `a`, `b`, `song`, `score_a`, `score_b`, `tournament_type`, `version`, and tournament metadata)
  - `teams` (16 slots for 1v1 / 8 teams for 2v2)
  - `matches` (15 matches across `round_of_16`, `quarterfinal`, `semifinal`, `final`)
  - `match_songs` (3 songs per match)
- **External DB Edits:** `_poller_loop()` checks `PRAGMA data_version` every 1s and reloads/broadcasts state automatically if `data.db` is edited externally (e.g. via the `sqlite` MCP server).
- **Fallback & Imports:** `state.json` is the mirror/fallback. `names.txt` imports players; `songs/` links to `D:\songs` for round packs and local jackets. Flat `songs.txt` and `jackets/` are the legacy fallback.

## Active Routes
- `/edit` — Edit the tournament name, seeded players, match titles and per-song scores. Filter by round. **Save changes** commits edits across all rounds, including hidden rows.
- `/` — Admin panel. Choose a matchup to restore three song selectors and six editable scores. Changes save on field change. Totals are read-only. Selecting a match resets only the separate live scores to `0.00`.
- `/organizer` — Organizer console (Bracket, Song Controls, Settings)
- `/obs` — Transparent OBS bracket overlay (`public/obs.html`, `public/styles/obs.css`, `public/js/obs.js`) using SSE (`/api/events`)
- `/match` — Live TOTAL SCORE match breakdown panel
- `/player?a|b`, `/score?a|b`, `/song`, `/jack`, `/tournament` (`/tourament` redirects to `/tournament`)
- `/api/state`, `/api/set`, `/api/reload`, `/api/events`, `/api/tournament/update`, `/api/tournament/reset`, `/api/names`, `/api/songs`, `/api/import`, `/api/reset-scores`

### Selected match API — `http://127.0.0.1:5000`

`POST /api/set` with `Content-Type: application/json` accepts partial edits. Example:

```json
{
  "selected_match_id": "r16_1",
  "song1": "SILENT BLUE", "song2": "Re:Unknown X", "song3": "Regulus",
  "p1_score1": "99.99", "p1_score2": "100.01", "p1_score3": "100.85",
  "p2_score1": "98.72", "p2_score2": "99.54", "p2_score3": "100.00"
}
```

`GET /api/state` returns these fields plus `"p1_score": "300.85"` and `"p2_score": "298.26"` alongside existing state. `GET /api/events` sends the same results in `state` events. P1 = A, P2 = B. Each total appears only after all three scores for that side are present; no winner until both totals are complete and unequal.

- Use `matches[].id` from `/api/state`. Send only `{"selected_match_id":"r16_2"}` to switch results, or `{"selected_match_id":""}` to deselect. Standalone API selection does not set Main player names. The panel sends `a` and `b` too.
- `GET /api/songs` lists the catalog. Send a song's `raw` value or title; the response uses the title. `song`, `score_a`, `score_b` at the top level are Main gameplay fields, independent of match rows.
- Reset the selected match after confirmation: POST `selected_match_id`, all six numbered score keys and `song1`–`song3` set to `null`, plus `song: ""` to `/api/set`. This clears the current song but keeps separate live scores. `POST /api/reset-scores` clears **all** match scores and song selections, clears the live song and zeroes live scores.
- HTTP 400: invalid match, missing selection for results, invalid score or writing a total. HTTP 409: competitors unresolved. `null` or `""` clears a score; `"0.00"` counts.

## OBS Layout Notes
- Canvas: `1920x1080`
- `leaderboard` scene: `Browser` (`http://127.0.0.1:5000/obs`, `1920x1080`), logo group `__unnamed0000` positioned at `(1258, 75)` above `Browser` (below `FINAL` / `CHAMPION` headings).
- Keep `leaderboard.svg` and `list-of-shows.svg` as visual references.
- The leaderboard Browser Source is `leaderboard-browser`. Its `/obs` stylesheet (`public/styles/obs.css`) uses violet match frames and unboxed white round titles, with rose-pink scores and connectors for advancement and gold for the champion.
- The admin stage selector and `/tournament` use the bracket’s English round names: Round of 16 (1v1 only), Quarterfinal, Semifinal, Final. Champion is a result, not a selectable round. Old third-place selections clear on load.

## 2026-12-17 — Three-song results, milestone 1 (backend)
- Changed `app.py` (the running Flask app contains its own tournament engine) and `HANDOFF.md`. No schema migration. `match_songs` remains the source for titles, jackets and scores at indices 1–3. `matches.score_a/b` reflect derived bracket totals. `tournament_meta` now persists `selected_match_id` and stale score owners when competitors change. The JSON mirror keeps the nested rows, not duplicate flat scores. SQLite checkpoint activity changed tracked DB/WAL files; all five live tables matched the initial rows after testing.
- `POST /api/set` accepts `selected_match_id` (e.g. `r16_1`, `""` deselects), `song1`–`song3` (catalog raw string or title), `p1_score1`–`p1_score3` (A), `p2_score1`–`p2_score3` (B). Omitted fields are preserved. Blank/null clears a score; zero is valid. Invalid scores and direct total writes return 400. Select a resolved matchup before entering scores.
- `GET /api/state`, `/api/set` responses and SSE expose those fields and read-only `p1_score`/`p2_score`. Song values are titles or null; scores are two-decimal strings or null. Decimal totals require all three rows per side. Ties and partial results do not advance. Main `song`, `score_a`, `score_b` remain separate. `songsUpdate` uses the same totals. Historical aggregate-only results survive; new legacy direct bracket entries cannot advance and cannot override a breakdown.
- Passed isolated Flask HTTP and restart tests: 300.85 vs 298.26, all six fields, null/zero, ties, switching, invalid input, legacy history, downstream invalidation/recovery, both formats, SQLite, JSON, versioning and SSE. Python compilation passed. Firefox verified `/obs`, `/player?a|b`, `/score?a|b` (99.99/98.72), `/song`, `/jack` and the existing admin page. Screenshots and test scripts: `%LOCALAPPDATA%\Temp\opencode\tmpio1z1o2a\` (`admin.png`, `routes.png`, `check.py`, `browser.py`).
- Existing issues: `/organizer` renders three tabs but cannot initialize (`node --check` fails on the original `public/js/organizer.js:848`). `/match` renders totals but looks for 1v1 names in `state.players` instead of `state.teams`, showing TBD.

## 2026-12-17 — Milestone 2: admin score grid and endpoint reference
- Changed `app.py`, `AGENTS.md` and `HANDOFF.md`. No database changes. The middle column shows three song rows, P1/P2 totals, a confirmed match-only reset and separate live controls. The Score API endpoints disclosure below the panel links to state and catalog data.
- Passed isolated Firefox checks for all six fields, all three selectors, read-only totals 300.85/298.26, blank match, switching, reload, cancel/confirm reset, retaining names, songs and another match's zero. Screenshot: `%LOCALAPPDATA%\Temp\opencode\tmpio1z1o2a\grid.png`. Re-ran milestone 1 HTTP/restart checks successfully. Verified the live `/` markup and all 11 result fields on `/api/state`; admin JavaScript passed `node --check`. The separate organizer and `/match` issues above remain.
- OBS integration pending: `round_results` still uses manual input. Connect `D:\obs\Assets\Overlays\round-results.html` to the selected-match API in a later authorized task. No OBS workspace or scene changes.

## 2026-12-17 — Admin layout revision
- `app.py`, `HANDOFF.md`: one workspace with round and match selection on the left, auto-saving results in the middle, and Main overlay controls on the right. Song 1/2/3 arrows copy a row into the live controls; **Update live overlay** publishes it. Blank match scores remain null; the legacy live fields display blanks as `0.00`. Global tools and expandable endpoint references are below the workspace.
- No API or database changes. The `round_results` OBS connection is still pending.
- Passed isolated HTTP/restart checks and Firefox tests of all six inputs, totals, switching, confirmed reset, row copy and explicit publish. Song 2 published `100.01` / `99.54` while totals stayed `300.85` / `298.26`. Checked widths of 1050 and 480 px for horizontal overflow and inspected `%LOCALAPPDATA%\Temp\opencode\tmpio1z1o2a\workspace.png`. Live admin JavaScript passed `node --check`.

## 2026-12-17 — Tournament data editor
- `app.py`, `AGENTS.md`, `HANDOFF.md`: linked `/edit` from `/`. No schema changes. The editor updates `tournament_meta`, `teams`, `match_songs` and derived `matches` through the existing SQLite transaction, then mirrors JSON and broadcasts SSE. Main overlay controls and the song catalog are separate. Importing the text files again replaces edited roster names.
- `POST /api/tournament/update` accepts optional `expected_version` (409 if outdated), `tournament_name`, `teams` (id and player names), and `songsUpdate` as one object or a list of `{matchId, songs}` objects. Each `songs` array replaces all three rows (`title`, `jacket_url`, `score_a`, `score_b`). Invalid batches are rejected before saving.
- Passed isolated Firefox and HTTP checks: roster, round filter, editing two matches together, SQLite/JSON persistence, restart, totals/advancement, stale-version conflict, invalid batch rollback, 2v2 roster and existing score regression checks. Inspected `%LOCALAPPDATA%\Temp\opencode\tmpio1z1o2a\edit.png`. Live `/edit` and `/` served successfully and their scripts passed `node --check`. OBS `round_results` connection remains pending.

## 2026-12-17 — Current song import
- `app.py`, `HANDOFF.md`: the admin grid checks the matching Current song row or suggests an empty row. Choose another radio button to override. **Song only** keeps existing scores; **Song + scores** imports the two displayed live controls with the song. Zero scores and overwrites prompt for confirmation. Imports save through `/api/set` without publishing the live preview. No database or API changes.
- Passed isolated Firefox checks for manual targeting, automatic matching after reload, both imports, cancelled overwrite, live independence, totals, switching and reset. Inspected `%LOCALAPPDATA%\Temp\opencode\tmpio1z1o2a\live-import.png` and `selection.png`. The selector follows the panel's song picker; OBS `round_results` is still manual.

## 2026-12-17 — Blank song assignment
- `app.py`, `HANDOFF.md`: clicking a radio (even if already checked) or entering a score in the checked row assigns the current song when the title is blank. Existing titles require explicit replacement. No schema/API changes. Corrected `r16_1` via `/api/set` with only `song1` and the match ID; verified SILENT BLUE, 100.25 and 99.50 on the live API.
- Isolated Firefox tests passed for score entry, radio selection, reload, imports, switching, totals and reset. Verified `silent-blue.png` in the same scratch folder. Main scores stay independent; OBS `round_results` remains manual.

## 2026-12-17 — Keep the selected row when changing songs
- `app.py`, `HANDOFF.md`: changing Current song or a match dropdown keeps the checked import row, even when the new song matches another row. Loading a matchup still suggests a row. No API, database or OBS changes.
- Passed isolated Firefox checks for both pickers, duplicate matches, import and scoring. Live admin script passed `node --check`. OBS `round_results` remains manual.

## 2026-12-17 — Linked song packs
- Changed `app.py`, `HANDOFF.md`, `AGENTS.md`. **Song pack** above Current song filters both the live picker and match dropdowns. Auto follows the stage, then matchup order (1 → A, 2 → B). Overrides include all songs and individual packs. Changing the filter alone does not publish a song.
- `songs/1.16/Pack A–H` → Round of 16, `1.8/Pack A–D` → Quarterfinal, `1.4/A–B` → Semifinal, `final` → Final; `tranh-3.4` is manual only. Each `songs_*.txt` row contains title, artist, chart type, difficulty, local number and artwork URL. The app serves local `jackets/<number>.png`. The source provides difficulty, not numeric level.
- `GET /api/songs` includes `pack`, `pack_label`, `stage`, unique `sid` (e.g. `r16B1`) and normalized `raw`. `POST /api/reload` refreshes the catalog without importing players. No schema changes. Live refresh updated `data.db` and `state.json` to 128 songs; verified roster, match titles and scores preserved. Legacy numeric jackets are remapped by title where possible. `Re:Unknown X` is absent from the new catalog.
- Passed 128 byte-for-byte jacket checks, Firefox auto/manual filtering, checked song selection, `/song`, `/jack`, `/edit`, SQLite restart and legacy regression checks. Screenshot: `%LOCALAPPDATA%\Temp\opencode\tmpio1z1o2a\packs\pack.png`. OBS `round_results` remains manual.

## 2026-12-17 — Running totals on `/`
- `app.py`, `HANDOFF.md`: each admin total sums valid entered scores immediately and on match load. An empty side shows a dash. No API or database changes: official totals require three songs per side and incomplete matches cannot advance.
- Passed isolated Firefox checks for one score, reload, gaps, zero, all three scores, clearing the last score and pending bracket status. Inspected `packs/running-total.png`. Admin script passed `node --check`. OBS `round_results` remains manual.

## 2026-12-17 — Scoreboard drives Current song
- `app.py`, `HANDOFF.md`: clicking a song radio or changing the checked dropdown updates the Current song card and publishes `song` through `/api/set` for `/song` and `/jack`. Clearing that dropdown clears the live song. Unchecked edits only update the match. Clicking an empty slot still assigns the current song. Live scores stay independent. No schema or API changes.
- Passed isolated Firefox checks for radio and dropdown changes, clearing, inactive edits, live song/jacket routes, scores, import, switching and reset. Inspected `playing-song.png` in the scratch folder. Live admin script passed `node --check`. OBS `round_results` remains manual.

## 2026-12-17 — Scoreboard resets include songs
- `app.py`, `HANDOFF.md`, `AGENTS.md`: both confirmed scoreboard resets clear song selections and jackets as documented above. No schema change. The separate live score reset remains scores-only.
- Passed isolated Firefox and SQLite checks for cancel, selected-match reset, preservation of another match, global reset and catalog/roster preservation. Inspected `reset.png` after refresh. Live admin script passed `node --check`. No live reset performed. OBS `round_results` remains manual.
