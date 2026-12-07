"""
Combined Flask server for maimai DX tournament overlays + tournament bracket/organizer views.

Merges:
  - D:\\obs\\web/app.py (maimai overlay server: /, /api/set, /api/state, /api/reload,
    /player, /score, /song, /jack, /tournament, /jacket/<file>)
  - D:\\obs\\web/leaderboard/start.py (tournament scoreboard: /organizer, /obs, /match,
    /api/state, /api/events SSE, /api/sync/config, /api/tournament/update,
    /api/tournament/reset, /update)

Single state.json persistence, threading.Lock for all state mutations, SSE for
real-time updates, Google Sheets sync support.
"""

import csv
import io
import json
import math
import os
import queue
import re
import threading
import urllib.error
import urllib.request
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from flask import Flask, jsonify, redirect, render_template_string, request, send_from_directory
from markupsafe import Markup
from urllib.parse import quote

# ============================================================
# CONFIGURATION
# ============================================================

BASE = os.path.dirname(os.path.abspath(__file__))

NAMES_FILE = os.path.join(BASE, "names.txt")
SONGS_FILE = os.path.join(BASE, "songs.txt")
STATE_FILE = os.path.join(BASE, "state.json")
JACKETS_DIR = os.path.join(BASE, "jackets")

PUBLIC_DIR = os.path.join(BASE, "public")
STYLE_DIR = os.path.join(PUBLIC_DIR, "styles")
JS_DIR = os.path.join(PUBLIC_DIR, "js")

DX_LOGO = "https://maimaidx-eng.com/maimai-mobile/img/music_dx.png"
STD_LOGO = "https://maimaidx-eng.com/maimai-mobile/img/music_standard.png"

TOURNAMENTS = [
    "Vòng bảng",
    "Vòng tứ kết",
    "Vòng bán kết",
    "Trận tranh hạng ba",
    "Trận chung kết",
]

DEFAULT_SHEET_URL = (
    "https://docs.google.com/spreadsheets/d/"
    "17t7g0L_Vx0Z8eIaB1go_jHF89qp7bvTRCj3-qsOrmF8/edit?gid=0#gid=0"
)

app = Flask(__name__)

# Single global lock for ALL state mutations (both maimai overlay & tournament).
lock = threading.Lock()

# SSE clients for real-time tournament updates.
_sse_clients: set = set()
_poller_wake = threading.Event()

# Sync runtime state (tracked alongside state.json).
_sync_runtime = {
    "status": "connecting",
    "lastSyncAt": None,
    "lastChangedAt": None,
    "lastError": None,
    "warnings": [],
}

# ============================================================
# TOURNAMENT ENGINE (from leaderboard/lib/engine.py)
# ============================================================

