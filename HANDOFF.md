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
- **Fallback & Imports:** `state.json` is kept in sync as a mirror/fallback; `names.txt` and `songs.txt` remain the import files for player names and songs; `jackets/<ID>.png` provides song jackets.
- **Google Sheets Sync:** Disabled (`sync.mode` is locked to `"manual"`; `/api/sync/config` rejects `mode: "sheet"` / `syncNow`; sheet controls are hidden in `public/organizer.html`).

## Active Routes
- `/` — Admin panel (Player A/B, round-filtered 1v1 matchup buttons that reset scores to `0.00` on click, live score controls, song picker, tournament stage selector)
- `/organizer` — Organizer console (Bracket, Song Controls, Settings)
- `/obs` — Transparent OBS bracket overlay (`public/obs.html`, `public/styles/obs.css`, `public/js/obs.js`) using SSE (`/api/events`)
- `/match` — Live TOTAL SCORE match breakdown panel
- `/player?a|b`, `/score?a|b`, `/song`, `/jack`, `/tournament` (`/tourament` redirects to `/tournament`)
- `/api/state`, `/api/set` (recalculates bracket on match score updates & broadcasts SSE), `/api/reload`, `/api/events`, `/api/tournament/update`, `/api/tournament/reset`, `/api/names`, `/api/songs`

## OBS Layout Notes
- Canvas: `1920x1080`
- `leaderboard` scene: `Browser` (`http://127.0.0.1:5000/obs`, `1920x1080`), logo group `__unnamed0000` positioned at `(1258, 75)` above `Browser` (below `FINAL` / `CHAMPION` headings).
- Keep `leaderboard.svg` and `list-of-shows.svg` as visual references.
- The leaderboard Browser Source is `leaderboard-browser`. Its `/obs` stylesheet (`public/styles/obs.css`) uses violet match frames and unboxed white round titles, with rose-pink scores and connectors for advancement and gold for the champion.
- The admin stage selector and `/tournament` use the bracket’s English round names: Round of 16 (1v1 only), Quarterfinal, Semifinal, Final. Champion is a result, not a selectable round. Old third-place selections clear on load.
