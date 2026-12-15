from __future__ import annotations

import copy
import json
import math
import os
import re
import threading
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

# ============================================================
# CONFIGURATION (from main app)
# ============================================================

BASE = Path(__file__).resolve().parent.parent
NAMES_FILE = BASE / "names.txt"
SONGS_FILE = BASE / "songs.txt"
STATE_FILE = BASE / "state.json"
JACKETS_DIR = BASE / "jackets"

DX_LOGO = "https://maimaidx-eng.com/maimai-mobile/img/music_dx.png"
STD_LOGO = "https://maimaidx-eng.com/maimai-mobile/img/music_standard.png"

TOURNAMENTS = [
    "Vòng bảng",
    "Vòng tứ kết",
    "Vòng bán kết",
    "Trận tranh hạng ba",
    "Trận chung kết",
]

lock = threading.Lock()

# ============================================================
# FILE FUNCTIONS (from main app)
# ============================================================

def read_lines(path: Path | str) -> list[str]:
    path = Path(path)
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig") as f:
        return [ln.strip() for ln in f if ln.strip()]


def load_state() -> dict[str, Any]:
    default = {
        "a": "",
        "b": "",
        "song": "",
        "tournament": "",  # overlay tournament name (string)
        "score_a": "0.00",
        "score_b": "0.00",
        "version": 0,
        "players": [],
        "matches": [],
        "tourney_name": "SCORE BOARD",  # bracket tournament name
        "tourney_status": "pending",
        "champion_player_id": None,
        "bracket": None,  # bracket tournament dict (new key)
    }

    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            loaded = json.load(f)
            # Handle legacy state where "tournament" is a string (overlay tournament name)
            if "tournament" in loaded and isinstance(loaded["tournament"], str):
                loaded["tourney_name"] = loaded["tournament"]
            # Handle state where "tournament" is a dict (bracket) - move to "bracket" key
            if "tournament" in loaded and isinstance(loaded["tournament"], dict):
                loaded["bracket"] = loaded["tournament"]
                loaded["tournament"] = loaded.get("tourney_name", "")
            for k, v in default.items():
                if k not in loaded:
                    loaded[k] = v
            default = loaded
    except Exception:
        pass

    return default


state = load_state()


def save_state() -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


# ============================================================
# TOURNAMENT BRACKET LOGIC (from leaderboard engine.py)
# ============================================================

DEFAULT_SHEET_URL = (
    'https://docs.google.com/spreadsheets/d/'
    '17t7g0L_Vx0Z8eIaB1go_jHF89qp7bvTRCj3-qsOrmF8/edit?gid=0#gid=0'
)

PLAYER_COUNT = 16