MATCH_DEFINITIONS = [
    {"id": "qf_1", "round": "quarterfinal", "order": 1, "label": "QF 1", "sourceA": ("team", "team_1"), "sourceB": ("team", "team_2")},
    {"id": "qf_2", "round": "quarterfinal", "order": 2, "label": "QF 2", "sourceA": ("team", "team_3"), "sourceB": ("team", "team_4")},
    {"id": "qf_3", "round": "quarterfinal", "order": 3, "label": "QF 3", "sourceA": ("team", "team_5"), "sourceB": ("team", "team_6")},
    {"id": "qf_4", "round": "quarterfinal", "order": 4, "label": "QF 4", "sourceA": ("team", "team_7"), "sourceB": ("team", "team_8")},
    {"id": "sf_1", "round": "semifinal", "order": 1, "label": "SF 1", "sourceA": ("winner", "qf_1"), "sourceB": ("winner", "qf_2")},
    {"id": "sf_2", "round": "semifinal", "order": 2, "label": "SF 2", "sourceA": ("winner", "qf_3"), "sourceB": ("winner", "qf_4")},
    {"id": "final", "round": "final", "order": 1, "label": "FINAL", "sourceA": ("winner", "sf_1"), "sourceB": ("winner", "sf_2")},
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def sanitize_player_name(val) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def format_team_display(team: dict) -> str:
    p1 = sanitize_player_name(team.get("player_1_name"))
    p2 = sanitize_player_name(team.get("player_2_name"))
    if p1 and p2:
        return f"{p1} & {p2}"
    if p1:
        return f"{p1} & TBD"
    if p2:
        return f"TBD & {p2}"
    return f"Team {team['seed']} — TBD"


def create_initial_teams() -> list:
    return [
        {
            "id": f"team_{i}",
            "seed": i,
            "player_1_name": "",
            "player_2_name": "",
            "display_name": f"Team {i} — TBD",
            "short_name": f"Team {i}",
        }
        for i in range(1, 9)
    ]


def create_initial_matches() -> list:
    now = _now_iso()
    matches = []
    for d in MATCH_DEFINITIONS:
        sa_type, sa_val = d["sourceA"]
        sb_type, sb_val = d["sourceB"]
        matches.append({
            "id": d["id"],
            "round": d["round"],
            "order": d["order"],
            "label": d["label"],
            "participant_a_id": sa_val if sa_type == "team" else None,
            "participant_b_id": sb_val if sb_type == "team" else None,
            "score_a": None,
            "score_b": None,
            "owner_a_team_id": sa_val if sa_type == "team" else None,
            "owner_b_team_id": sb_val if sa_type == "team" else None,
            "stale_a": False,
            "stale_b": False,
            "stale_notice_a": None,
            "stale_notice_b": None,
            "status": "pending",
            "winner_team_id": None,
            "songs": [
                {"title": "Song #1", "jacket_url": "", "score_a": None, "score_b": None},
                {"title": "Song #2", "jacket_url": "", "score_a": None, "score_b": None},
                {"title": "Song #3", "jacket_url": "", "score_a": None, "score_b": None},
            ],
            "updated_at": now,
        })
    return matches


def parse_score_input(raw, *, from_sheet: bool = False) -> dict:
    if raw is None:
        return {"valid": True, "value": None}
    if isinstance(raw, bool):
        return {"valid": False, "error": "Score must be numeric."}
    if isinstance(raw, (int, float)):
        if not math.isfinite(raw):
            return {"valid": False, "error": "Score must be a finite number."}
        if raw < 0:
            return {"valid": False, "error": "Score cannot be negative."}
        return {"valid": True, "value": int(raw) if isinstance(raw, float) and raw.is_integer() else raw}

    s = str(raw).strip()
    if s == "":
        return {"valid": True, "value": None}
    if s.startswith("-"):
        return {"valid": False, "error": "Score cannot be negative."}

    norm = re.sub(r"\s+", "", s)
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", norm):
        norm = norm.replace(",", "")
    elif from_sheet and re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", norm):
        norm = norm.replace(".").replace(",", ".")
    elif from_sheet and re.fullmatch(r"\d+,\d+", norm):
        norm = norm.replace(",", ".")

    if not re.fullmatch(r"\d+(\.\d+)?", norm):
        return {"valid": False, "error": f'Invalid score "{s}". Enter a non-negative number.'}

    num = float(norm)
    if not math.isfinite(num) or num < 0:
        return {"valid": False, "error": f'Invalid score "{s}".'}
    val = int(norm) if "." not in norm else (int(num) if num.is_integer() else num)
    return {"valid": True, "value": val}


def recalculate_tournament(input_state: dict, *, clear_stale_scores: bool = False) -> dict:
    state = deepcopy(input_state)
    now = _now_iso()

    team_map = {}
    for i in range(8):
        t = state["teams"][i] if i < len(state.get("teams", [])) else {"id": f"team_{i + 1}", "seed": i + 1}
        t["id"] = f"team_{i + 1}"
        t["seed"] = i + 1
        t["player_1_name"] = sanitize_player_name(t.get("player_1_name"))
        t["player_2_name"] = sanitize_player_name(t.get("player_2_name"))
        t["short_name"] = f"Team {t['seed']}"
        t["display_name"] = format_team_display(t)
        state["teams"][i] = t
        team_map[t["id"]] = t

    match_map = {m["id"]: m for m in state["matches"]}

    def resolve_source(source):
        kind, ref = source
        if kind == "team":
            return ref
        up = match_map.get(ref)
        if not up or up.get("status") != "complete":
            return None
        return up.get("winner_team_id")

    def team_label(tid):
        return team_map[tid]["short_name"] if tid and tid in team_map else "TBD"

    for d in MATCH_DEFINITIONS:
        m = match_map[d["id"]]
        m["round"] = d["round"]
        m["order"] = d["order"]
        m["label"] = d["label"]

        next_a = resolve_source(d["sourceA"])
        next_b = resolve_source(d["sourceB"])

        if d["round"] != "quarterfinal":
            for side, next_id in (("a", next_a), ("b", next_b)):
                score_k = f"score_{side}"
                owner_k = f"owner_{side}_team_id"
                stale_k = f"stale_{side}"
                notice_k = f"stale_notice_{side}"
                score_val = m.get(score_k)
                owner_id = m.get(owner_k)

                if score_val is not None:
                    if owner_id and next_id != owner_id:
                        msg = (
                            f"{d['label']} competitor changed ({team_label(owner_id)} → {team_label(next_id)}). "
                            f"Previous score invalidated."
                        )
                        if clear_stale_scores:
                            m[score_k] = None
                            m[owner_k] = next_id
                            m[stale_k] = False
                        else:
                            m[stale_k] = True
                        m[notice_k] = msg
                    elif not next_id:
                        msg = f"{d['label']} competitor {side.upper()} is unresolved; score cannot advance a winner."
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
            m["owner_a_team_id"] = next_a
            m["owner_b_team_id"] = next_b
            m["stale_a"] = False
            m["stale_b"] = False
            m["stale_notice_a"] = None
            m["stale_notice_b"] = None

        m["participant_a_id"] = next_a
        m["participant_b_id"] = next_b

        if (
            not m["participant_a_id"]
            or not m["participant_b_id"]
            or m["stale_a"]
            or m["stale_b"]
            or m["score_a"] is None
            or m["score_b"] is None
        ):
            m["status"] = "pending"
            m["winner_team_id"] = None
        else:
            if abs(float(m["score_a"]) - float(m["score_b"])) < 1e-12:
                m["status"] = "tie"
                m["winner_team_id"] = None
            else:
                da, db = Decimal(str(m["score_a"])), Decimal(str(m["score_b"]))
                m["status"] = "complete"
                m["winner_team_id"] = m["participant_a_id"] if da > db else m["participant_b_id"]

    final_match = match_map["final"]
    champ_id = final_match["winner_team_id"] if final_match["status"] == "complete" else None
    state["tournament"]["champion_team_id"] = champ_id
    if champ_id:
        state["tournament"]["status"] = "complete"
    elif any(m["score_a"] is not None or m["score_b"] is not None for m in state["matches"]):
        state["tournament"]["status"] = "in_progress"
    else:
        state["tournament"]["status"] = "pending"

    if not sanitize_player_name(state["tournament"].get("name")):
        state["tournament"]["name"] = "SCORE BOARD"
    state["tournament"]["updated_at"] = now
    return state


def create_default_tournament_state() -> dict:
    now = _now_iso()
    state = {
        "tournament": {
            "id": "tourney_1",
            "name": "SCORE BOARD",
            "subtitle": "16-Player 2v2 Single-Elimination Tournament",
            "status": "pending",
            "champion_team_id": None,
            "spotlight_match_id": "qf_1",
            "created_at": now,
            "updated_at": now,
        },
        "sync": {
            "mode": "sheet",
            "sheet_url": DEFAULT_SHEET_URL,
            "spreadsheet_id": "17t7g0L_Vx0Z8eIaB1go_jHF89qp7bvTRCj3-qsOrmF8",
            "gid": "0",
            "poll_interval_ms": 1500,
        },
        "teams": create_initial_teams(),
        "matches": create_initial_matches(),
    }
    return recalculate_tournament(state)


def get_state_signature(state: dict) -> str:
    return json.dumps({
        "name": state["tournament"]["name"],
        "champion": state["tournament"]["champion_team_id"],
        "teams": [[t["player_1_name"], t["player_2_name"]] for t in state["teams"]],
        "matches": [
            [
                m["participant_a_id"],
                m["participant_b_id"],
                m["score_a"],
                m["score_b"],
                m["stale_a"],
                m["stale_b"],
                m["status"],
                m["winner_team_id"],
            ]
            for m in state["matches"]
        ],
    }, sort_keys=True)


# ============================================================
# GOOGLE SHEETS SYNC (from leaderboard/lib/sheets_sync.py)
# ============================================================

def parse_sheet_url(raw):
    if not raw or not isinstance(raw, str):
        return None
    trimmed = raw.strip()
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", trimmed)
    sheet_id = m.group(1) if m else (trimmed if re.fullmatch(r"[a-zA-Z0-9-_]{20,}", trimmed) else None)
    if not sheet_id:
        return None
    gid_match = re.search(r"[?&#]gid=([0-9]+)", trimmed)
    gid = gid_match.group(1) if gid_match else "0"
    return {
        "spreadsheet_id": sheet_id,
        "gid": gid,
        "normalized_url": f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit?gid={gid}#gid={gid}",
    }


def build_csv_export_url(spreadsheet_id: str, gid: str = "0") -> str:
    cb = int(datetime.now().timestamp() * 1000)
    return (
        f"https://docs.google.com/spreadsheets/d/{quote(spreadsheet_id)}/"
        f"export?format=csv&gid={quote(gid)}&_cb={cb}"
    )


def _get_cell(rows, row_1based, col_0based):
    if row_1based - 1 >= len(rows):
        return ""
    row = rows[row_1based - 1]
    return str(row[col_0based]) if col_0based < len(row) else ""


def extract_inputs_from_csv(csv_text: str) -> dict:
    clean = csv_text.lstrip("\ufeff")
    rows = list(csv.reader(io.StringIO(clean)))
    if len(rows) < 4:
        raise ValueError(f"Unexpected sheet structure: expected at least 4 rows, found {len(rows)}.")

    title = sanitize_player_name(_get_cell(rows, 1, 0)) or "SCORE BOARD"
    teams = [
        {
            "id": f"team_{i + 1}",
            "player_1_name": sanitize_player_name(_get_cell(rows, 4 + i * 2, 0)),
            "player_2_name": sanitize_player_name(_get_cell(rows, 5 + i * 2, 0)),
        }
        for i in range(8)
    ]

    warnings = []

    def cell_score(row_num, col_idx, label):
        parsed = parse_score_input(_get_cell(rows, row_num, col_idx), from_sheet=True)
        if not parsed["valid"]:
            warnings.append(f"{label} (row {row_num}): {parsed['error']}")
            return {"value": None, "error": parsed["error"]}
        return {"value": parsed["value"], "error": None}

    scores = {
        "qf_1": {"a": cell_score(4, 2, "QF1 Team 1"), "b": cell_score(6, 2, "QF1 Team 2")},
        "qf_2": {"a": cell_score(8, 2, "QF2 Team 3"), "b": cell_score(10, 2, "QF2 Team 4")},
        "qf_3": {"a": cell_score(12, 2, "QF3 Team 5"), "b": cell_score(14, 2, "QF3 Team 6")},
        "qf_4": {"a": cell_score(16, 2, "QF4 Team 7"), "b": cell_score(18, 2, "QF4 Team 8")},
        "sf_1": {"a": cell_score(4, 4, "SF1 Side A"), "b": cell_score(8, 4, "SF1 Side B")},
        "sf_2": {"a": cell_score(12, 4, "SF2 Side A"), "b": cell_score(16, 4, "SF2 Side B")},
        "final": {"a": cell_score(4, 6, "Final Side A"), "b": cell_score(12, 6, "Final Side B")},
    }
    return {"title": title, "teams": teams, "scores": scores, "warnings": warnings}


def apply_sheet_inputs_to_state(current_state, extracted) -> dict:
    nxt = deepcopy(current_state)
    nxt["tournament"]["name"] = extracted["title"]

    for i in range(8):
        nxt["teams"][i]["player_1_name"] = extracted["teams"][i]["player_1_name"]
        nxt["teams"][i]["player_2_name"] = extracted["teams"][i]["player_2_name"]

    for m in nxt["matches"]:
        if m["round"] == "quarterfinal":
            inc = extracted["scores"][m["id"]]
            m["score_a"] = inc["a"]["value"]
            m["score_b"] = inc["b"]["value"]

    after_qf = recalculate_tournament(nxt, clear_stale_scores=False)
    qf_winner = lambda mid: next((m["winner_team_id"] for m in after_qf["matches"] if m["id"] == mid and m["status"] == "complete"), None)

    def _apply_downstream(prev_state, cur_state, match_id, incoming, resolved_a, resolved_b):
        prev_m = next(m for m in prev_state["matches"] if m["id"] == match_id)
        m = next(m for m in cur_state["matches"] if m["id"] == match_id)
        for side, cur_team in (("a", resolved_a), ("b", resolved_b)):
            val = incoming[side]["value"]
            score_k = f"score_{side}"
            owner_k = f"owner_{side}_team_id"
            if val != prev_m[score_k]:
                m[score_k] = val
                m[owner_k] = cur_team
            else:
                m[score_k] = val
                if val is not None and not prev_m[owner_k] and cur_team:
                    m[owner_k] = cur_team

    _apply_downstream(current_state, after_qf, "sf_1", extracted["scores"]["sf_1"], qf_winner("qf_1"), qf_winner("qf_2"))
    after_sf = recalculate_tournament(after_qf, clear_stale_scores=False)
    sf_winner = lambda mid: next((m["winner_team_id"] for m in after_sf["matches"] if m["id"] == mid and m["status"] == "complete"), None)
    _apply_downstream(current_state, after_sf, "final", extracted["scores"]["final"], sf_winner("sf_1"), sf_winner("sf_2"))
    return recalculate_tournament(after_sf, clear_stale_scores=False)


# ============================================================
# STATE LOAD / SAVE
# ============================================================

def read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig") as f:
        return [ln.strip() for ln in f if ln.strip()]


def load_state() -> dict:
    # Start with tournament defaults (includes teams, matches, tournament dict, sync)
    default = create_default_tournament_state()

    # Add overlay-specific defaults
    default.setdefault("a", "")
    default.setdefault("b", "")
    default.setdefault("song", "")
    default.setdefault("tournament_type", "")
    default.setdefault("score_a", "0.00")
    default.setdefault("score_b", "0.00")
    default.setdefault("version", 0)

    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            disk = json.load(f)

        # Overlay fields
        for k in ("a", "b", "song", "score_a", "score_b", "version"):
            if k in disk:
                default[k] = disk[k]

        if "tournament_type" in disk:
            default["tournament_type"] = disk["tournament_type"]

        # Older state files stored the admin selection in "tournament".
        if "tournament" in disk and isinstance(disk["tournament"], str):
            default["tournament_type"] = disk["tournament"]
        elif "tournament" in disk and isinstance(disk["tournament"], dict):
            # Normal: merge tournament dict
            default["tournament"].update(disk["tournament"])

        # Tournament sub-structures
        if "sync" in disk and isinstance(disk["sync"], dict):
            default["sync"].update(disk["sync"])
        if "teams" in disk and isinstance(disk["teams"], list):
            default["teams"] = disk["teams"]
        if "matches" in disk and isinstance(disk["matches"], list):
            default["matches"] = disk["matches"]

    except Exception:
        pass

    return default


state = load_state()


def save_state():
    # Save all fields at top level (overlay + tournament)
    payload = {
        "a": state.get("a", ""),
        "b": state.get("b", ""),
        "song": state.get("song", ""),
        "tournament_type": state.get("tournament_type", ""),
        "tournament": state.get("tournament", {}),  # Save as dict, not string
        "score_a": state.get("score_a", "0.00"),
        "score_b": state.get("score_b", "0.00"),
        "version": state.get("version", 0),
        "sync": state.get("sync", {}),
        "teams": state.get("teams", []),
        "matches": state.get("matches", []),
    }
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


# ============================================================
# CACHE CONTROL
# ============================================================

def nocache(resp):
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    return resp


@app.after_request
def add_headers(resp):
    return nocache(resp)


# ============================================================
# SSE HELPERS
# ============================================================

def broadcast_state(event_name: str = "state") -> None:
    payload = {
        **state,
        "syncStatus": {
            **_sync_runtime,
            "mode": state["sync"]["mode"],
            "sheet_url": state["sync"]["sheet_url"],
            "spreadsheet_id": state["sync"]["spreadsheet_id"],
            "gid": state["sync"]["gid"],
            "poll_interval_ms": state["sync"]["poll_interval_ms"],
        },
    }
    frame = f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"
    with lock:
        clients = list(_sse_clients)
    for q_ in clients:
        try:
            q_.put_nowait(frame)
        except Exception:
            pass


# ============================================================
# MAIMAI OVERLAY: SONG PARSER
# ============================================================

def parse_song(line):
    line = line.strip()
    if not line:
        return "", "", "", "", ""

    parts = [x.strip() for x in line.rsplit(" - ", 4)]
    if len(parts) == 5:
        song, artist, song_type, level, sid = parts
        return song, artist, song_type.upper(), level, sid

    parts = [x.strip() for x in line.rsplit(" - ", 2)]
    if len(parts) == 3:
        song, difficulty, sid = parts
        diff_parts = difficulty.split()
        level = diff_parts[-1] if diff_parts else ""
        return song, "", "STD", level, sid

    parts = [x.strip() for x in line.rsplit(" - ", 1)]
    if len(parts) == 2:
        song, difficulty = parts
        diff_parts = difficulty.split()
        level = diff_parts[-1] if diff_parts else ""
        return song, "", "STD", level, ""

    return line, "", "", "", ""


# ============================================================
# MAIMAI OVERLAY: ADMIN PANEL
# ============================================================

PANEL = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>OBS Panel</title>

<style>
body {
    font-family: sans-serif;
    max-width: 520px;
    margin: 30px auto;
    padding: 0 12px;
}

label {
    display: block;
    margin-top: 14px;
    font-weight: bold;
}

select, button, input {
    width: 100%;
    padding: 8px;
    font-size: 16px;
    margin-top: 4px;
}

.row {
    display: flex;
    gap: 8px;
}

.sc {
    flex: 1;
}

.sc button {
    width: 48px;
}

.sc input {
    text-align: center;
    width: 100%;
    box-sizing: border-box;
}

#msg {
    margin-top: 12px;
    color: green;
    min-height: 1.2em;
}

