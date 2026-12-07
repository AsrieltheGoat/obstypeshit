# maimai Tournament OBS — Development Handoff

## Project
Existing Flask-based OBS tournament administration system, uploaded as `combined.7z`.

## Objective
Extend the existing 2v2 tournament system to support 16-player 1v1 single elimination while maintaining backward compatibility.

## Existing functionality
- Admin panel: `/`
- Tournament organizer: `/organizer`
- OBS bracket: `/obs`
- Match breakdown: `/match`
- Player overlay: `/player`
- Score overlay: `/score`
- Song information: `/song`
- Song jacket: `/jack`
- Tournament stage: `/tournament`
- SSE updates: `/api/events`
- Google Sheets synchronization

## Tournament requirements
- Support both 1v1 and 2v2.
- 1v1: 16 → 8 → 4 → 2 → 1 champion.
- 15 matches across four rounds.
- Horizontal left-to-right elimination bracket.
- Highlight winners and dim eliminated players.
- Support ties and incomplete matches.
- Target 1920×1080 OBS browser source.
- Preserve existing routes and reusable overlays.

## Google Sheets
Spreadsheet ID: `17t7g0L_Vx0Z8eIaB1go_jHF89qp7bvTRCj3-qsOrmF8`

Existing 2v2 tab:
- Name: `Trang tính1`
- GID: 0
- Preserve all existing data.

New 1v1 tab:
- Name: `1v1`
- GID: 16001
- Created successfully through Google Sheets API.
- Headers in row 3; data in rows 4–19.
- A: Players
- B: R16 scores
- C: Quarterfinalists
- D: Quarterfinal scores
- E: Semifinalists
- F: Semifinal scores
- G: Finalists
- H: Final scores
- I: Champion
- Round entries begin at row 4, with strides of 1, 2, 4 and 8 respectively.
- Automatic winner formulas, tie detection and score validation already added.
- Formula runtime and visual verification remain pending.

## Outstanding development
1. Inspect actual repository structure and AGENTS.md.
2. Implement configurable 1v1/2v2 tournament engine.
3. Update Google Sheets synchronization.
4. Implement organizer format selection.
5. Implement responsive horizontal OBS bracket.
6. Handle stale downstream scores when earlier winners change.
7. Preserve existing SSE and overlay behavior.
8. Add automated tests for both tournament modes.
9. Run regression tests and package the updated project.

## Constraints
- Do not overwrite existing 2v2 data.
- Do not assume previously proposed filenames are accurate without inspecting the repository.
- No application source modifications have been confirmed yet.
- Do not expose credentials or private configuration.
- Test before deploying to production OBS.