MATCH_DEFINITIONS = [
    # Round of 16 — 8 matches over 16 individual player slots
    {'id': 'r16_1', 'round': 'round_of_16', 'order': 1, 'label': 'R16 1', 'sourceA': ('player', 'player_1'), 'sourceB': ('player', 'player_2')},
    {'id': 'r16_2', 'round': 'round_of_16', 'order': 2, 'label': 'R16 2', 'sourceA': ('player', 'player_3'), 'sourceB': ('player', 'player_4')},
    {'id': 'r16_3', 'round': 'round_of_16', 'order': 3, 'label': 'R16 3', 'sourceA': ('player', 'player_5'), 'sourceB': ('player', 'player_6')},
    {'id': 'r16_4', 'round': 'round_of_16', 'order': 4, 'label': 'R16 4', 'sourceA': ('player', 'player_7'), 'sourceB': ('player', 'player_8')},
    {'id': 'r16_5', 'round': 'round_of_16', 'order': 5, 'label': 'R16 5', 'sourceA': ('player', 'player_9'), 'sourceB': ('player', 'player_10')},
    {'id': 'r16_6', 'round': 'round_of_16', 'order': 6, 'label': 'R16 6', 'sourceA': ('player', 'player_11'), 'sourceB': ('player', 'player_12')},
    {'id': 'r16_7', 'round': 'round_of_16', 'order': 7, 'label': 'R16 7', 'sourceA': ('player', 'player_13'), 'sourceB': ('player', 'player_14')},
    {'id': 'r16_8', 'round': 'round_of_16', 'order': 8, 'label': 'R16 8', 'sourceA': ('player', 'player_15'), 'sourceB': ('player', 'player_16')},
    # Quarterfinals
    {'id': 'qf_1', 'round': 'quarterfinal', 'order': 1, 'label': 'QF 1', 'sourceA': ('winner', 'r16_1'), 'sourceB': ('winner', 'r16_2')},
    {'id': 'qf_2', 'round': 'quarterfinal', 'order': 2, 'label': 'QF 2', 'sourceA': ('winner', 'r16_3'), 'sourceB': ('winner', 'r16_4')},
    {'id': 'qf_3', 'round': 'quarterfinal', 'order': 3, 'label': 'QF 3', 'sourceA': ('winner', 'r16_5'), 'sourceB': ('winner', 'r16_6')},
    {'id': 'qf_4', 'round': 'quarterfinal', 'order': 4, 'label': 'QF 4', 'sourceA': ('winner', 'r16_7'), 'sourceB': ('winner', 'r16_8')},
    # Semifinals
    {'id': 'sf_1', 'round': 'semifinal', 'order': 1, 'label': 'SF 1', 'sourceA': ('winner', 'qf_1'), 'sourceB': ('winner', 'qf_2')},
    {'id': 'sf_2', 'round': 'semifinal', 'order': 2, 'label': 'SF 2', 'sourceA': ('winner', 'qf_3'), 'sourceB': ('winner', 'qf_4')},
    # Final
    {'id': 'final', 'round': 'final', 'order': 1, 'label': 'FINAL', 'sourceA': ('winner', 'sf_1'), 'sourceB': ('winner', 'sf_2')},
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def sanitize_player_name(val: Any) -> str:
    if val is None:
        return ''
    return re.sub(r'\s+', ' ', str(val)).strip()


def format_player_display(player: dict[str, Any]) -> str:
    name = sanitize_player_name(player.get('name'))
    if name:
        return name
    return f"Player {player['seed']}"


def create_initial_players() -> list[dict[str, Any]]:
    return [
        {
            'id': f'player_{i}',
            'seed': i,
            'name': '',
            'display_name': f'Player {i}',
            'short_name': f'P{i}',
        }
        for i in range(1, PLAYER_COUNT + 1)
    ]


def create_initial_matches() -> list[dict[str, Any]]:
    now = _now_iso()
    matches = []
    for d in MATCH_DEFINITIONS:
        sa_type, sa_val = d['sourceA']
        sb_type, sb_val = d['sourceB']
        matches.append({
            'id': d['id'],
            'round': d['round'],
            'order': d['order'],
            'label': d['label'],
            'participant_a_id': sa_val if sa_type == 'player' else None,
            'participant_b_id': sb_val if sa_type == 'player' else None,
            'score_a': None,
            'score_b': None,
            'owner_a_player_id': sa_val if sa_type == 'player' else None,
            'owner_b_player_id': sb_val if sa_type == 'player' else None,
            'stale_a': False,
            'stale_b': False,
            'stale_notice_a': None,
            'stale_notice_b': None,
            'status': 'pending',
            'winner_player_id': None,
            'songs': [
                {'title': 'Song #1', 'jacket_url': '', 'score_a': None, 'score_b': None},
                {'title': 'Song #2', 'jacket_url': '', 'score_a': None, 'score_b': None},
                {'title': 'Song #3', 'jacket_url': '', 'score_a': None, 'score_b': None},
                {'title': 'Song #4', 'jacket_url': '', 'score_a': None, 'score_b': None},
            ],
            'updated_at': now,
        })
    return matches


def create_default_tournament_state() -> dict[str, Any]:
    now = _now_iso()
    state = {
        'bracket': {
            'id': 'tourney_1',
            'name': 'SCORE BOARD',
            'subtitle': '16-Player 1v1 Single-Elimination Tournament',
            'format': '1v1',
            'status': 'pending',
            'champion_player_id': None,
            'spotlight_match_id': 'r16_1',
            'created_at': now,
            'updated_at': now,
        },
        'sync': {
            'mode': 'sheet',
            'sheet_url': DEFAULT_SHEET_URL,
            'spreadsheet_id': '17t7g0L_Vx0Z8eIaB1go_jHF89qp7bvTRCj3-qsOrmF8',
            'gid': '0',
            'poll_interval_ms': 1500,
        },
        'players': create_initial_players(),
        'matches': create_initial_matches(),
    }
    return recalculate_tournament(state)


def parse_score_input(raw: Any, *, from_sheet: bool = False) -> dict[str, Any]:
    if raw is None:
        return {'valid': True, 'value': None}
    if isinstance(raw, bool):
        return {'valid': False, 'error': 'Score must be numeric.'}
    if isinstance(raw, (int, float)):
        if not math.isfinite(raw):
            return {'valid': False, 'error': 'Score must be a finite number.'}
        if raw < 0:
            return {'valid': False, 'error': 'Score cannot be negative.'}
        return {'valid': True, 'value': int(raw) if isinstance(raw, float) and raw.is_integer() else raw}

    s = str(raw).strip()
    if s == '':
        return {'valid': True, 'value': None}
    if s.startswith('-'):
        return {'valid': False, 'error': 'Score cannot be negative.'}

    norm = re.sub(r'\s+', '', s)
    if re.fullmatch(r'\d{1,3}(,\d{3})+(\.\d+)?', norm):
        norm = norm.replace(',', '')
    elif from_sheet and re.fullmatch(r'\d{1,3}(\.\d{3})+(,\d+)?', norm):
        norm = norm.replace('.', '').replace(',', '.')
    elif from_sheet and re.fullmatch(r'\d+,\d+', norm):
        norm = norm.replace(',', '.')

    if not re.fullmatch(r'\d+(\.\d+)?', norm):
        return {'valid': False, 'error': f'Invalid score "{s}". Enter a non-negative number.'}

    num = float(norm)
    if not math.isfinite(num) or num < 0:
        return {'valid': False, 'error': f'Invalid score "{s}".'}
    val: int | float = int(norm) if '.' not in norm else (int(num) if num.is_integer() else num)
    return {'valid': True, 'value': val}


def compare_scores(a: int | float, b: int | float) -> int:
    if abs(float(a) - float(b)) < 1e-12:
        return 0
    da, db = Decimal(str(a)), Decimal(str(b))
    return 1 if da > db else -1


def format_score(num: int | float | None) -> str:
    if num is None:
        return ''
    if isinstance(num, int) or (isinstance(num, float) and num.is_integer()):
        return f'{int(num):,}'
    return f'{num:,.6f}'.rstrip('0').rstrip('.')


def recalculate_tournament(input_state: dict[str, Any], *, clear_stale_scores: bool = False) -> dict[str, Any]:
    state = copy.deepcopy(input_state)
    now = _now_iso()

    player_map: dict[str, dict[str, Any]] = {}
    for i in range(PLAYER_COUNT):
        pl = state['players'][i] if i < len(state.get('players', [])) else {'id': f'player_{i + 1}', 'seed': i + 1}
        pl['id'] = f'player_{i + 1}'
        pl['seed'] = i + 1
        pl['name'] = sanitize_player_name(pl.get('name'))
        pl['short_name'] = f"P{pl['seed']}"
        pl['display_name'] = format_player_display(pl)
        state['players'][i] = pl
        player_map[pl['id']] = pl

    match_map = {m['id']: m for m in state['matches']}

    def resolve_source(source: tuple[str, str]) -> str | None:
        kind, ref = source
        if kind == 'player':
            return ref
        up = match_map.get(ref)
        if not up or up.get('status') != 'complete':
            return None
        return up.get('winner_player_id')

    def player_label(pid: str | None) -> str:
        return player_map[pid]['short_name'] if pid and pid in player_map else 'TBD'

    for d in MATCH_DEFINITIONS:
        m = match_map[d['id']]
        m['round'] = d['round']
        m['order'] = d['order']
        m['label'] = d['label']

        next_a = resolve_source(d['sourceA'])
        next_b = resolve_source(d['sourceB'])

        # Round-of-16 matches use fixed player seeds; all later rounds use prior-round winners.
        if d['round'] != 'round_of_16':
            for side, next_id in (('a', next_a), ('b', next_b)):
                score_k = f'score_{side}'
                owner_k = f'owner_{side}_player_id'
                stale_k = f'stale_{side}'
                notice_k = f'stale_notice_{side}'
                score_val = m.get(score_k)
                owner_id = m.get(owner_k)

                if score_val is not None:
                    if owner_id and next_id != owner_id:
                        msg = (
                            f"{d['label']} competitor changed ({player_label(owner_id)} → {player_label(next_id)}). "
                            f"Previous score ({format_score(score_val)}) invalidated."
                        )
                        if clear_stale_scores:
                            m[score_k] = None
                            m[owner_k] = next_id
                            m[stale_k] = False
                        else:
                            m[stale_k] = True
                        m[notice_k] = msg
                    elif not next_id:
                        msg = f"{d['label']} competitor {side.upper()} is unresolved; score ({format_score(score_val)}) cannot advance a winner."
                        if clear_stale_scores:
                            m[score_k] = None
                            m[owner_k] = None
                            m[stale_k] = False
                        else:
                            m[stale_k] = True
                        m[notice_k] = msg
                    else:
                        if not owner_id:
                            m[owner_k] = next_id
                        m[stale_k] = False
                        m[notice_k] = None
                else:
                    m[owner_k] = next_id
                    m[stale_k] = False
                    if not clear_stale_scores:
                        m[notice_k] = None
        else:
            m['owner_a_player_id'] = next_a
            m['owner_b_player_id'] = next_b
            m['stale_a'] = False
            m['stale_b'] = False
            m['stale_notice_a'] = None
            m['stale_notice_b'] = None

        m['participant_a_id'] = next_a
        m['participant_b_id'] = next_b

        if (
            not m['participant_a_id']
            or not m['participant_b_id']
            or m['stale_a']
            or m['stale_b']
            or m['score_a'] is None
            or m['score_b'] is None
        ):
            m['status'] = 'pending'
            m['winner_player_id'] = None
        else:
            cmp = compare_scores(m['score_a'], m['score_b'])
            if cmp == 0:
                m['status'] = 'tie'
                m['winner_player_id'] = None
            elif cmp > 0:
                m['status'] = 'complete'
                m['winner_player_id'] = m['participant_a_id']
            else:
                m['status'] = 'complete'
                m['winner_player_id'] = m['participant_b_id']

    final_match = match_map['final']
    champ_id = final_match['winner_player_id'] if final_match['status'] == 'complete' else None
    state['bracket']['champion_player_id'] = champ_id
    if champ_id:
        state['bracket']['status'] = 'complete'
    elif any(m['score_a'] is not None or m['score_b'] is not None for m in state['matches']):
        state['bracket']['status'] = 'in_progress'
    else:
        state['bracket']['status'] = 'pending'

    if not sanitize_player_name(state['bracket'].get('name')):
        state['bracket']['name'] = 'SCORE BOARD'
    state['bracket']['updated_at'] = now
    return state


# GOOGLE SHEETS SYNC (from leaderboard sheets_sync.py)
# ============================================================

def parse_sheet_url(raw: str | None) -> dict[str, str] | None:
    if not raw or not isinstance(raw, str):
        return None
    trimmed = raw.strip()
    m = re.search(r'/spreadsheets/d/([a-zA-Z0-9-_]+)', trimmed)
    sheet_id = m.group(1) if m else (trimmed if re.fullmatch(r'[a-zA-Z0-9-_]{20,}', trimmed) else None)
    if not sheet_id:
        return None
    gid_match = re.search(r'[?&#]gid=([0-9]+)', trimmed)
    gid = gid_match.group(1) if gid_match else '0'
    return {
        'spreadsheet_id': sheet_id,
        'gid': gid,
        'normalized_url': f'https://docs.google.com/spreadsheets/d/{sheet_id}/edit?gid={gid}#gid={gid}',
    }


def build_csv_export_url(spreadsheet_id: str, gid: str = '0') -> str:
    import time
    from urllib.parse import quote
    cb = int(time.time() * 1000)
    return (
        f'https://docs.google.com/spreadsheets/d/{quote(spreadsheet_id)}/'
        f'export?format=csv&gid={quote(gid)}&_cb={cb}'
    )


def _get_cell(rows: list[list[str]], row_1based: int, col_0based: int) -> str:
    if row_1based - 1 >= len(rows):
        return ''
    row = rows[row_1based - 1]
    return str(row[col_0based]) if col_0based < len(row) else ''


def extract_inputs_from_csv(csv_text: str) -> dict[str, Any]:
    import csv
    import io
    clean = csv_text.lstrip('\ufeff')
    rows = list(csv.reader(io.StringIO(clean)))
    if len(rows) < 4:
        raise ValueError(f'Unexpected sheet structure: expected at least 4 rows, found {len(rows)}.')

    title = sanitize_player_name(_get_cell(rows, 1, 0)) or 'SCORE BOARD'
    players = [
        {
            'id': f'player_{i + 1}',
            'name': sanitize_player_name(_get_cell(rows, 4 + i, 0)),
        }
        for i in range(PLAYER_COUNT)
    ]

    warnings: list[str] = []

    def cell_score(row_num: int, col_idx: int, label: str) -> dict[str, Any]:
        parsed = parse_score_input(_get_cell(rows, row_num, col_idx), from_sheet=True)
        if not parsed['valid']:
            warnings.append(f"{label} (row {row_num}): {parsed['error']}")
            return {'value': None, 'error': parsed['error']}
        return {'value': parsed['value'], 'error': None}

    scores = {
        'r16_1': {'a': cell_score(4, 2, 'R16_1 Player 1'), 'b': cell_score(4, 4, 'R16_1 Player 2')},
        'r16_2': {'a': cell_score(4, 6, 'R16_2 Player 1'), 'b': cell_score(4, 8, 'R16_2 Player 2')},
        'r16_3': {'a': cell_score(4, 10, 'R16_3 Player 1'), 'b': cell_score(4, 12, 'R16_3 Player 2')},
        'r16_4': {'a': cell_score(4, 14, 'R16_4 Player 1'), 'b': cell_score(4, 16, 'R16_4 Player 2')},
        'r16_5': {'a': cell_score(5, 2, 'R16_5 Player 1'), 'b': cell_score(5, 4, 'R16_5 Player 2')},
        'r16_6': {'a': cell_score(5, 6, 'R16_6 Player 1'), 'b': cell_score(5, 8, 'R16_6 Player 2')},
        'r16_7': {'a': cell_score(5, 10, 'R16_7 Player 1'), 'b': cell_score(5, 12, 'R16_7 Player 2')},
        'r16_8': {'a': cell_score(5, 14, 'R16_8 Player 1'), 'b': cell_score(5, 16, 'R16_8 Player 2')},
        'qf_1': {'a': cell_score(6, 2, 'QF1 Side A'), 'b': cell_score(6, 4, 'QF1 Side B')},
        'qf_2': {'a': cell_score(6, 6, 'QF2 Side A'), 'b': cell_score(6, 8, 'QF2 Side B')},
        'qf_3': {'a': cell_score(6, 10, 'QF3 Side A'), 'b': cell_score(6, 12, 'QF3 Side B')},
        'qf_4': {'a': cell_score(6, 14, 'QF4 Side A'), 'b': cell_score(6, 16, 'QF4 Side B')},
        'sf_1': {'a': cell_score(7, 2, 'SF1 Side A'), 'b': cell_score(7, 4, 'SF1 Side B')},
        'sf_2': {'a': cell_score(7, 6, 'SF2 Side A'), 'b': cell_score(7, 8, 'SF2 Side B')},
        'final': {'a': cell_score(7, 10, 'Final Side A'), 'b': cell_score(7, 12, 'Final Side B')},
    }
    return {'title': title, 'players': players, 'scores': scores, 'warnings': warnings}


def _apply_downstream_scores(
    prev_state: dict[str, Any],
    cur_state: dict[str, Any],
    match_id: str,
    incoming: dict[str, Any],
    resolved_a: str | None,
    resolved_b: str | None,
) -> None:
    prev_m = next(m for m in prev_state['matches'] if m['id'] == match_id)
    m = next(m for m in cur_state['matches'] if m['id'] == match_id)

    for side, cur_player in (('a', resolved_a), ('b', resolved_b)):
        val = incoming[side]['value']
        score_k = f'score_{side}'
        owner_k = f'owner_{side}_player_id'
        if val != prev_m[score_k]:
            m[score_k] = val
            m[owner_k] = cur_player
        else:
            m[score_k] = val
            if val is not None and not prev_m[owner_k] and cur_player:
                m[owner_k] = cur_player


def apply_sheet_inputs_to_state(current_state: dict[str, Any], extracted: dict[str, Any]) -> dict[str, Any]:
    nxt = copy.deepcopy(current_state)
    nxt['bracket']['name'] = extracted['title']

    for i in range(PLAYER_COUNT):
        nxt['players'][i]['name'] = extracted['players'][i]['name']

    for m in nxt['matches']:
        if m['round'] == 'round_of_16':
            inc = extracted['scores'][m['id']]
            m['score_a'] = inc['a']['value']
            m['score_b'] = inc['b']['value']

    after_r16 = recalculate_tournament(nxt, clear_stale_scores=False)
    r16_winner = lambda mid: next((m['winner_player_id'] for m in after_r16['matches'] if m['id'] == mid and m['status'] == 'complete'), None)

    _apply_downstream_scores(current_state, after_r16, 'qf_1', extracted['scores']['qf_1'], r16_winner('r16_1'), r16_winner('r16_2'))
    _apply_downstream_scores(current_state, after_r16, 'qf_2', extracted['scores']['qf_2'], r16_winner('r16_3'), r16_winner('r16_4'))
    _apply_downstream_scores(current_state, after_r16, 'qf_3', extracted['scores']['qf_3'], r16_winner('r16_5'), r16_winner('r16_6'))
    _apply_downstream_scores(current_state, after_r16, 'qf_4', extracted['scores']['qf_4'], r16_winner('r16_7'), r16_winner('r16_8'))

    after_qf = recalculate_tournament(after_r16, clear_stale_scores=False)
    qf_winner = lambda mid: next((m['winner_player_id'] for m in after_qf['matches'] if m['id'] == mid and m['status'] == 'complete'), None)

    _apply_downstream_scores(current_state, after_qf, 'sf_1', extracted['scores']['sf_1'], qf_winner('qf_1'), qf_winner('qf_2'))
    _apply_downstream_scores(current_state, after_qf, 'sf_2', extracted['scores']['sf_2'], qf_winner('qf_3'), qf_winner('qf_4'))

    after_sf = recalculate_tournament(after_qf, clear_stale_scores=False)
    sf_winner = lambda mid: next((m['winner_player_id'] for m in after_sf['matches'] if m['id'] == mid and m['status'] == 'complete'), None)

    _apply_downstream_scores(current_state, after_sf, 'final', extracted['scores']['final'], sf_winner('sf_1'), sf_winner('sf_2'))
    return recalculate_tournament(after_sf, clear_stale_scores=False)


def get_state_signature(state: dict[str, Any]) -> str:
    return json.dumps({
        'name': state['bracket']['name'],
        'champion': state['bracket']['champion_player_id'],
        'players': [[t['name']] for t in state['players']],
        'matches': [
            [
                m['participant_a_id'],
                m['participant_b_id'],
                m['score_a'],
                m['score_b'],
                m['stale_a'],
                m['stale_b'],
                m['status'],
                m['winner_player_id'],
            ]
            for m in state['matches']
        ],
    }, sort_keys=True)


# PERSISTENCE (from leaderboard store.py)
# ============================================================

def load_tournament_state() -> dict[str, Any]:
    path = Path(STATE_FILE)
    try:
        if not path.exists():
            initial = create_default_tournament_state()
            save_tournament_state(initial)
            return initial
        raw = path.read_text(encoding='utf-8')
        if not raw.strip():
            initial = create_default_tournament_state()
            save_tournament_state(initial)
            return initial
        parsed = json.loads(raw)
        base = create_default_tournament_state()
        merged = {
            **base,
            **parsed,
            'bracket': {**base['bracket'], **(parsed.get('bracket') or {})},
            'sync': {**base['sync'], **(parsed.get('sync') or {})},
            'players': parsed['players'] if isinstance(parsed.get('players'), list) and len(parsed['players']) == PLAYER_COUNT else base['players'],
            'matches': parsed['matches'] if isinstance(parsed.get('matches'), list) and len(parsed['matches']) == len(MATCH_DEFINITIONS) else base['matches'],
        }
        return recalculate_tournament(merged)
    except Exception as exc:
        print(f'[engine] Failed to load tournament state, falling back to default: {exc}')
        return create_default_tournament_state()


def save_tournament_state(state: dict[str, Any]) -> None:
    path = Path(STATE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f'{path.name}.{os.getpid()}.tmp')
    tmp_path.write_text(json.dumps(state, indent=2), encoding='utf-8')
    os.replace(tmp_path, path)


# ============================================================
# SONG PARSER (from main app)
# ============================================================

def parse_song(line: str) -> tuple[str, str, str, str, str]:
    """
    Supports:

    NEW FORMAT:
    Song - Artist - Type - Level - ID

    OLD FORMAT:
    Song - MASTER 14 - ID
    Song - MASTER 14

    Returns:
    song, artist, type, level, id
    """

    line = line.strip()

    if not line:
        return "", "", "", "", ""

    # --------------------------------------------------------
    # New 5-field format
    # Song - Artist - DX/STD - Level - ID
    # --------------------------------------------------------

    parts = [x.strip() for x in line.rsplit(" - ", 4)]

    if len(parts) == 5:
        song, artist, song_type, level, sid = parts
        return song, artist, song_type.upper(), level, sid

    # --------------------------------------------------------
    # Old 3-field format
    # Song - MASTER 14 - ID
    # --------------------------------------------------------

    parts = [x.strip() for x in line.rsplit(" - ", 2)]

    if len(parts) == 3:
        song, difficulty, sid = parts
        diff_parts = difficulty.split()
        level = diff_parts[-1] if diff_parts else ""
        return song, "", "STD", level, sid

    # --------------------------------------------------------
    # Old 2-field format
    # Song - MASTER 14
    # --------------------------------------------------------

    parts = [x.strip() for x in line.rsplit(" - ", 1)]

    if len(parts) == 2:
        song, difficulty = parts
        diff_parts = difficulty.split()
        level = diff_parts[-1] if diff_parts else ""
        return song, "", "STD", level, ""

    return line, "", "", "", ""


# ============================================================
# STATE MUTATION HELPERS (unified)
# ============================================================

def set_overlay_state(
    a: str | None = None,
    b: str | None = None,
    song: str | None = None,
    tournament: str | None = None,
    score_a: str | float | Decimal | None = None,
    score_b: str | float | Decimal | None = None,
) -> dict[str, Any]:
    """Thread-safe state update for overlay fields. Bumps version."""
    global state
    with lock:
        if a is not None:
            state["a"] = str(a)
        if b is not None:
            state["b"] = str(b)
        if song is not None:
            state["song"] = str(song)
        if tournament is not None:
            state["tournament"] = str(tournament)

        for k, val in (("score_a", score_a), ("score_b", score_b)):
            if val is not None:
                try:
                    score = Decimal(str(val))
                    if not score.is_finite():
                        raise InvalidOperation
                    state[k] = str(max(Decimal(0), score).quantize(Decimal("0.01")))
                except (TypeError, ValueError, InvalidOperation):
                    state[k] = "0.00"

        state["version"] += 1
        save_state()
    return state


def set_tournament_state(new_state: dict[str, Any]) -> dict[str, Any]:
    """Thread-safe tournament bracket state update. Bumps version."""
    global state
    with lock:
        state.update(new_state)
        state["version"] += 1
        save_state()
    return state


def bump_version() -> dict[str, Any]:
    """Force overlay reload by bumping version."""
    global state
    with lock:
        state["version"] += 1
        save_state()
    return state


def get_state() -> dict[str, Any]:
    """Get current state (thread-safe read)."""
    with lock:
        return copy.deepcopy(state)


# Initialize tournament state if missing
def ensure_tournament_state() -> dict[str, Any]:
    """Ensure tournament bracket fields exist in state."""
    global state
    with lock:
        needed = False
        if "players" not in state or not state["players"] or len(state["players"]) != PLAYER_COUNT:
            state["players"] = create_initial_players()
            needed = True
        if "matches" not in state or not state["matches"] or len(state["matches"]) != len(MATCH_DEFINITIONS):
            state["matches"] = create_initial_matches()
            needed = True
        if "bracket" not in state or not isinstance(state.get("bracket"), dict):
            state["bracket"] = {
                'id': 'tourney_1',
                'name': state.get("tourney_name", "SCORE BOARD"),
                'subtitle': '16-Player 1v1 Single-Elimination Tournament',
                'format': '1v1',
                'status': state.get("tourney_status", "pending"),
                'champion_player_id': state.get("champion_player_id"),
                'spotlight_match_id': 'r16_1',
                'created_at': _now_iso(),
                'updated_at': _now_iso(),
            }
            needed = True

        if needed:
            state = recalculate_tournament(state)
            save_state()
    return state


# Initialize on import
ensure_tournament_state()