small {
    color: #666;
}

#songwrap {
    position: relative;
}

#songbtn {
    display: flex;
    align-items: center;
    gap: 10px;
    text-align: left;
    cursor: pointer;
    box-sizing: border-box;
}

#songbtn .thumb,
.song-row .thumb {
    width: 40px;
    height: 40px;
    flex: 0 0 40px;
    object-fit: cover;
    border-radius: 4px;
}

#songbtn .ph,
.song-row .ph {
    width: 40px;
    height: 40px;
    flex: 0 0 40px;
    border-radius: 4px;
    background: #ddd;
    color: #888;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 20px;
}

#songbtn .meta,
.song-row .meta {
    flex: 1;
    min-width: 0;
    overflow: hidden;
}

#songbtn .t,
.song-row .t {
    font-weight: bold;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    width: 100%;
}

#songbtn small,
.song-row small {
    display: block;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}

#songlist {
    position: absolute;
    z-index: 10;
    left: 0;
    right: 0;
    background: white;
    border: 1px solid #767676;
    border-radius: 2px;
    max-height: 320px;
    overflow-y: auto;
    box-shadow: 0 4px 12px rgba(0, 0, 0, .15);
}

#songsearch {
    margin: 0;
    border: 0;
    border-bottom: 1px solid #ddd;
    border-radius: 0;
    outline: none;
    box-sizing: border-box;
}

.song-row {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 6px 8px;
    cursor: pointer;
}

.song-row:hover {
    background: #f0e6ff;
}

.song-row.sel {
    background: #e5d4ff;
}

.badge {
    flex: 0 0 auto;
    font-size: 11px;
    font-weight: bold;
    padding: 2px 6px;
    border-radius: 4px;
    color: white;
}

.badge.dx {
    background: #8749c8;
}

.badge.std {
    background: #3aa356;
}

.lv {
    flex: 0 0 auto;
    font-weight: bold;
    min-width: 2ch;
    text-align: right;
}
</style>
</head>

<body>

<h2>OBS Admin Panel</h2>

<label>Player A</label>
<select id="a">
{% for n in names %}
<option value="{{n}}" {{'selected' if n==s.a}}>{{n}}</option>
{% endfor %}
</select>

<label>Player B</label>
<select id="b">
{% for n in names %}
<option value="{{n}}" {{'selected' if n==s.b}}>{{n}}</option>
{% endfor %}
</select>

<label>Score (A / B)</label>
<div class="row">
<div class="row sc">
<button onclick="bump('score_a', -1)">-</button>
<input type="number" id="score_a" min="0" step="0.01" value="{{'%.2f'|format(s.score_a|float)}}">
<button onclick="bump('score_a', 1)">+</button>
</div>
<div class="row sc">
<button onclick="bump('score_b', -1)">-</button>
<input type="number" id="score_b" min="0" step="0.01" value="{{'%.2f'|format(s.score_b|float)}}">
<button onclick="bump('score_b', 1)">+</button>
</div>
</div>
<div class="row">
<button onclick="updateScores()">Update score instantly</button>
<button onclick="resetScore()">Reset score</button>
</div>

<label>Song</label>
{% macro rowinner(e) %}
{% if e.jacket %}<img class="thumb" src="/jacket/{{e.sid}}.png" loading="lazy" alt="">{% else %}<div class="ph">♪</div>{% endif %}
<div class="meta"><div class="t">{{e.name}}</div>{% if e.artist %}<small>{{e.artist}}</small>{% endif %}</div>
{% if e.type %}<span class="badge {{e.type|lower}}">{{e.type}}</span>{% endif %}
{% if e.level %}<span class="lv">{{e.level}}</span>{% endif %}
{% endmacro %}
<div id="songwrap">
<input type="hidden" id="song" value="{{s.song}}">
<button type="button" id="songbtn" onclick="toggleSongs()">
{% if cur %}
{{ rowinner(cur) }}
{% else %}
<div class="ph">♪</div><div class="meta"><div class="t">— no song —</div></div>
{% endif %}
</button>
<div id="songlist" hidden>
<input type="text" id="songsearch" placeholder="Search songs..." oninput="filterSongs()">
{% for e in songs %}
<div class="song_row {{'sel' if cur and e.raw==cur.raw}}" data-v="{{e.raw}}" data-s="{{e.raw|lower}}" onclick="pickSong(this)">
{{ rowinner(e) }}
</div>
{% endfor %}
</div>
</div>

<label>Tournament</label>
<select id="tournament_type">
{% for n in tournaments %}
<option value="{{n}}" {{'selected' if n==s.tournament_type}}>{{n}}</option>
{% endfor %}
</select>

<div class="row" style="margin-top:18px">
<button onclick="update()"><b>Update</b></button>
<button onclick="swap()">Swap A/B</button>
<button onclick="clearAll()">Clear</button>
</div>

<div class="row">
<button onclick="reloadLists()">Reload txt files</button>
</div>

<div id="msg"></div>

<small>
OBS sources:
<br>
/player?a &nbsp; /player?b &nbsp; /score?a &nbsp; /score?b &nbsp; /song &nbsp; /tournament &nbsp; /jack
</small>

<script>
const ids = ["a", "b", "song", "tournament_type", "score_a", "score_b"];

function val() {
    const o = {};
    ids.forEach(i => o[i] = document.getElementById(i).value);
    return o;
}

function say(t) {
    const m = document.getElementById("msg");
    m.textContent = t;
    setTimeout(() => m.textContent = "", 2000);
}

async function post(url, body) {
    const r = await fetch(url, {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(body || {})
    });
    return r.json();
}

async function update() {
    await post("/api/set", val());
    say("Updated");
}

async function updateScores() {
    const scores = Object.fromEntries(["score_a", "score_b"].map(id => [id, document.getElementById(id).value]));
    await post("/api/set", scores);
    say("Scores updated");
}

function swap() {
    const a = document.getElementById("a");
    const b = document.getElementById("b");
    [a.value, b.value] = [b.value, a.value];
    update();
}

async function clearAll() {
    await post("/api/set", {
        a: "",
        b: "",
        song: "",
        tournament_type: "",
        score_a: 0,
        score_b: 0
    });
    location.reload();
}

function bump(id, d) {
    const el = document.getElementById(id);
    el.value = Math.max(0, (parseFloat(el.value) || 0) + d).toFixed(2);
    updateScores();
}

function resetScore() {
    document.getElementById("score_a").value = 0;
    document.getElementById("score_b").value = 0;
    update();
}

async function reloadLists() {
    await post("/api/reload");
    location.reload();
}

function toggleSongs() {
    const l = document.getElementById("songlist");
    l.hidden = !l.hidden;
    if (!l.hidden) {
        const s = document.getElementById("songsearch");
        s.value = "";
        filterSongs();
        s.focus();
    }
}

function filterSongs() {
    const q = document.getElementById("songsearch").value.toLowerCase();
    document.querySelectorAll(".song_row").forEach(r => {
        r.style.display = r.dataset.s.includes(q) ? "" : "none";
    });
}

function pickSong(el) {
    document.getElementById("song").value = el.dataset.v;
    document.getElementById("songbtn").innerHTML = el.innerHTML;
    document.querySelectorAll(".song_row.sel").forEach(r => r.classList.remove("sel"));
    el.classList.add("sel");
    document.getElementById("songlist").hidden = true;
}

document.addEventListener("click", e => {
    if (!document.getElementById("songwrap").contains(e.target))
        document.getElementById("songlist").hidden = true;
});
</script>

</body>
</html>"""


@app.route("/")
def panel():
    names = read_lines(NAMES_FILE)

    songs = []
    for raw in read_lines(SONGS_FILE):
        name, artist, song_type, level, sid = parse_song(raw)
        songs.append({
            "raw": raw,
            "name": name,
            "artist": artist,
            "type": song_type,
            "level": level,
            "sid": sid,
            "jacket": bool(
                sid.isalnum()
                and os.path.isfile(os.path.join(JACKETS_DIR, f"{sid}.png"))
            ),
        })

    cur = next((e for e in songs if e["raw"] == state.get("song")), None)

    return render_template_string(
        PANEL,
        names=names,
        songs=songs,
        cur=cur,
        tournaments=TOURNAMENTS,
        s=state,
    )


# ============================================================
# MAIMAI OVERLAY: API
# ============================================================

@app.route("/api/set", methods=["POST"])
def api_set():
    data = request.get_json(silent=True) or {}

    with lock:
        for k in ("a", "b", "song"):
            if k in data:
                state[k] = str(data[k])

        if "tournament_type" in data or ("tournament" in data and isinstance(data["tournament"], str)):
            state["tournament_type"] = str(data.get("tournament_type", data.get("tournament", "")))

        for k in ("score_a", "score_b"):
            if k in data:
                try:
                    score = Decimal(str(data[k]))
                    if not score.is_finite():
                        raise InvalidOperation
                    state[k] = str(max(Decimal(0), score).quantize(Decimal("0.01")))
                except (TypeError, ValueError, InvalidOperation):
                    state[k] = "0.00"

        state["version"] += 1
        save_state()

    return jsonify(state)


@app.route("/api/reload", methods=["POST"])
def api_reload():
    with lock:
        state["version"] += 1
        save_state()

    return jsonify(ok=True)


@app.route("/api/state")
def api_state():
    return jsonify(state)


# ============================================================
# MAIMAI OVERLAY: DISPLAY SYSTEM
# ============================================================

DISPLAY = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>{{title}}</title>

{% if css %}
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Open+Sans:wght@700;800&display=swap" rel="stylesheet">
<style>{{css|safe}}</style>
{% endif %}
</head>

<body>
{{text}}

<script>
const v = {{version}};

setInterval(async () => {
    try {
        const r = await fetch("/api/state?t=" + Date.now(), {
            cache: "no-store"
        });

        const s = await r.json();

        if (s.version !== v) {
            location.reload();
        }
    } catch(e) {}
}, 1000);
</script>

</body>
</html>"""


def show(title, text, css=""):
    return render_template_string(
        DISPLAY,
        title=title,
        text=text,
        css=css,
        version=state["version"],
    )


PLAYER_CSS = """
html, body {
    margin: 0;
    padding: 0;
    background: transparent;
    overflow: hidden;
}

body {
    font-family: 'Open Sans', 'Segoe UI', Arial, sans-serif;
    font-weight: 800;
    text-transform: uppercase;
    color: white;
}
"""


def resolve_side(side=None):
    if side is None:
        qs = request.query_string.decode().lstrip("?").lower()
        p = request.args.get("p", "").lower()

        side = "b" if (
            p == "b" or
            (not p and qs[:1] == "b")
        ) else "a"

    return "b" if side.lower() == "b" else "a"


@app.route("/player")
@app.route("/player/<side>")
def player(side=None):
    side = resolve_side(side)
    return show("Player " + side.upper(), state[side], PLAYER_CSS)


@app.route("/score")
@app.route("/score/<side>")
def score(side=None):
    side = resolve_side(side)
    return show("Score " + side.upper(), state["score_" + side], PLAYER_CSS)


@app.route("/song")
def song():
    name, artist, song_type, level, sid = parse_song(state["song"])

    song_type = song_type.upper().strip()

    logo_url = DX_LOGO if song_type == "DX" else STD_LOGO

    body = Markup("""
        <div id="song-card">
            <div id="song-name">{}</div>
            <div id="song-artist">{}</div>

            <div id="song-info">
                <div id="level">{}</div>
                <div id="type">
                    <img src="{}" alt="Song type">
                </div>
            </div>
        </div>
    """).format(name, artist, level, logo_url)

    css = """
    html, body {
        margin: 0;
        padding: 0;
        width: 100vw;
        height: 100vh;
        background: transparent;
        overflow: hidden;
    }

    body {
        font-family: 'Open Sans', 'Segoe UI', Arial, sans-serif;
        font-weight: 800;
        color: white;
    }

    #song-card {
        width: 100%;
        height: 100%;
        display: flex;
        flex-direction: column;
        justify-content: center;
        align-items: flex-start;
        overflow: hidden;
    }

    #song-name {
        font-size: 4vw;
        font-weight: 800;
        line-height: 1.15;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        width: 100%;
    }

    #song-artist {
        font-size: 2.3vw;
        font-weight: 700;
        line-height: 1.2;
        opacity: 0.9;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        width: 100%;
    }

    #song-info {
        display: flex;
        align-items: center;
        gap: 1.2cqw;
        margin-top: 3.5cqw;
    }

    #level {
        display: flex;
        align-items: center;
        justify-content: center;
        background: linear-gradient(135deg, #8749c8, #49257b);
        border: 0.15vw solid #c6a1ff;
        border-radius: 999px;
        padding: 0.15em 0.55em;
        font-size: 2vw;
        font-weight: 800;
        line-height: 1.15;
        box-shadow: 0 0 8px rgba(158, 91, 255, 0.35);
    }

    #type {
        display: flex;
        align-items: center;
        justify-content: center;
    }

    #type img {
        display: block;
        height: 2.5vw;
        width: auto;
        object-fit: contain;
    }
    """

    return show("Song", body, css)


@app.route("/jack")
def jack():
    _, _, _, _, sid = parse_song(state["song"])

    if (
        sid.isalnum()
        and os.path.isfile(os.path.join(JACKETS_DIR, f"{sid}.png"))
    ):
        body = Markup(
            '<img src="/jacket/{}.png" '
            'style="width:100vw;height:100vh;object-fit:contain;">'
        ).format(sid)
    else:
        body = Markup("")

    css = """
    html, body {
        margin: 0;
        padding: 0;
        width: 100vw;
        height: 100vh;
        background: transparent;
        overflow: hidden;
    }

    img {
        display: block;
        width: 100vw;
        height: 100vh;
        object-fit: contain;
    }
    """

    return show("Jacket", body, css)


# ============================================================
# MAIMAI OVERLAY: JACKET FILES
# ============================================================


@app.route("/jacket/<path:filename>")
def jacket(filename):
    return send_from_directory(JACKETS_DIR, filename)


# ============================================================
# LEADERBOARD: STATIC FILES
# ============================================================

@app.route("/styles/<path:filename>")
def serve_style(filename):
    return send_from_directory(STYLE_DIR, filename)


@app.route("/js/<path:filename>")
def serve_js(filename):
    return send_from_directory(JS_DIR, filename)


# ============================================================
# LEADERBOARD: VIEWS (/organizer, /obs, /match)
# ============================================================

@app.route("/organizer")
def organizer():
    return send_from_directory(PUBLIC_DIR, "organizer.html")


# Note: /tournament is used by maimai overlay, so organizer root stays at /organizer
# The old leaderboard had / also serving organizer.html, but we use / for the maimai panel.

@app.route("/obs")
@app.route("/bracket")
def obs_view():
    return send_from_directory(PUBLIC_DIR, "obs.html")


@app.route("/match")
@app.route("/versus")
def match_view():
    return send_from_directory(PUBLIC_DIR, "match.html")


# ============================================================
# MAIMAI OVERLAY: STATIC OVERLAY PAGES
# ============================================================

@app.route("/song")
def song_overlay():
    return send_from_directory(PUBLIC_DIR, "song.html")


@app.route("/jack")
def jack_overlay():
    return send_from_directory(PUBLIC_DIR, "jack.html")


@app.route("/player")
def player_overlay():
    return send_from_directory(PUBLIC_DIR, "player.html")


@app.route("/score")
def score_overlay():
    return send_from_directory(PUBLIC_DIR, "score.html")


@app.route("/tournament")
def tournament_overlay():
    return send_from_directory(PUBLIC_DIR, "tournament.html")


@app.route("/tourament")
def tournament_overlay_typo():
    return redirect("/tournament", code=301)


# ============================================================
# LEADERBOARD: API SSE
# ============================================================

@app.route("/api/events")
def api_events():
    def event_stream():
        q_ = queue.Queue(maxsize=32)
        with lock:
            _sse_clients.add(q_)

        try:
            init_payload = {
                **state,
                "syncStatus": {
                    **_sync_runtime,
                    "mode": state["sync"]["mode"],
                    "sheet_url": state["sync"]["sheet_url"],
                    "spreadsheet_id": state["sync"]["spreadsheet_id"],
                    "gid": state["sync"]["gid"],
                    "poll_interval_ms": state["sync"]["poll_interval_ms"],
                },
            }
            init_frame = f"event: state\ndata: {json.dumps(init_payload)}\n\n"
            yield init_frame.encode("utf-8")

            while True:
                try:
                    msg = q_.get(timeout=20.0)
                except queue.Empty:
                    msg = ": heartbeat\n\n"
                yield msg.encode("utf-8")
        except GeneratorExit:
            pass
        finally:
            with lock:
                _sse_clients.discard(q_)

    resp = app.response_class(event_stream(), mimetype="text/event-stream; charset=utf-8")
    resp.headers["Cache-Control"] = "no-cache, no-transform"
    resp.headers["Connection"] = "keep-alive"
    resp.headers["X-Accel-Buffering"] = "no"
    return resp


# ============================================================
# LEADERBOARD: SYNC CONFIG
# ============================================================

@app.route("/api/sync/config", methods=["POST"])
def api_sync_config():
    data = request.get_json(silent=True) or {}

    with lock:
        sync = deepcopy(state["sync"])
        if "mode" in data:
            if data["mode"] not in ("sheet", "manual"):
                return jsonify(error='mode must be "sheet" or "manual".'), 400
            sync["mode"] = data["mode"]
        if "sheet_url" in data:
            parsed = parse_sheet_url(data["sheet_url"])
            if not parsed:
                return jsonify(error="Invalid Google Sheets URL or Spreadsheet ID."), 400
            sync["sheet_url"] = parsed["normalized_url"]
            sync["spreadsheet_id"] = parsed["spreadsheet_id"]
            sync["gid"] = parsed["gid"]
        if "poll_interval_ms" in data:
            ms = float(data["poll_interval_ms"])
            if ms < 1000 or ms > 30000:
                return jsonify(error="poll_interval_ms must be between 1000 and 30000."), 400
            sync["poll_interval_ms"] = round(ms)

        state["sync"] = sync
        if sync["mode"] == "manual":
            _sync_runtime["status"] = "manual"
            _sync_runtime["lastError"] = None
        save_state()

    mode = state["sync"]["mode"]
    _poller_wake.set()
    if data.get("syncNow") and mode == "sheet":
        result = sync_from_google_sheet(force_broadcast=True)
        return jsonify({**build_public_payload(), "syncResult": result})

    broadcast_state("state")
    return jsonify(build_public_payload())


# ============================================================
# LEADERBOARD: TOURNAMENT UPDATE / RESET
# ============================================================

@app.route("/api/tournament/update", methods=["POST"])
def api_tournament_update():
    data = request.get_json(silent=True) or {}

    with lock:
        nxt = deepcopy(state)

        if "tournament_name" in data:
            name = sanitize_player_name(data["tournament_name"])
            nxt["tournament"]["name"] = name or "SCORE BOARD"
        if "spotlight_match_id" in data:
            if not any(m["id"] == data["spotlight_match_id"] for m in nxt["matches"]):
                return jsonify(error=f'Invalid match ID: {data["spotlight_match_id"]}'), 400
            nxt["tournament"]["spotlight_match_id"] = data["spotlight_match_id"]

        has_edits = any(k in data for k in ("teams", "matches", "player", "score"))
        if has_edits and nxt["sync"]["mode"] == "sheet":
            if data.get("switchToManual"):
                nxt["sync"]["mode"] = "manual"
            else:
                return jsonify(
                    error="Currently syncing live from Google Sheet. Switch to Local Organizer mode to edit cells directly."
                ), 409

        if "player" in data and data["player"] is not None:
            p = data["player"]
            team = next((t for t in nxt["teams"] if t["id"] == p.get("teamId")), None)
            slot = p.get("slot")
            if not team or slot not in (1, 2):
                return jsonify(error="Invalid player slot update."), 400
            team[f"player_{slot}_name"] = sanitize_player_name(p.get("name"))

        if isinstance(data.get("teams"), list):
            for item in data["teams"]:
                team = next((t for t in nxt["teams"] if t["id"] == item.get("id")), None)
                if not team:
                    return jsonify(error=f'Unknown team ID: {item.get("id")}'), 400
                if "player_1_name" in item:
                    team["player_1_name"] = sanitize_player_name(item["player_1_name"])
                if "player_2_name" in item:
                    team["player_2_name"] = sanitize_player_name(item["player_2_name"])

        if "score" in data and data["score"] is not None:
            sc = data["score"]
            match = next((m for m in nxt["matches"] if m["id"] == sc.get("matchId")), None)
            side = sc.get("side")
            if not match or side not in ("a", "b"):
                return jsonify(error="Invalid match score target."), 400
            parsed = parse_score_input(sc.get("value"))
            if not parsed["valid"]:
                return jsonify(error=parsed["error"]), 400
            match[f"score_{side}"] = parsed["value"]
            match[f"owner_{side}_team_id"] = match[f"participant_{side}_id"]
            match[f"stale_{side}"] = False
            match[f"stale_notice_{side}"] = None
            match["updated_at"] = _now_iso()

        if isinstance(data.get("matches"), list):
            for item in data["matches"]:
                match = next((m for m in nxt["matches"] if m["id"] == item.get("id")), None)
                if not match:
                    return jsonify(error=f'Unknown match ID: {item.get("id")}'), 400
                for side in ("a", "b"):
                    k = f"score_{side}"
                    if k in item:
                        parsed = parse_score_input(item[k])
                        if not parsed["valid"]:
                            return jsonify(error=f"{match['label']} Side {side.upper()}: {parsed['error']}"), 400
                        match[k] = parsed["value"]
                        match[f"owner_{side}_team_id"] = match[f"participant_{side}_id"]
                        match[f"stale_{side}"] = False
                        match[f"stale_notice_{side}"] = None
                match["updated_at"] = _now_iso()

        if "songsUpdate" in data and data["songsUpdate"] is not None:
            su = data["songsUpdate"]
            match = next((m for m in nxt["matches"] if m["id"] == su.get("matchId")), None)
            songs = su.get("songs")
            if not match or not isinstance(songs, list) or len(songs) != 3:
                return jsonify(error="songsUpdate requires matchId and exactly 3 songs."), 400
            sum_a, sum_b, has_a, has_b = 0.0, 0.0, False, False
            cleaned = []
            for idx, s in enumerate(songs):
                s = s or {}
                pa = parse_score_input(s.get("score_a"))
                pb = parse_score_input(s.get("score_b"))
                if not pa["valid"]:
                    return jsonify(error=f"Song #{idx + 1} Side A: {pa['error']}"), 400
                if not pb["valid"]:
                    return jsonify(error=f"Song #{idx + 1} Side B: {pb['error']}"), 400
                if pa["value"] is not None:
                    sum_a += pa["value"]
                    has_a = True
                if pb["value"] is not None:
                    sum_b += pb["value"]
                    has_b = True
                cleaned.append({
                    "title": sanitize_player_name(s.get("title")) or f"Song #{idx + 1}",
                    "jacket_url": s["jacket_url"].strip()[:500] if isinstance(s.get("jacket_url"), str) else "",
                    "score_a": pa["value"],
                    "score_b": pb["value"],
                })
            match["songs"] = cleaned
            if su.get("applyTotal") and nxt["sync"]["mode"] == "manual":
                match["score_a"] = (int(sum_a) if sum_a.is_integer() else sum_a) if has_a else None
                match["score_b"] = (int(sum_b) if sum_b.is_integer() else sum_b) if has_b else None
                match["owner_a_team_id"] = match["participant_a_id"]
                match["owner_b_team_id"] = match["participant_b_id"]
                match["stale_a"] = False
                match["stale_b"] = False
                match["stale_notice_a"] = None
                match["stale_notice_b"] = None
            match["updated_at"] = _now_iso()

        if "clearNotice" in data and data["clearNotice"] is not None:
            cn = data["clearNotice"]
            match = next((m for m in nxt["matches"] if m["id"] == cn.get("matchId")), None)
            if match:
                for side in ("a", "b"):
                    if cn.get("side") in (side, "both"):
                        if cn.get("confirmCurrent"):
                            match[f"owner_{side}_team_id"] = match[f"participant_{side}_id"]
                            match[f"stale_{side}"] = False
                        match[f"stale_notice_{side}"] = None

        prev_mode = state["sync"]["mode"]
        recalculated = recalculate_tournament(nxt, clear_stale_scores=nxt["sync"]["mode"] == "manual")
        state.clear()
        state.update(recalculated)
        if state["sync"]["mode"] == "manual":
            _sync_runtime["status"] = "manual"
            _sync_runtime["lastError"] = None
        save_state()

    if prev_mode != state["sync"]["mode"]:
        _poller_wake.set()
    broadcast_state("state")
    return jsonify(build_public_payload())


@app.route("/api/tournament/reset", methods=["POST"])
def api_tournament_reset():
    data = request.get_json(silent=True) or {}

    with lock:
        if state["sync"]["mode"] == "sheet" and not data.get("switchToManual"):
            return jsonify(error="Switch to Local Organizer mode to reset scores locally."), 409

        fresh = create_default_tournament_state()
        fresh["sync"] = {**state["sync"], "mode": "manual"}
        if data.get("keepPlayers"):
            fresh["teams"] = deepcopy(state["teams"])
        recalculated = recalculate_tournament(fresh, clear_stale_scores=True)
        state.clear()
        state.update(recalculated)
        _sync_runtime["status"] = "manual"
        _sync_runtime["lastError"] = None
        save_state()

    _poller_wake.set()
    broadcast_state("state")
    return jsonify(build_public_payload())


# ============================================================
# LEADERBOARD: QUICK SCORE UPDATE (/update?player=(a|b)&score=(int))
# ============================================================

@app.route("/update")
def api_quick_update():
    params = request.args
    player = params.get("player")
    score_raw = params.get("score")

    if player not in ("a", "b"):
        return jsonify(error='player must be "a" or "b".'), 400
    if score_raw is None or score_raw == "":
        return jsonify(error="score is required."), 400

    parsed = parse_score_input(score_raw)
    if not parsed["valid"]:
        return jsonify(error=parsed["error"]), 400

    with lock:
        if state["sync"]["mode"] == "sheet":
            return jsonify(error="Currently syncing live from Google Sheet. Switch to Local Organizer mode to edit scores directly."), 409

        nxt = deepcopy(state)
        match_id = nxt["tournament"].get("spotlight_match_id")
        match = next((m for m in nxt["matches"] if m["id"] == match_id), None)
        if not match:
            return jsonify(error="Spotlight match not found."), 400

        match[f"score_{player}"] = parsed["value"]
        match[f"owner_{player}_team_id"] = match.get(f"participant_{player}_id")
        match[f"stale_{player}"] = False
        match[f"stale_notice_{player}"] = None
        match["updated_at"] = _now_iso()

        prev_mode = state["sync"]["mode"]
        recalculated = recalculate_tournament(nxt, clear_stale_scores=nxt["sync"]["mode"] == "manual")
        state.clear()
        state.update(recalculated)
        if state["sync"]["mode"] == "manual":
            _sync_runtime["status"] = "manual"
            _sync_runtime["lastError"] = None
        save_state()

    if prev_mode != state["sync"]["mode"]:
        _poller_wake.set()
    broadcast_state("state")
    return jsonify(build_public_payload())


# ============================================================
# GOOGLE SHEETS SYNC LOOP
# ============================================================

def sync_from_google_sheet(*, force_broadcast: bool = False) -> dict:
    with lock:
        if state["sync"]["mode"] != "sheet":
            return {"ok": True, "skipped": True}
        export_url = build_csv_export_url(state["sync"]["spreadsheet_id"], state["sync"]["gid"])

    try:
        req = urllib.request.Request(
            export_url,
            headers={"Cache-Control": "no-cache", "Pragma": "no-cache"},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            status_code = getattr(resp, "status", 200)
            if status_code >= 400:
                raise RuntimeError(
                    f"Google Sheet HTTP {status_code}: Make sure the sheet is shared as \"Anyone with the link can view\"."
                )
            csv_text = resp.read().decode("utf-8-sig")

        if re.match(r"^\s*<!doctype html", csv_text, re.I) or re.search(r"<html", csv_text[:200], re.I):
            raise RuntimeError(
                'Google Sheet returned HTML login page instead of CSV. Share sheet as "Anyone with the link can view".'
            )

        extracted = extract_inputs_from_csv(csv_text)

        with lock:
            prev_sig = get_state_signature(state)
            prev_status = _sync_runtime["status"]
            prev_error = _sync_runtime["lastError"]
            prev_warnings = list(_sync_runtime["warnings"])

            next_state = apply_sheet_inputs_to_state(state, extracted)
            next_sig = get_state_signature(next_state)

            now = _now_iso()
            _sync_runtime["status"] = "connected"
            _sync_runtime["lastSyncAt"] = now
            _sync_runtime["lastError"] = None
            _sync_runtime["warnings"] = extracted["warnings"]

            data_changed = prev_sig != next_sig
            if data_changed:
                state.clear()
                state.update(next_state)
                _sync_runtime["lastChangedAt"] = now
                save_state()

            should_broadcast = (
                force_broadcast
                or data_changed
                or prev_status != "connected"
                or prev_error is not None
                or prev_warnings != extracted["warnings"]
            )

        if should_broadcast:
            broadcast_state("state")
        return {"ok": True, "changed": data_changed, "warnings": extracted["warnings"]}

    except urllib.error.HTTPError as err:
        err_msg = f"Google Sheet HTTP {err.code}: Make sure the sheet is shared as \"Anyone with the link can view\"."
    except TimeoutError:
        err_msg = "Google Sheet sync timed out (8s)."
    except Exception as exc:
        err_msg = str(exc) or "Failed to fetch Google Sheet."

    with lock:
        changed = _sync_runtime["status"] != "error" or _sync_runtime["lastError"] != err_msg
        _sync_runtime["status"] = "error"
        _sync_runtime["lastError"] = err_msg
    if force_broadcast or changed:
        broadcast_state("state")
    return {"ok": False, "error": err_msg}


def _poller_loop(stop_event: threading.Event) -> None:
    while not stop_event.is_set():
        with lock:
            mode = state["sync"]["mode"]
            interval_s = max(1.0, min(30.0, float(state["sync"].get("poll_interval_ms", 1500)) / 1000.0))

        if mode == "sheet":
            sync_from_google_sheet()
            _poller_wake.wait(timeout=interval_s)
        else:
            _poller_wake.wait(timeout=1.0)
        _poller_wake.clear()


# ============================================================
# MAIMAI OVERLAY: SONGS LIST API
# ============================================================

@app.route("/api/names")
def api_names():
    return jsonify(read_lines(NAMES_FILE))


@app.route("/api/songs")
def api_songs():
    """Return parsed song list for overlay song selection."""
    songs = []
    for raw in read_lines(SONGS_FILE):
        name, artist, song_type, level, sid = parse_song(raw)
        songs.append({
            "raw": raw,
            "name": name,
            "artist": artist,
            "type": song_type,
            "level": level,
            "sid": sid,
            "jacket": bool(
                sid.isalnum()
                and os.path.isfile(os.path.join(JACKETS_DIR, f"{sid}.png"))
            ),
        })
    return jsonify(songs)


# ============================================================
# PUBLIC PAYLOAD
# ============================================================

def build_public_payload() -> dict:
    with lock:
        return {
            **state,
            "syncStatus": {
                **_sync_runtime,
                "mode": state["sync"]["mode"],
                "sheet_url": state["sync"]["sheet_url"],
                "spreadsheet_id": state["sync"]["spreadsheet_id"],
                "gid": state["sync"]["gid"],
                "poll_interval_ms": state["sync"]["poll_interval_ms"],
            },
        }


# ============================================================
# START SERVER
# ============================================================

if __name__ == "__main__":
    stop_event = threading.Event()
    poller = threading.Thread(target=_poller_loop, args=(stop_event,), daemon=True)
    poller.start()

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False,
        threaded=True,
    )
    stop_event.set()
    _poller_wake.set()
