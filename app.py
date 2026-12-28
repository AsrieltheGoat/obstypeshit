"""
Combined Flask server for maimai DX tournament overlays + tournament bracket/organizer views.

Merges:
  - D:\\obs\\web/app.py (maimai overlay server: /, /api/set, /api/state, /api/reload,
    /player, /score, /song, /jack, /tournament, /jacket/<file>)
  - D:\\obs\\web/leaderboard/start.py (tournament scoreboard: /organizer, /obs, /match,
    /api/state, /api/events SSE, /api/tournament/update,
    /api/tournament/reset, /update)

Single state.json persistence, threading.Lock for all state mutations, SSE for
real-time updates.
"""

import json
import math
import os
import queue
import re
import sqlite3
import threading
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from flask import Flask, jsonify, redirect, render_template_string, request, send_from_directory
from markupsafe import Markup
from werkzeug.serving import is_running_from_reloader
from urllib.parse import quote

# ============================================================
# CONFIGURATION
# ============================================================

BASE = os.path.dirname(os.path.abspath(__file__))

NAMES_FILE = os.path.join(BASE, "names.txt")
SONGS_FILE = os.path.join(BASE, "songs.txt")
SONGS_DIR = Path(BASE) / "songs"
STATE_FILE = os.path.join(BASE, "state.json")
DB_FILE = os.path.join(BASE, "data.db")
JACKETS_DIR = os.path.join(BASE, "jackets")
SERVICE_ACCOUNT_FILE = os.path.join(BASE, "service_account.json")

PUBLIC_DIR = os.path.join(BASE, "public")
STYLE_DIR = os.path.join(PUBLIC_DIR, "styles")
JS_DIR = os.path.join(PUBLIC_DIR, "js")

DX_LOGO = "https://maimaidx-eng.com/maimai-mobile/img/music_dx.png"
STD_LOGO = "https://maimaidx-eng.com/maimai-mobile/img/music_standard.png"

TOURNAMENT_ROUND_MAP = {
    "Round of 16": "round_of_16",
    "Quarterfinal": "quarterfinal",
    "Semifinal": "semifinal",
    "Third place": "third",
    "Final": "final",
}

def stage_label(label, fmt):
    label = {
        "Vòng bảng": "Round of 16",
        "Vòng tứ kết": "Quarterfinal",
        "Vòng bán kết": "Semifinal",
        "Trận chung kết": "Final",
        "Trận tranh hạng ba": "Third place",
    }.get(label, label)
    return "" if label == "Round of 16" and fmt == FORMAT_2V2 else label

# Format constants
FORMAT_1V1 = "1v1"
FORMAT_2V2 = "2v2"

app = Flask(__name__)

# Single global lock for ALL state mutations (both maimai overlay & tournament).
lock = threading.Lock()

# SSE clients for real-time tournament updates.
_sse_clients: set = set()
_poller_wake = threading.Event()

# ============================================================
# TOURNAMENT ENGINE (from leaderboard/lib/engine.py)
# ============================================================

THIRD_PLACE = {"id": "third", "round": "third", "order": 1, "label": "3RD PLACE",
               "sourceA": ("loser", "sf_1"), "sourceB": ("loser", "sf_2")}

MATCH_DEFINITIONS_2V2 = [
    {"id": "qf_1", "round": "quarterfinal", "order": 1, "label": "QF 1", "sourceA": ("team", "team_1"), "sourceB": ("team", "team_2")},
    {"id": "qf_2", "round": "quarterfinal", "order": 2, "label": "QF 2", "sourceA": ("team", "team_3"), "sourceB": ("team", "team_4")},
    {"id": "qf_3", "round": "quarterfinal", "order": 3, "label": "QF 3", "sourceA": ("team", "team_5"), "sourceB": ("team", "team_6")},
    {"id": "qf_4", "round": "quarterfinal", "order": 4, "label": "QF 4", "sourceA": ("team", "team_7"), "sourceB": ("team", "team_8")},
    {"id": "sf_1", "round": "semifinal", "order": 1, "label": "SF 1", "sourceA": ("winner", "qf_1"), "sourceB": ("winner", "qf_2")},
    {"id": "sf_2", "round": "semifinal", "order": 2, "label": "SF 2", "sourceA": ("winner", "qf_3"), "sourceB": ("winner", "qf_4")},
    THIRD_PLACE,
    {"id": "final", "round": "final", "order": 1, "label": "FINAL", "sourceA": ("winner", "sf_1"), "sourceB": ("winner", "sf_2")},
]

MATCH_DEFINITIONS_1V1 = [
    {"id": "r16_1", "round": "round_of_16", "order": 1, "label": "R16 1", "sourceA": ("player", "team_1"), "sourceB": ("player", "team_2")},
    {"id": "r16_2", "round": "round_of_16", "order": 2, "label": "R16 2", "sourceA": ("player", "team_3"), "sourceB": ("player", "team_4")},
    {"id": "r16_3", "round": "round_of_16", "order": 3, "label": "R16 3", "sourceA": ("player", "team_5"), "sourceB": ("player", "team_6")},
    {"id": "r16_4", "round": "round_of_16", "order": 4, "label": "R16 4", "sourceA": ("player", "team_7"), "sourceB": ("player", "team_8")},
    {"id": "r16_5", "round": "round_of_16", "order": 5, "label": "R16 5", "sourceA": ("player", "team_9"), "sourceB": ("player", "team_10")},
    {"id": "r16_6", "round": "round_of_16", "order": 6, "label": "R16 6", "sourceA": ("player", "team_11"), "sourceB": ("player", "team_12")},
    {"id": "r16_7", "round": "round_of_16", "order": 7, "label": "R16 7", "sourceA": ("player", "team_13"), "sourceB": ("player", "team_14")},
    {"id": "r16_8", "round": "round_of_16", "order": 8, "label": "R16 8", "sourceA": ("player", "team_15"), "sourceB": ("player", "team_16")},
    {"id": "qf_1", "round": "quarterfinal", "order": 1, "label": "QF 1", "sourceA": ("winner", "r16_1"), "sourceB": ("winner", "r16_2")},
    {"id": "qf_2", "round": "quarterfinal", "order": 2, "label": "QF 2", "sourceA": ("winner", "r16_3"), "sourceB": ("winner", "r16_4")},
    {"id": "qf_3", "round": "quarterfinal", "order": 3, "label": "QF 3", "sourceA": ("winner", "r16_5"), "sourceB": ("winner", "r16_6")},
    {"id": "qf_4", "round": "quarterfinal", "order": 4, "label": "QF 4", "sourceA": ("winner", "r16_7"), "sourceB": ("winner", "r16_8")},
    {"id": "sf_1", "round": "semifinal", "order": 1, "label": "SF 1", "sourceA": ("winner", "qf_1"), "sourceB": ("winner", "qf_2")},
    {"id": "sf_2", "round": "semifinal", "order": 2, "label": "SF 2", "sourceA": ("winner", "qf_3"), "sourceB": ("winner", "qf_4")},
    THIRD_PLACE,
    {"id": "final", "round": "final", "order": 1, "label": "FINAL", "sourceA": ("winner", "sf_1"), "sourceB": ("winner", "sf_2")},
]

MATCH_DEFINITIONS = MATCH_DEFINITIONS_2V2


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


def create_initial_teams(format: str = "2v2") -> list:
    if format == "1v1":
        # For 1v1, teams are individual players (16 players)
        return [
            {
                "id": f"team_{i}",
                "seed": i,
                "player_1_name": "",
                "player_2_name": "",
                "display_name": f"Player {i} — TBD",
                "short_name": f"P{i}",
            }
            for i in range(1, 17)
        ]
    # 2v2: 8 teams of 2 players each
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


def create_initial_players(format: str = "2v2") -> list:
    """Create initial players list based on format."""
    if format == "1v1":
        # 16 individual players
        return [
            {"id": f"player_{i}", "name": "", "team_id": f"team_{i}"}
            for i in range(1, 17)
        ]
    # 2v2: 8 teams * 2 players = 16 players
    players = []
    for i in range(1, 9):
        players.append({"id": f"player_{i}_1", "name": "", "team_id": f"team_{i}"})
        players.append({"id": f"player_{i}_2", "name": "", "team_id": f"team_{i}"})
    return players


def create_initial_matches(format: str = "2v2") -> list:
    now = _now_iso()
    matches = []
    defs = MATCH_DEFINITIONS_1V1 if format == FORMAT_1V1 else MATCH_DEFINITIONS_2V2
    for d in defs:
        sa_type, sa_val = d["sourceA"]
        sb_type, sb_val = d["sourceB"]
        matches.append({
            "id": d["id"],
            "round": d["round"],
            "order": d["order"],
            "label": d["label"],
            "participant_a_id": sa_val if sa_type in ("team", "player") else None,
            "participant_b_id": sb_val if sb_type in ("team", "player") else None,
            "score_a": None,
            "score_b": None,
            "owner_a_team_id": sa_val if sa_type in ("team", "player") else None,
            "owner_b_team_id": sb_val if sa_type in ("team", "player") else None,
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


def parse_score_input(raw) -> dict:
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

    if not re.fullmatch(r"\d+(\.\d+)?", norm):
        return {"valid": False, "error": f'Invalid score "{s}". Enter a non-negative number.'}

    num = float(norm)
    if not math.isfinite(num) or num < 0:
        return {"valid": False, "error": f'Invalid score "{s}".'}
    val = int(norm) if "." not in norm else (int(num) if num.is_integer() else num)
    return {"valid": True, "value": val}


RESULT_INPUTS = {f"{prefix}{i}" for prefix in ("song", "p1_score", "p2_score") for i in range(1, 4)}


def song_score(raw):
    if raw is None or not str(raw).strip():
        return None
    try:
        value = Decimal(str(raw).strip())
        # SQLite REAL must round-trip cents.
        if value.is_finite() and 0 <= value < 10**12:
            return str(abs(value.quantize(Decimal("0.01"))))
    except InvalidOperation:
        pass
    raise ValueError("Expected a non-negative score with at most 12 integer digits.")


def song_total(songs, key):
    values = [row[key] for row in songs]
    if len(values) == 3 and None not in values:
        return str(sum(Decimal(str(v)) for v in values))


def has_song_scores(match):
    return any(row[key] is not None for row in match["songs"] for key in ("score_a", "score_b"))


def result_fields():
    mid = state.get("selected_match_id", "")
    match = next((m for m in state["matches"] if m["id"] == mid), None)
    songs = match["songs"] if match else []
    fields = {"selected_match_id": mid}
    for i in range(1, 4):
        row = songs[i - 1] if i <= len(songs) else {}
        title = row.get("title")
        fields[f"song{i}"] = None if title == f"Song #{i}" else title or None
        fields[f"p1_score{i}"] = row.get("score_a")
        fields[f"p2_score{i}"] = row.get("score_b")
    fields["p1_score"] = song_total(songs, "score_a")
    fields["p2_score"] = song_total(songs, "score_b")
    return fields


def recalculate_tournament(input_state: dict, *, clear_stale_scores: bool = False) -> dict:
    state = deepcopy(input_state)
    now = _now_iso()

    fmt = state.get("format", state.get("tournament", {}).get("format", FORMAT_2V2))
    defs = MATCH_DEFINITIONS_1V1 if fmt == FORMAT_1V1 else MATCH_DEFINITIONS_2V2
    participant_count = 16 if fmt == FORMAT_1V1 else 8
    winner_key = "winner_player_id" if fmt == FORMAT_1V1 else "winner_team_id"
    champ_key = "champion_player_id" if fmt == FORMAT_1V1 else "champion_team_id"

    team_map = {}
    for i in range(participant_count):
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
    if "third" not in match_map:  # Existing SQLite and JSON brackets.
        match_map["third"] = next(m for m in create_initial_matches(fmt) if m["id"] == "third")
        state["matches"].append(match_map["third"])

    def resolve_source(source):
        kind, ref = source
        if kind in ("team", "player"):
            return ref
        up = match_map.get(ref)
        if not up or up.get("status") != "complete":
            return None
        if kind == "loser":
            return up["participant_b_id"] if up[winner_key] == up["participant_a_id"] else up["participant_a_id"]
        return up.get(winner_key)

    def team_label(tid):
        return team_map[tid]["short_name"] if tid and tid in team_map else "TBD"

    for d in defs:
        m = match_map[d["id"]]
        m["round"] = d["round"]
        m["order"] = d["order"]
        m["label"] = d["label"]

        next_a = resolve_source(d["sourceA"])
        next_b = resolve_source(d["sourceB"])

        songs = m["songs"]
        for row in songs:
            for key in ("score_a", "score_b"):
                row[key] = song_score(row.get(key))
        # Keep historical aggregate-only results until their first breakdown edit.
        has_breakdown = has_song_scores(m)
        if has_breakdown:
            for key in ("score_a", "score_b"):
                m[key] = song_total(songs, key)

        if d["sourceA"][0] in ("winner", "loser"):
            for side, next_id in (("a", next_a), ("b", next_b)):
                score_k = f"score_{side}"
                owner_k = f"owner_{side}_team_id"
                stale_k = f"stale_{side}"
                notice_k = f"stale_notice_{side}"
                score_val = m.get(score_k)
                owner_id = m.get(owner_k)

                has_rows = any(row[score_k] is not None for row in songs)
                if score_val is not None or has_rows:
                    if owner_id and next_id != owner_id:
                        msg = (
                            f"{d['label']} competitor changed ({team_label(owner_id)} → {team_label(next_id)}). "
                            f"Previous score invalidated."
                        )
                        if clear_stale_scores and not has_rows:
                            m[score_k] = None
                            m[owner_k] = next_id
                            m[stale_k] = False
                        else:
                            m[stale_k] = True
                        m[notice_k] = msg
                    elif not next_id:
                        msg = f"{d['label']} competitor {side.upper()} is unresolved; score cannot advance a winner."
                        if clear_stale_scores and not has_rows:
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
            or (not has_breakdown and m["status"] not in ("complete", "tie"))
        ):
            m["status"] = "pending"
            m[winner_key] = None
        else:
            da, db = Decimal(str(m["score_a"])), Decimal(str(m["score_b"]))
            if da == db:
                m["status"] = "tie"
                m[winner_key] = None
            else:
                m["status"] = "complete"
                m[winner_key] = m["participant_a_id"] if da > db else m["participant_b_id"]

    final_match = match_map["final"]
    champ_id = final_match.get(winner_key) if final_match["status"] == "complete" else None
    state["tournament"][champ_key] = champ_id
    if champ_id:
        state["tournament"]["status"] = "complete"
    elif any(has_song_scores(m) or m["score_a"] is not None or m["score_b"] is not None for m in state["matches"]):
        state["tournament"]["status"] = "in_progress"
    else:
        state["tournament"]["status"] = "pending"

    if not sanitize_player_name(state["tournament"].get("name")):
        state["tournament"]["name"] = "SCORE BOARD"
    state["tournament"]["updated_at"] = now
    state["tournament"]["format"] = fmt
    state["tournament_type"] = stage_label(state.get("tournament_type", ""), fmt)
    return state


def create_default_tournament_state() -> dict:
    now = _now_iso()
    default_format = FORMAT_1V1
    state = {
        "format": default_format,
        "tournament": {
            "id": "tourney_1",
            "name": "SCORE BOARD",
            "subtitle": "16-Player 1v1 Single-Elimination Tournament",
            "status": "pending",
            "champion_team_id": None,
            "spotlight_match_id": "qf_1",
            "format": default_format,
            "created_at": now,
            "updated_at": now,
        },
        "teams": create_initial_teams(default_format),
        "matches": create_initial_matches(default_format),
        "version": 0,
    }
    state = recalculate_tournament(state)
    # Add overlay-specific defaults
    state.setdefault("a", "")
    state.setdefault("b", "")
    state.setdefault("song", "")
    state.setdefault("tournament_type", "")
    state.setdefault("score_a", "0.00")
    state.setdefault("score_b", "0.00")
    return state


def get_state_signature(state: dict) -> str:
    return json.dumps({
        "format": state.get("format", FORMAT_2V2),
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
                m["songs"],
            ]
            for m in state["matches"]
        ],
    }, sort_keys=True)


# ============================================================
# STATE LOAD / SAVE
# ============================================================

def read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig") as f:
        return [ln.strip() for ln in f if ln.strip()]


def load_state_from_db(db_path: str = DB_FILE):
    """Load tournament and overlay state from SQLite (data.db), or return None if uninitialized."""
    if not os.path.exists(db_path):
        return None
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if not {"tournament_meta", "teams", "matches"}.issubset(tables):
                return None

            meta = {
                r["key"]: r["value"]
                for r in conn.execute("SELECT key, value FROM tournament_meta").fetchall()
            }
            team_rows = conn.execute(
                "SELECT id, seed, player_1_name, player_2_name, display_name, short_name FROM teams ORDER BY seed ASC"
            ).fetchall()
            match_rows = conn.execute(
                """
                SELECT id, round, match_order, label, participant_a_id, participant_b_id,
                       score_a, score_b, status, winner_team_id, winner_player_id, updated_at
                FROM matches
                ORDER BY match_order ASC
                """
            ).fetchall()
            song_rows = []
            if "match_songs" in tables:
                song_rows = conn.execute(
                    "SELECT match_id, song_index, title, jacket_url, score_a, score_b FROM match_songs ORDER BY match_id, song_index ASC"
                ).fetchall()
            catalog_rows = []
            if "songs" in tables:
                catalog_rows = conn.execute(
                    "SELECT sid, title, artist, type, level, raw FROM songs ORDER BY rowid ASC"
                ).fetchall()
        finally:
            conn.close()

        if not team_rows and not match_rows:
            return None

        songs_by_match = {}
        for sr in song_rows:
            songs_by_match.setdefault(sr["match_id"], []).append(
                {
                    "title": sr["title"] or "",
                    "jacket_url": sr["jacket_url"] or "",
                    "score_a": sr["score_a"],
                    "score_b": sr["score_b"],
                }
            )

        song_catalog = [
            {
                "sid": cr["sid"] or "",
                "title": cr["title"] or "",
                "artist": cr["artist"] or "",
                "type": cr["type"] or "",
                "level": cr["level"] or "",
                "raw": cr["raw"] or "",
            }
            for cr in catalog_rows
        ]

        fmt = meta.get("format") or FORMAT_1V1
        default = create_default_tournament_state()
        default["a"] = meta.get("a", "")
        default["b"] = meta.get("b", "")
        default["song"] = meta.get("song", "")
        default["selected_match_id"] = meta.get("selected_match_id", "")
        default["tournament_type"] = meta.get("tournament_type", "")
        default["format"] = fmt
        default["score_a"] = meta.get("score_a") or "0.00"
        default["score_b"] = meta.get("score_b") or "0.00"
        default["songs"] = song_catalog
        try:
            default["version"] = int(meta.get("version") or 0)
        except (TypeError, ValueError):
            default["version"] = 0

        default["tournament"].update(
            {
                "id": meta.get("id") or default["tournament"]["id"],
                "name": meta.get("name") or default["tournament"]["name"],
                "subtitle": meta.get("subtitle") or default["tournament"]["subtitle"],
                "status": meta.get("status") or "pending",
                "champion_team_id": meta.get("champion_team_id") or None,
                "spotlight_match_id": meta.get("spotlight_match_id") or "qf_1",
                "format": fmt,
                "updated_at": meta.get("updated_at") or _now_iso(),
                "champion_player_id": meta.get("champion_player_id") or None,
            }
        )
        default["teams"] = [
            {
                "id": r["id"],
                "seed": r["seed"],
                "player_1_name": r["player_1_name"] or "",
                "player_2_name": r["player_2_name"] or "",
                "display_name": r["display_name"] or "",
                "short_name": r["short_name"] or "",
            }
            for r in team_rows
        ]
        default["matches"] = [
            {
                "id": r["id"],
                "round": r["round"],
                "order": r["match_order"],
                "label": r["label"],
                "participant_a_id": r["participant_a_id"],
                "participant_b_id": r["participant_b_id"],
                "score_a": r["score_a"],
                "score_b": r["score_b"],
                "owner_a_team_id": meta.get(f"{r['id']}.owner_a", r["participant_a_id"]),
                "owner_b_team_id": meta.get(f"{r['id']}.owner_b", r["participant_b_id"]),
                "stale_a": False,
                "stale_b": False,
                "stale_notice_a": None,
                "stale_notice_b": None,
                "status": r["status"] or "pending",
                "winner_team_id": r["winner_team_id"] or None,
                "winner_player_id": r["winner_player_id"] or None,
                "songs": songs_by_match.get(r["id"]) or [
                    {"title": f"Song #{i}", "jacket_url": "", "score_a": None, "score_b": None}
                    for i in range(1, 4)
                ],
                "updated_at": r["updated_at"] or _now_iso(),
            }
            for r in match_rows
        ]
        return recalculate_tournament(default, clear_stale_scores=False)
    except Exception as exc:
        print(f"[db] warning: failed to load state from {db_path}: {exc}")
        return None


def load_state() -> dict:
    db_state = load_state_from_db()
    if db_state is not None:
        return db_state

    # Start with tournament defaults (includes teams, matches, tournament dict)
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
        for k in ("a", "b", "song", "score_a", "score_b", "version", "selected_match_id", "songs"):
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

        if "format" in disk:
            default["format"] = disk["format"]

        # Tournament sub-structures
        if "teams" in disk and isinstance(disk["teams"], list):
            default["teams"] = disk["teams"]
        if "matches" in disk and isinstance(disk["matches"], list):
            default["matches"] = disk["matches"]

        default = recalculate_tournament(default, clear_stale_scores=False)

    except Exception:
        pass

    return default


state = load_state()


def save_state(*, mirror_only=False):
    # Save all fields at top level (overlay + tournament)
    payload = {
        "a": state.get("a", ""),
        "b": state.get("b", ""),
        "song": state.get("song", ""),
        "selected_match_id": state.get("selected_match_id", ""),
        "tournament_type": state.get("tournament_type", ""),
        "tournament": state.get("tournament", {}),  # Save as dict, not string
        "format": state.get("format", FORMAT_2V2),
        "score_a": state.get("score_a", "0.00"),
        "score_b": state.get("score_b", "0.00"),
        "version": state.get("version", 0),
        "teams": state.get("teams", []),
        "matches": state.get("matches", []),
        "songs": state.get("songs", []),
    }
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    if not mirror_only:
        sync_state_to_db(payload)


def sync_state_to_db(payload: dict, db_path: str = DB_FILE) -> None:
    """Mirror current tournament/overlay state into SQLite (data.db)."""
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tournament_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS teams (
                    id TEXT PRIMARY KEY,
                    seed INTEGER,
                    player_1_name TEXT,
                    player_2_name TEXT,
                    display_name TEXT,
                    short_name TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS matches (
                    id TEXT PRIMARY KEY,
                    round TEXT,
                    match_order INTEGER,
                    label TEXT,
                    participant_a_id TEXT,
                    participant_b_id TEXT,
                    score_a REAL,
                    score_b REAL,
                    status TEXT,
                    winner_team_id TEXT,
                    winner_player_id TEXT,
                    updated_at TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS match_songs (
                    match_id TEXT,
                    song_index INTEGER,
                    title TEXT,
                    jacket_url TEXT,
                    score_a REAL,
                    score_b REAL,
                    PRIMARY KEY (match_id, song_index)
                )
                """
            )

            tourney = payload.get("tournament") or {}
            meta_rows = [
                ("id", str(tourney.get("id") or "")),
                ("name", str(tourney.get("name") or "")),
                ("subtitle", str(tourney.get("subtitle") or "")),
                ("format", str(payload.get("format") or "")),
                ("status", str(tourney.get("status") or "")),
                ("tournament_type", str(payload.get("tournament_type") or "")),
                ("spotlight_match_id", str(tourney.get("spotlight_match_id") or "")),
                ("champion_team_id", str(tourney.get("champion_team_id") or "")),
                ("champion_player_id", str(tourney.get("champion_player_id") or "")),
                ("a", str(payload.get("a") or "")),
                ("b", str(payload.get("b") or "")),
                ("score_a", str(payload.get("score_a") or "0.00")),
                ("score_b", str(payload.get("score_b") or "0.00")),
                ("song", str(payload.get("song") or "")),
                ("selected_match_id", payload.get("selected_match_id", "")),
                ("version", str(payload.get("version") or 0)),
                ("updated_at", str(tourney.get("updated_at") or _now_iso())),
            ]
            for m in payload["matches"]:
                for side in ("a", "b"):
                    if m.get(f"stale_{side}"):
                        meta_rows.append((f"{m['id']}.owner_{side}", m[f"owner_{side}_team_id"]))
            with conn:
                conn.execute("DELETE FROM tournament_meta")
                conn.executemany(
                    "INSERT INTO tournament_meta (key, value) VALUES (?, ?)",
                    meta_rows,
                )

                conn.execute("DELETE FROM teams")
                team_rows = [
                    (
                        t.get("id"),
                        t.get("seed"),
                        t.get("player_1_name", ""),
                        t.get("player_2_name", ""),
                        t.get("display_name", ""),
                        t.get("short_name", ""),
                    )
                    for t in (payload.get("teams") or [])
                ]
                conn.executemany(
                    "INSERT INTO teams (id, seed, player_1_name, player_2_name, display_name, short_name) VALUES (?, ?, ?, ?, ?, ?)",
                    team_rows,
                )

                conn.execute("DELETE FROM matches")
                conn.execute("DELETE FROM match_songs")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS songs (
                        sid TEXT PRIMARY KEY,
                        title TEXT,
                        artist TEXT,
                        type TEXT,
                        level TEXT,
                        raw TEXT
                    )
                    """
                )
                match_rows = []
                song_rows = []
                for m in (payload.get("matches") or []):
                    match_rows.append(
                        (
                            m.get("id"),
                            m.get("round"),
                            m.get("order"),
                            m.get("label"),
                            m.get("participant_a_id"),
                            m.get("participant_b_id"),
                            m.get("score_a"),
                            m.get("score_b"),
                            m.get("status"),
                            m.get("winner_team_id"),
                            m.get("winner_player_id"),
                            m.get("updated_at"),
                        )
                    )
                    for idx, s in enumerate(m.get("songs") or [], start=1):
                        song_rows.append(
                            (
                                m.get("id"),
                                idx,
                                s.get("title", ""),
                                s.get("jacket_url", ""),
                                s.get("score_a"),
                                s.get("score_b"),
                            )
                        )
                conn.executemany(
                    """
                    INSERT INTO matches (
                        id, round, match_order, label, participant_a_id, participant_b_id,
                        score_a, score_b, status, winner_team_id, winner_player_id, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    match_rows,
                )
                conn.executemany(
                    "INSERT INTO match_songs (match_id, song_index, title, jacket_url, score_a, score_b) VALUES (?, ?, ?, ?, ?, ?)",
                    song_rows,
                )
                song_catalog_rows = [
                    (
                        s.get("sid"),
                        s.get("title", ""),
                        s.get("artist", ""),
                        s.get("type", ""),
                        s.get("level", ""),
                        s.get("raw", ""),
                    )
                    for s in (payload.get("songs") or [])
                    if s.get("sid")
                ]
                conn.execute("DELETE FROM songs")
                if song_catalog_rows:
                    conn.executemany(
                        "INSERT INTO songs (sid, title, artist, type, level, raw) VALUES (?, ?, ?, ?, ?, ?)",
                        song_catalog_rows,
                    )
        finally:
            conn.close()
    except Exception as exc:
        print(f"[db] warning: failed to sync state to {db_path}: {exc}")
        raise


if not os.path.exists(DB_FILE):
    sync_state_to_db(state)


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
    payload = build_public_payload()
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


def load_song_library():
    # Pack letters follow bracket order; the local jacket numbers restart in every pack.
    groups = [
        ("1.16", "Round of 16", "r16", 8),
        ("1.8", "Quarterfinal", "qf", 4),
        ("1.4", "Semifinal", "sf", 2),
        ("final", "Final", "final", 1),
        ("tranh-3.4", "Third place", "third", 1),
    ]
    songs, jackets = [], {}
    for folder, stage, prefix, count in groups:
        for n in range(1, count + 1):
            letter = chr(64 + n)
            directory = SONGS_DIR / folder
            pack, label = prefix, stage
            if count > 1:
                directory /= letter if folder == "1.4" else f"Pack {letter}"
                pack, label = f"{prefix}_{n}", f"{stage} · Pack {letter}"
            for path in sorted(directory.glob("songs_*.txt")):
                for line in read_lines(path):
                    parts = line.rsplit(" - ", 5)
                    if len(parts) != 6 or not parts[4].isdigit():
                        continue
                    name, artist, kind, level, index, _ = parts
                    kind = "STD" if kind == "Standard" else kind.upper()
                    sid = f"{prefix}{letter if count > 1 else ''}{index}"
                    raw = " - ".join((name, artist, kind, level, sid))
                    image = directory / "jackets" / f"{index}.png"
                    if image.is_file():
                        jackets[f"{sid}.png"] = image
                    songs.append(dict(raw=raw, title=name, artist=artist, type=kind, level=level,
                                      sid=sid, pack=pack, pack_label=label, stage=stage,
                                      jacket=f"{sid}.png" in jackets))
    if not songs:
        for raw in read_lines(SONGS_FILE):
            name, artist, kind, level, sid = parse_song(raw)
            songs.append(dict(raw=raw, title=name, artist=artist, type=kind, level=level, sid=sid,
                              pack="", stage="", pack_label="", jacket=sid.isalnum() and
                              (Path(JACKETS_DIR) / f"{sid}.png").is_file()))
    return songs, jackets


library, pack_jackets = load_song_library()


def refresh_songs():
    global library, pack_jackets
    library, pack_jackets = load_song_library()
    if library:
        state["songs"] = library
    if pack_jackets:
        # Old numeric jacket IDs identify different songs in every pack.
        by_title = {e["title"]: e for e in library}
        title, _, _, _, sid = parse_song(state.get("song", ""))
        if sid.isdigit() and title in by_title:
            state["song"] = by_title[title]["raw"]
        for match in state["matches"]:
            for row in match["songs"]:
                entry = by_title.get(row["title"])
                if entry and re.fullmatch(r"/jacket/\d+\.png", row.get("jacket_url") or ""):
                    row["jacket_url"] = f"/jacket/{entry['sid']}.png"
    return len(library)


# ============================================================
# MAIMAI OVERLAY: ADMIN PANEL
# ============================================================

PANEL = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OBS Panel</title>

<style>
body {
    font: 14px/1.45 "Segoe UI", system-ui, sans-serif;
    color: #29253a;
    background: #f6f5fa;
    max-width: 1380px;
    margin: 36px auto;
    padding: 0 22px;
}

.panel-grid {
    display: grid;
    grid-template-columns: 1fr 1.48fr 1.1fr;
    background: white;
    border: 1px solid #e1dfeb;
    border-radius: 16px;
    box-shadow: 0 5px 18px #37265b08;
}

.panel-grid > section {
    min-width: 0;
    padding: clamp(16px, 1.7vw, 26px);
}

.panel-grid > section + section { border-left: 1px solid #ebe9f1; }
h2, h3 { margin: 0; letter-spacing: -.025em; }
h2 { font-size: 24px; }
h3 { font-size: 18px; }
header, .bar { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
header { margin-bottom: 18px; }
.bar { margin-bottom: 16px; min-height: 32px; }
.bar button, .tools button { width: auto; margin: 0; }
button.quiet { border-color: transparent; background: transparent; padding: 6px; font-size: 13px; }
button.danger { color: #ae304c; }
button.primary { background: #6b43cb; border-color: #6b43cb; color: white; }
button.primary:hover { background: #5934b5; }
.tools { display: flex; gap: 10px; flex-wrap: wrap; margin: 16px 0; }
.tools .danger { margin-left: auto; }

@media (max-width: 1000px) {
    .panel-grid { grid-template-columns: 1fr; }
    .panel-grid > section + section { border-left: 0; border-top: 1px solid #ebe9f1; }
    body { margin: 16px auto; padding: 0 10px; }
    .tools { gap: 4px; }
}

label {
    display: block;
    font-weight: 600;
    color: #605b71;
    font-size: 13px;
}

select, button, input {
    box-sizing: border-box;
    width: 100%;
    min-width: 0;
    padding: 10px;
    font: inherit;
    color: inherit;
    background: white;
    border: 1px solid #d9d6e4;
    border-radius: 8px;
    margin-top: 5px;
}
button, select { cursor: pointer; }
button { font-weight: 600; color: #554a70; }
button:enabled:hover { background: #f4f0ff; border-color: #c6b5ec; }
:focus-visible { outline: 2px solid #8659dd; outline-offset: 1px; }
:disabled { cursor: default; background: #faf9fc; color: #777387; }
input[type=number] { appearance: textfield; font-variant-numeric: tabular-nums; }
input::-webkit-inner-spin-button { appearance: none; }

#matchups {
    display: grid;
    gap: 3px;
    margin: 4px 0 12px;
}

.matchup-round {
    grid-column: 1 / -1;
    margin: 14px 0 6px;
    color: #736e84;
    font-size: 12px;
    text-transform: uppercase;
    letter-spacing: .06em;
    font-weight: bold;
}

.matchup-pair {
    text-align: left;
    border-color: transparent;
    margin: 0;
    padding: 8px 10px;
    color: #423c54;
    overflow-wrap: anywhere;
}
.matchup-pair::before { content: counter(pair, decimal-leading-zero); color: #837d96; margin-right: 14px; font-size: 12px; }
.matchup-round { counter-reset: pair; }
.matchup-pair { counter-increment: pair; }

.matchup-pair[aria-pressed="true"] {
    background: #f1ebff;
    color: #5935ae;
    border-color: #d9c9fb;
}

#results {
    border: 0;
    padding: 0;
    margin: 20px 0 0;
    min-width: 0;
}

.score-grid {
    display: grid;
    grid-template-columns: minmax(0, 1.85fr) repeat(2, minmax(0, 1fr));
    align-items: center;
    gap: 12px 8px;
    margin-bottom: 10px;
}

.score-grid input, .score-grid select {
    box-sizing: border-box;
    min-width: 0;
    margin: 0;
    height: 46px;
    padding: 6px;
}

.score-grid b, .score-grid strong { font-size: 13px; color: #625b76; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.score-grid input, .score-grid b { text-align: center; }
.song-slot { display: flex; gap: 6px; align-items: center; min-width: 0; }
.song-slot input[type=radio] { width: 17px; height: 17px; flex: none; accent-color: #6b43cb; cursor: pointer; }
.song-slot input:checked + select { border-color: #9878dc; background: #f5f1ff; }
.score-grid input { font-size: 16px; font-weight: 600; }
.score-grid input[readonly] {
    font-weight: 700;
    background: #f2edff;
    border-color: transparent;
    color: #5d37b4;
    font-size: 18px;
}

#matchLabel { color: #635978; }
#liveScores { margin: 18px 0; }
#liveScores .bar { margin-bottom: 2px; }
.row > label { flex: 1; min-width: 0; }
.row select { color: #29253a; font-weight: 400; font-size: 14px; }
.copy-row { margin-top: 20px; padding-top: 16px; border-top: 1px solid #ebe9f1; }
.copy-row button { font-size: 13px; padding: 8px 3px; }
#importRow { margin-top: 12px; }
#importRow button { padding: 7px 4px; font-size: 13px; }
footer { color: #655e77; font-size: 13px; }
footer a { color: #6044a1; }
details { margin-top: 12px; font-size: 14px; }
summary { cursor: pointer; }

.row {
    display: flex;
    gap: 8px;
}

.sc {
    flex: 1;
    min-width: 0;
    gap: 0;
    border-radius: 8px;
    border: 1px solid #d9d6e4;
    overflow: hidden;
}

.sc > * { border: 0; border-radius: 0; margin: 0; padding: 9px 0; }
.sc button { width: 30px; flex-shrink: 0; background: #f8f7fb; }

.sc input {
    text-align: center;
    width: 100%;
    box-sizing: border-box;
}

#msg {
    color: #247552;
    font-weight: 600;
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

<header><h2>OBS Admin Panel</h2><div id="msg" role="status"></div><a href="/edit">Edit tournament data →</a></header>

<div class="panel-grid">
<section aria-label="Matchups">
<div class="bar"><h3>Matchups</h3>
<button class="quiet" type="button" onclick="refreshMatchups(true)">↻ Refresh</button></div>
<label for="tournament_type">Tournament round</label>
<select id="tournament_type" onchange="onTournamentChange()">
<option value="">All rounds</option>
{% for n in tournaments %}
<option value="{{n}}" {{'selected' if n==s.tournament_type}}>{{n}}</option>
{% endfor %}
</select>

<div id="matchups" aria-label="Tournament matchups">
{% for round_label, pairs in matchups %}
<div class="matchup-round">{{round_label}}</div>
{% for pair in pairs %}
<button type="button" class="matchup-pair" data-id="{{pair.id}}" data-a="{{pair.a}}" data-b="{{pair.b}}" onclick="pickMatchup(this)">{{pair.a}}  vs  {{pair.b}}</button>
{% endfor %}
{% endfor %}
</div>

</section>

<section aria-label="Score">
<div class="bar"><h3>Match scores</h3><small>Auto-save</small></div>
<div id="matchLabel" role="status">Select a matchup to enter scores.</div>
<fieldset id="results" aria-label="Match scores" disabled>
<div class="score-grid">
<strong>Song</strong><b id="player1">P1</b><b id="player2">P2</b>
{% for i in range(1, 4) %}
<div class="song-slot">
<input type="radio" name="playing" value="{{i}}" aria-label="Play song {{i}}" title="Set song {{i}} as the current live song">
<select id="song{{i}}" aria-label="Song {{i}}">
<option value="">Song {{i}}</option>
{% for e in songs %}
<option value="{{e.raw}}" data-pack="{{e.pack}}" data-title="{{e.title}}" data-jacket="/jacket/{{e.sid}}.png">{{e.title}}</option>
{% endfor %}
</select>
</div>
{% for p in (1, 2) %}
<input id="p{{p}}_score{{i}}" aria-label="P{{p}} song {{i}}" type="number" inputmode="decimal" min="0" step="0.01" placeholder="—">
{% endfor %}
{% endfor %}
<strong>Total</strong>
{% for p in (1, 2) %}
<input id="p{{p}}_score" aria-label="P{{p}} total" readonly placeholder="—">
{% endfor %}
</div>
<button class="quiet danger" type="button" onclick="resetMatch()">Reset match scores &amp; songs</button>
<div class="copy-row">
<label>Copy a song and its scores to the live controls</label>
<div class="row">
{% for i in range(1, 4) %}
<button type="button" onclick="copyToLive({{i}})">Song {{i}} →</button>
{% endfor %}
</div>
</div>
</fieldset>
</section>

<section aria-label="Live overlay">
<div class="bar"><h3>Live overlay</h3><button class="quiet" onclick="swap()">⇄ Swap A/B</button></div>
<div class="row">
{% for side in ('a','b') %}
<label>Player {{side|upper}}
<select id="{{side}}">
{% for n in names %}
<option value="{{n}}" {{'selected' if n==s[side]}}>{{n}}</option>
{% endfor %}
</select></label>
{% endfor %}
</div>
{% if packs %}
<label for="songPack" style="margin-top:16px">Song pack</label>
<select id="songPack" onchange="filterSongs()">
<option value="auto">Auto · Follow matchup</option>
<option value="">All songs</option>
{% for pack, entry in packs.items() %}
<option value="{{pack}}" data-stage="{{entry.stage}}">{{entry.pack_label}}</option>
{% endfor %}
</select>
{% endif %}
<label for="songbtn" style="margin-top:16px">Current song</label>
{% macro rowinner(e) %}
{% if e.jacket %}<img class="thumb" src="/jacket/{{e.sid}}.png" loading="lazy" alt="">{% else %}<div class="ph">♪</div>{% endif %}
<div class="meta"><div class="t">{{e.title}}</div>{% if e.artist %}<small>{{e.artist}}</small>{% endif %}</div>
{% if e.type %}<span class="badge {{e.type|lower}}">{{e.type}}</span>{% endif %}
{% if e.level %}<span class="lv">{{e.level}}</span>{% endif %}
{% endmacro %}
<div id="songwrap">
<input type="hidden" id="song" value="{{cur.raw if cur else s.song}}">
<button type="button" id="songbtn" onclick="toggleSongs()">
{% if cur %}
{{ rowinner(cur) }}
{% else %}
<div class="ph">♪</div><div class="meta"><div class="t">{{s.song or '— no song —'}}</div></div>
{% endif %}
</button>
<div id="songlist" hidden>
<input type="text" id="songsearch" placeholder="Search songs..." oninput="filterSongs()">
{% for e in songs %}
<div class="song-row {{'sel' if cur and e.raw==cur.raw}}" data-pack="{{e.pack}}" data-v="{{e.raw}}" data-s="{{e.raw|lower}}" onclick="pickSong(this)">
{{ rowinner(e) }}
</div>
{% endfor %}
</div>
</div>

<div id="importRow" hidden>
<label id="importLabel"></label>
<div class="row">
<button type="button" onclick="importLive(false)">← Song only</button>
<button type="button" onclick="importLive(true)">← Song + scores</button>
</div>
</div>
<div id="liveScores">
<div class="bar"><label>Song scores · A / B</label><button class="quiet" onclick="resetScore()">Reset</button></div>
<div class="row">
{% for side in ('a','b') %}
<div class="row sc">
<button aria-label="Decrease {{side|upper}}" onclick="bump('score_{{side}}', -1)">−</button>
<input type="number" aria-label="Live score {{side|upper}}" id="score_{{side}}" min="0" step="0.01" value="{{'%.2f'|format(s['score_' ~ side]|float)}}">
<button aria-label="Increase {{side|upper}}" onclick="bump('score_{{side}}', 1)">+</button>
</div>
{% endfor %}
</div>
</div>
<button class="primary" onclick="update()">Update live overlay</button>
<div class="row"><button class="quiet" onclick="updateScores()">Scores only</button>
<button class="quiet" onclick="clearAll()">Clear overlay</button></div>
</section>
</div>

<footer>
<div class="tools">
<button class="quiet" onclick="reloadLists()">Reload files</button>
<button class="quiet" onclick="importLists()">Import names &amp; songs</button>
<button class="quiet danger" onclick="resetScores()">Reset all scores &amp; songs</button>
</div>
<details><summary>OBS sources</summary>
{% for path in ('/player?a','/player?b','/score?a','/score?b','/song','/tournament','/jack','/obs','/match') %}
<a href="{{path}}" target="_blank">{{path}}</a>&nbsp;
{% endfor %}
</details>
<details>
<summary>Score API endpoints</summary>
<p>GET <a href="/api/state" target="_blank">/api/state</a> · GET <a href="/api/songs" target="_blank">/api/songs</a> · GET /api/events (SSE)</p>
<p>POST /api/set (JSON): select a matchup with <code>selected_match_id</code> and send any of
<code>song1, song2, song3, p1_score1, p1_score2, p1_score3, p2_score1, p2_score2, p2_score3</code>.</p>
<p>Read-only totals: <code>p1_score</code> (A), <code>p2_score</code> (B). Missing scores and incomplete totals are null.
Live gameplay uses <code>song, score_a, score_b</code> separately. POST /api/reset-scores clears scores and song selections for <strong>all matches</strong> and the live overlay.</p>
</details>
</footer>

<script>
const ids = ["a", "b", "song", "tournament_type", "score_a", "score_b"];

let selectedMatchId = {{ s.get('selected_match_id', '')|tojson }};
const results = document.getElementById("results");
const matchLabel = document.getElementById("matchLabel");
const scoreInputs = [...results.querySelectorAll('input[type="number"]')];
const slots = [...results.querySelectorAll('[name="playing"]')];

function selectSlot(slot) {
    const song = document.getElementById("song").value;
    const title = el => document.getElementById(`song${el.value}`).value;
    slot ??= slots.find(el => song && title(el) === song) ||
             slots.find(el => !title(el) && [1, 2].every(p => !document.getElementById(`p${p}_score${el.value}`).value));
    for (const el of slots) el.checked = !!selectedMatchId && el === slot;
    document.getElementById("importRow").hidden = !selectedMatchId || !song;
    document.getElementById("importLabel").textContent = slot
        ? `Import into match · Song ${slot.value}` : "Select a match row to import";
    document.querySelectorAll("#importRow button").forEach(btn => btn.disabled = !slot);
}

async function importLive(withScores) {
    const i = results.querySelector(":checked[type=radio]")?.value;
    const song = document.getElementById("song").value;
    if (!selectedMatchId || results.disabled || !i || !song) return;
    const previous = document.getElementById(`song${i}`).value;
    const data = {selected_match_id: selectedMatchId, [`song${i}`]: song};
    const changedSong = previous !== song;
    const scored = [1, 2].some(p => document.getElementById(`p${p}_score${i}`).value !== "");
    if (withScores) {
        const a = document.getElementById("score_a");
        const b = document.getElementById("score_b");
        if (!a.reportValidity() || !b.reportValidity()) return;
        if (!a.value || !b.value) return say("Enter both live scores first.");
        if ((scored || !a.valueAsNumber || !b.valueAsNumber || (previous && changedSong)) &&
            !confirm(`Save ${a.value} and ${b.value} for Song ${i} of ${matchLabel.textContent}? This replaces the row.`)) return;
        data[`p1_score${i}`] = a.value;
        data[`p2_score${i}`] = b.value;
    } else if (changedSong && (previous || scored) &&
               !confirm(`Change Song ${i} of ${matchLabel.textContent}? Existing scores will be kept.`)) return;
    results.disabled = true;
    try {
        const st = await post("/api/set", data);
        if (st.selected_match_id !== selectedMatchId) return;
        showResults(st);
        selectSlot(slots[i - 1]);
        say(`Imported into Song ${i}`);
    } finally {
        if (data.selected_match_id === selectedMatchId) results.disabled = false;
    }
}

function attachCurrentSong(data) {
    const slot = slots.find(el => el.checked);
    const song = document.getElementById("song").value;
    if (!slot || !song || !selectedMatchId) return;
    const row = document.getElementById(`song${slot.value}`);
    if (row.value || [...row.options].every(option => option.value !== song)) return;
    row.value = song;
    row.title = row.selectedOptions[0].text;
    data[row.id] = song;
    return true;
}

function syncPlayingSong(data) {
    const slot = slots.find(el => el.checked);
    if (!slot) return;
    const song = document.getElementById(`song${slot.value}`).value;
    data.song = song;
    const row = [...document.querySelectorAll(".song-row")].find(el => el.dataset.v === song);
    pickSong(row, song);
}

// A suggested row can already be checked, so use click rather than change.
for (const slot of slots) slot.addEventListener("click", async () => {
    selectSlot(slot);
    const data = {selected_match_id: selectedMatchId};
    attachCurrentSong(data);
    syncPlayingSong(data);
    await post("/api/set", data);
    say(`Song ${slot.value} selected`);
});

function showResults(st) {
    const match = st.matches.find(m => m.id === st.selected_match_id);
    selectedMatchId = st.selected_match_id;
    results.disabled = !match;
    const pair = [...document.querySelectorAll(".matchup-pair")].find(b => b.dataset.id === selectedMatchId);
    document.getElementById("player1").textContent = pair?.dataset.a || "P1";
    document.getElementById("player2").textContent = pair?.dataset.b || "P2";
    matchLabel.textContent = match ? `${match.label} · ${pair?.textContent || st.a + " - " + st.b}` : "Select a matchup to enter scores.";
    for (const input of scoreInputs) input.value = st[input.id] ?? "";
    updateRunningTotals();
    results.querySelectorAll("select").forEach((select, i) => {
        const title = st[select.id];
        const options = [...select.options].filter(o => o.dataset.title === title);
        const option = options.find(o => o.dataset.jacket === match?.songs[i].jacket_url) || options[0];
        if (title && !option) {
            const extra = new Option(title, title);
            extra.dataset.title = title;
            select.add(extra);
        }
        select.value = option?.value || title || "";
        select.title = title || select.options[0].text;
    });
    document.querySelectorAll(".matchup-pair").forEach(b => b.setAttribute("aria-pressed", b === pair));
    selectSlot();
    filterSongs();
}

function updateRunningTotals() {
    for (const p of [1, 2]) {
        const cells = scoreInputs.filter(el => el.id.startsWith(`p${p}_`) && el.value !== "" && el.validity.valid);
        const cents = cells.reduce((sum, el) => sum + Math.round(el.valueAsNumber * 100), 0);
        document.getElementById(`p${p}_score`).value = cells.length ? (cents / 100).toFixed(2) : "";
    }
}
results.addEventListener("input", updateRunningTotals);

results.addEventListener("change", async ({target}) => {
    if (target.type === "radio") return;
    if (!target.reportValidity()) return;
    const value = target.value;
    const data = {selected_match_id: selectedMatchId, [target.id]: value || null};
    const playing = slots.find(el => el.checked);
    if (playing && target.id.endsWith(playing.value)) {
        if (target.tagName === "SELECT" || (value && attachCurrentSong(data))) syncPlayingSong(data);
    }
    const st = await post("/api/set", data);
    if (st.selected_match_id !== selectedMatchId) return;
    if (target.tagName === "SELECT") target.title = st[target.id] || target.options[0].text;
    else if (target.value === value && target !== document.activeElement) target.value = st[target.id] ?? "";
    say("Match saved");
});

async function resetMatch() {
    if (!selectedMatchId || !confirm(`Clear all six scores and three songs for ${matchLabel.textContent}, plus the current live song? Players and other matches will be kept.`)) return;
    const scores = Object.fromEntries(scoreInputs.map(el => [el.id, null]));
    const st = await post("/api/set", {
        selected_match_id: selectedMatchId, ...scores, song1: null, song2: null, song3: null, song: ""
    });
    if (st.selected_match_id !== selectedMatchId) return;
    pickSong(null, "");
    showResults(st);
    say("Match scores and songs reset");
}

function val() {
    const o = {};
    ids.forEach(i => o[i] = document.getElementById(i).value);
    o.selected_match_id = selectedMatchId;
    return o;
}

async function pickMatchup(button) {
    document.getElementById("a").value = button.dataset.a;
    document.getElementById("b").value = button.dataset.b;
    document.getElementById("score_a").value = "0.00";
    document.getElementById("score_b").value = "0.00";
    selectedMatchId = button.dataset.id || "";
    results.disabled = true;
    const st = await post("/api/set", val());
    if (st.selected_match_id === selectedMatchId) showResults(st);
}

function say(t) {
    const m = document.getElementById("msg");
    m.textContent = t;
    setTimeout(() => m.textContent = "", 2000);
}

// Save the last edited cell before switching matches or resetting.
let pending = Promise.resolve();
function post(url, body) {
    const operation = pending.then(() => fetch(url, {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(body || {})
    })).then(async r => {
        const data = await r.json();
        if (!r.ok) throw new Error(data.error || r.statusText);
        return data;
    });
    pending = operation.catch(err => alert("Not saved: " + err.message));
    return operation;
}

async function update() {
    await post("/api/set", val());
    say("Updated");
}

async function updateScores() {
    const scores = Object.fromEntries(["score_a", "score_b"].map(id => [id, document.getElementById(id).value]));
    scores.selected_match_id = selectedMatchId;
    await post("/api/set", scores);
    say("Scores updated");
}

function swap() {
    const a = document.getElementById("a");
    const b = document.getElementById("b");
    [a.value, b.value] = [b.value, a.value];
    deselectMatch();
    update();
}

function deselectMatch() {
    showResults({matches: [], selected_match_id: ""});
}
for (const id of ["a", "b"]) document.getElementById(id).addEventListener("change", deselectMatch);

async function clearAll() {
    if (!confirm("Clear the live players, song, round and live scores? Match results will be kept.")) return;
    await post("/api/set", {
        selected_match_id: "",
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
    if (!confirm("Reset both live song scores? Match results will be kept.")) return;
    document.getElementById("score_a").value = 0;
    document.getElementById("score_b").value = 0;
    update();
}

async function reloadLists() {
    await post("/api/reload");
    location.reload();
}

async function importLists() {
    const r = await post("/api/import", {});
    say(r.ok ? ("Imported: " + (r.imported_names || 0) + " names, " + (r.imported_songs || 0) + " songs") : ("Import failed: " + (r.error || "unknown")));
    if (r.ok) location.reload();
}

async function resetScores() {
    if (!confirm("Clear scores and song selections for EVERY match and the live overlay? Player names and the song catalog will be kept.")) return;
    const r = await post("/api/reset-scores", {});
    say(r.ok ? "All scores and songs reset" : ("Reset failed: " + (r.error || "unknown")));
    if (r.ok) location.reload();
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
    const picker = document.getElementById("songPack");
    let pack = picker?.value || "";
    let stage = "";
    if (pack === "auto") {
        const match = [...picker.options].find(o => o.value && o.value === selectedMatchId);
        pack = match?.value || "";
        stage = pack ? "" : document.getElementById("tournament_type").value;
        picker.options[0].text = "Auto · " + (match?.text || stage || "All songs");
    }
    const allowed = new Set([...(picker?.options || [])]
        .filter(o => !stage || o.dataset.stage === stage).map(o => o.value));
    const visible = el => pack ? el.dataset.pack === pack : !stage || allowed.has(el.dataset.pack);
    results.querySelectorAll("option[data-pack]").forEach(o => o.hidden = !visible(o));
    document.querySelectorAll(".song-row").forEach(r => {
        r.style.display = visible(r) && r.dataset.s.includes(q) ? "" : "none";
    });
}

function copyToLive(i) {
    const song = document.getElementById(`song${i}`).value;
    const row = [...document.querySelectorAll(".song-row")].find(el => el.dataset.v === song);
    if (!row) return say(`Choose song ${i} first`);
    const scores = [1, 2].map(p => document.getElementById(`p${p}_score${i}`));
    if (!scores.every(el => el.reportValidity())) return;
    pickSong(row);
    selectSlot(slots[i - 1]);
    document.getElementById("score_a").value = Number(scores[0].value).toFixed(2);
    document.getElementById("score_b").value = Number(scores[1].value).toFixed(2);
    say(`Song ${i} copied. Click Update live overlay to apply.`);
}

function pickSong(el, song = el.dataset.v) {
    document.getElementById("song").value = song;
    const button = document.getElementById("songbtn");
    if (el) button.innerHTML = el.innerHTML;
    else button.textContent = song || "— no song —";
    document.querySelectorAll(".song-row.sel").forEach(r => r.classList.remove("sel"));
    el?.classList.add("sel");
    document.getElementById("songlist").hidden = true;
    selectSlot(slots.find(slot => slot.checked));
}

document.addEventListener("click", e => {
    if (!document.getElementById("songwrap").contains(e.target))
        document.getElementById("songlist").hidden = true;
});

const roundOptions = {{ all_rounds|tojson }};
let matchupVersion = null;
function renderMatchups(st) {
    const teams = st.teams || [];
    const matches = st.matches || [];
    const ttype = st.tournament_type;
    const rounds = ttype ? roundOptions.filter(([label]) => label === ttype) : roundOptions;
    const byId = {}; teams.forEach(t => { byId[t.id] = t.player_1_name || ""; });
    const collectPairs = (rid) => {
        const pairs = [];
        for (const m of matches) {
            if (m.round !== rid) continue;
            const a = byId[m.participant_a_id] || "";
            const b = byId[m.participant_b_id] || "";
            if (a && b) pairs.push({id: m.id, a, b});
        }
        return pairs;
    };
    const container = document.getElementById("matchups");
    if (!container) return;
    container.replaceChildren();
    let renderedAny = false;
    const renderRounds = (roundList) => {
        for (const [label, rid] of roundList) {
            const pairs = collectPairs(rid);
            if (!pairs.length) continue;
            renderedAny = true;
            const rd = document.createElement("div");
            rd.className = "matchup-round"; rd.textContent = label;
            container.appendChild(rd);
            for (const p of pairs) {
                const btn = document.createElement("button");
                btn.type = "button"; btn.className = "matchup-pair";
                btn.dataset.id = p.id || "";
                btn.setAttribute("aria-pressed", p.id === selectedMatchId);
                btn.dataset.a = p.a; btn.dataset.b = p.b;
                btn.textContent = p.a + " vs " + p.b;
                btn.onclick = () => pickMatchup(btn);
                container.appendChild(btn);
            }
        }
    };
    renderRounds(rounds);
    if (!renderedAny) {
        if (ttype && rounds.length) {
            const rd = document.createElement("div");
            rd.className = "matchup-round";
            rd.textContent = "No ready matchups for " + ttype + " yet";
            container.appendChild(rd);
        } else if (ttype) {
            renderRounds(roundOptions);
        }
    }
}
async function onTournamentChange() {
    deselectMatch();
    const ttype = document.getElementById("tournament_type").value;
    const st = await post("/api/set", { tournament_type: ttype, selected_match_id: "" });
    matchupVersion = st.version;
    renderMatchups(st);
    say("Tournament updated");
}
async function refreshMatchups(force = false) {
    try {
        const st = await (await fetch("/api/state")).json();
        if (st.format !== {{ s.format|tojson }}) { location.reload(); return; }
        if (!force && matchupVersion === null) { matchupVersion = st.version; return; }
        if (!force && st.version == matchupVersion) return;
        matchupVersion = st.version;
        const sel = document.getElementById("tournament_type");
        if (sel && sel.value !== st.tournament_type) {
            sel.value = st.tournament_type;
            filterSongs();
        }
        renderMatchups(st);
        if (force) say("Reloaded from database");
    } catch (e) {}
}
showResults({{ initial_results|tojson }});
setInterval(refreshMatchups, 1000);
</script>

</body>
</html>"""


@app.route("/edit")
def edit():
    with lock:
        snapshot = deepcopy(state)
    snapshot["songs"] = library or snapshot.get("songs", [])
    rounds = list(TOURNAMENT_ROUND_MAP.values())
    snapshot["matches"].sort(key=lambda m: (rounds.index(m["round"]), m["order"]))
    names = {t["id"]: t["player_1_name"] if snapshot["format"] == "1v1" else t["display_name"]
             for t in snapshot["teams"]}
    return render_template_string(EDIT, s=snapshot, names=names)


EDIT = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Edit tournament data</title>
<style>
* { box-sizing: border-box; }
body { margin: auto; max-width: 1320px; padding: 0 20px 40px; background: #f6f5fa; color: #29253a; font: 14px/1.45 "Segoe UI", system-ui, sans-serif; }
header, .bar { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; }
header { position: sticky; top: 0; z-index: 1; padding: 18px 0; background: #f6f5fa; }
h1, h2 { margin: 0; font-size: 21px; letter-spacing: -.02em; }
h2 { font-size: 16px; }
a { color: #6044a1; }
#message { margin-left: auto; color: #5b5076; }
button { padding: 10px 18px; background: #6b43cb; color: white; border: none; border-radius: 8px; font: inherit; font-weight: 600; cursor: pointer; }
button:disabled { background: #dedbe9; color: #655d79; cursor: default; }
main { display: grid; grid-template-columns: 1fr 2.4fr; gap: 16px; align-items: start; }
section { min-width: 0; background: white; border: 1px solid #e1dfeb; border-radius: 12px; overflow: auto; }
.bar { justify-content: space-between; padding: 14px 16px; }
label { font-weight: 600; }
table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; padding: 0; border: 1px solid #ebe9f1; }
th, .name { padding: 9px 12px; }
th { background: #faf9fc; font-size: 13px; color: #625b76; }
input, select { font: inherit; color: inherit; border: 0; padding: 10px; background: transparent; width: 100%; min-width: 0; }
select, #title { width: auto; border: 1px solid #d9d6e4; border-radius: 7px; padding: 7px; max-width: 100%; }
#title { width: 100%; margin-top: 6px; }
input[type=number] { min-width: 92px; font-variant-numeric: tabular-nums; appearance: textfield; }
input:enabled:hover { background: #f6f3ff; }
input.changed { background: #fff4d5; }
input:disabled { background: #f7f7fa; }
:focus-visible { outline: 2px solid #8659dd; outline-offset: -2px; }
.match { background: #f3effc; color: #543699; font-weight: 600; }
.match td { padding: 9px 12px; overflow-wrap: anywhere; }
.match span { float: right; }
.songs { min-width: 460px; table-layout: fixed; }
.songs th:first-child { width: 48px; }
.songs th:nth-last-child(-n+2) { width: 21%; }
small { color: #655d79; font-weight: 400; }
@media(max-width: 850px) { main { grid-template-columns: 1fr; } header { gap: 8px; } body { padding: 0 10px; } }
</style>
</head>
<body>
<form id="sheet" autocomplete="off">
<header>
<a href="/">← Admin</a><h1>Edit tournament data</h1>
<span id="message" role="status">Totals update on save</span>
<button id="save" disabled>Save changes</button>
</header>
<main>
<section>
<div class="bar"><label>Tournament name<input id="title" value="{{s.tournament.name}}" required></label></div>
<div class="bar"><h2>Players</h2><small>{{s.format}} · bracket order</small></div>
<table>
<thead><tr><th>Seed</th><th>Player 1</th>{% if s.format == '2v2' %}<th>Player 2</th>{% endif %}</tr></thead>
<tbody>
{% for team in s.teams %}
<tr data-team="{{team.id}}"><th scope="row">{{team.seed}}</th>
{% for slot in ([1,2] if s.format == '2v2' else [1]) %}
<td><input aria-label="Seed {{team.seed}} player {{slot}}" name="player_{{slot}}_name" value="{{team['player_' ~ slot ~ '_name']}}"></td>
{% endfor %}
</tr>
{% endfor %}
</tbody>
</table>
</section>
<section>
<div class="bar"><h2>Match results</h2>
<select id="round" aria-label="Filter matches">
<option value="">All rounds</option>
{% for rid in s.matches|map(attribute='round')|unique %}
<option value="{{rid}}">{{rid|replace('_',' ')|capitalize}}</option>
{% endfor %}
</select></div>
<datalist id="catalog">{% for song in s.songs %}<option value="{{song.title}}" data-sid="{{song.sid}}">{{song.type}} {{song.level}}</option>{% endfor %}</datalist>
<table class="songs">
<thead><tr><th>#</th><th>Song title</th><th>P1 score</th><th>P2 score</th></tr></thead>
{% for m in s.matches %}
{% set ready = m.participant_a_id and m.participant_b_id %}
<tbody data-match="{{m.id}}" data-round="{{m.round}}">
<tr class="match"><td colspan="4">
<span>{% if m.stale_a or m.stale_b %}Stale scores{% elif ready %}{{m.score_a if m.score_a is not none else '—'}} : {{m.score_b if m.score_b is not none else '—'}}{% else %}Awaiting players{% endif %}</span>
{{m.label}} · {{names.get(m.participant_a_id) or 'TBD'}} vs {{names.get(m.participant_b_id) or 'TBD'}}
</td></tr>
{% for song in m.songs %}
<tr data-jacket="{{song.jacket_url}}">
<th scope="row">{{loop.index}}</th>
<td><input list="catalog" aria-label="{{m.label}} song {{loop.index}}" value="{{song.title if song.title != 'Song #' ~ loop.index else ''}}" placeholder="Choose or type a song"></td>
{% set i = loop.index %}
{% for side in ('a','b') %}
{% set score = song['score_' ~ side] %}
<td><input type="number" min="0" step="0.01" inputmode="decimal" placeholder="—" aria-label="{{m.label}} song {{i}} {{side|upper}}" value="{{score if score is not none else ''}}" {{'disabled' if not ready}}></td>
{% endfor %}
</tr>
{% endfor %}
</tbody>
{% endfor %}
</table>
</section>
</main>
</form>
<script>
const form = document.getElementById("sheet");
const save = document.getElementById("save");
const message = document.getElementById("message");
const round = document.getElementById("round");
round.onchange = () => {
    for (const group of document.querySelectorAll("[data-match]"))
        group.hidden = !!round.value && group.dataset.round !== round.value;
};
form.addEventListener("invalid", () => {
    round.value = "";
    round.onchange();
}, true);
form.oninput = ({target}) => {
    if (target.tagName !== "INPUT") return;
    target.classList.toggle("changed", target.value !== target.defaultValue);
    const count = form.querySelectorAll(".changed").length;
    save.disabled = !count;
    message.textContent = count ? `${count} unsaved` : "Totals update on save";
};
window.onbeforeunload = e => { if (form.querySelector(".changed")) e.preventDefault(); };
form.onsubmit = async e => {
    e.preventDefault();
    if (save.disabled) return;
    const data = {expected_version: {{s.version|tojson}}, teams: [], songsUpdate: []};
    const title = document.getElementById("title");
    if (title.classList.contains("changed")) data.tournament_name = title.value;
    for (const tr of form.querySelectorAll("[data-team]:has(.changed)")) {
        const team = {id: tr.dataset.team};
        for (const el of tr.querySelectorAll(".changed")) team[el.name] = el.value;
        data.teams.push(team);
    }
    for (const group of form.querySelectorAll("[data-match]:has(.changed)")) {
        const songs = [...group.querySelectorAll("[data-jacket]")].map(tr => {
            const [song, a, b] = tr.querySelectorAll("input");
            let jacket = tr.dataset.jacket;
            if (song.value !== song.defaultValue) {
                const entry = [...song.list.options].find(o => o.value === song.value);
                jacket = entry ? `/jacket/${encodeURIComponent(entry.dataset.sid)}.png` : "";
            }
            return {title: song.value, jacket_url: jacket, score_a: a.value, score_b: b.value};
        });
        data.songsUpdate.push({matchId: group.dataset.match, songs});
    }
    if ([...form.querySelectorAll(".changed")].some(el => !el.value.trim() && el.defaultValue)
        && !confirm("Save changes including the cleared cells?")) return;
    save.disabled = true;
    form.querySelector("main").inert = true;
    message.textContent = "Saving…";
    try {
        const res = await fetch("/api/tournament/update", {
            method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)
        });
        const result = await res.json();
        if (!res.ok) throw new Error(result.error);
        window.onbeforeunload = null;
        location.reload();
    } catch (err) {
        message.textContent = "Not saved: " + err.message;
        save.disabled = false;
        form.querySelector("main").inert = false;
    }
};
</script>
</body></html>"""


@app.route("/")
def panel():
    names = current_player_names()
    all_rounds = [(label, rid) for label, rid in TOURNAMENT_ROUND_MAP.items()
                  if stage_label(label, state["format"])]
    ttype = state.get("tournament_type", "")
    target_rid = TOURNAMENT_ROUND_MAP.get(ttype)
    rounds = [(ttype, target_rid)] if target_rid else all_rounds
    player_by_id = {t["id"]: t.get("player_1_name", "") for t in state.get("teams", [])}

    def collect_matchups(round_list):
        out = []
        for label, round_id in round_list:
            pairs = []
            for match in state.get("matches", []):
                if match.get("round") != round_id:
                    continue
                a = player_by_id.get(match.get("participant_a_id"), "")
                b = player_by_id.get(match.get("participant_b_id"), "")
                if a and b:
                    pairs.append({"id": match.get("id", ""), "a": a, "b": b})
            if pairs:
                out.append((label, pairs))
        return out

    matchups = collect_matchups(rounds)

    songs = library
    cur = next((e for e in songs if e["raw"] == state.get("song")), None)
    if not cur and state.get("song"):
        cur = next((e for e in songs if e["title"] == parse_song(state["song"])[0]), None)

    return render_template_string(
        PANEL,
        names=names,
        matchups=matchups,
        songs=songs,
        packs={e["pack"]: e for e in songs if e["pack"]},
        cur=cur,
        tournaments=[label for label, _ in all_rounds],
        all_rounds=all_rounds,
        initial_results={**result_fields(), "matches": [m for m in state["matches"] if m["id"] == state.get("selected_match_id")], "a": state["a"], "b": state["b"]},
        s=state,
    )


# ============================================================
# MAIMAI OVERLAY: API
# ============================================================

@app.route("/api/set", methods=["POST"])
def api_set():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify(error="Expected a JSON object."), 400
    if "p1_score" in data or "p2_score" in data:
        return jsonify(error="Totals are read-only."), 400

    with lock:
        active_match_id = data.get("selected_match_id", state.get("selected_match_id", ""))
        match = next((m for m in state["matches"] if m["id"] == active_match_id), None)
        if active_match_id != "" and not match:
            return jsonify(error="Unknown selected_match_id."), 400
        edits = data.keys() & RESULT_INPUTS
        if edits:
            if not match:
                return jsonify(error="Select a match first."), 400
            if any(key.startswith("p") for key in edits) and not all(
                match[f"participant_{side}_id"] for side in ("a", "b")
            ):
                return jsonify(error="Both competitors must be known before scoring."), 409
            songs = deepcopy(match["songs"])
            for i, row in enumerate(songs, 1):
                name = f"song{i}"
                if name in data:
                    title = "" if data[name] is None else data[name]
                    if not isinstance(title, str):
                        return jsonify(error=f"Invalid {name}."), 400
                    row["title"] = title.strip() or f"Song #{i}"
                    row["jacket_url"] = ""
                    for entry in library or state.get("songs", []):
                        if title in (entry["raw"], entry["title"]):
                            row["title"] = entry["title"]
                            row["jacket_url"] = f"/jacket/{quote(entry['sid'])}.png"
                            break
                for player, side in ((1, "a"), (2, "b")):
                    key = f"p{player}_score{i}"
                    if key in data:
                        try:
                            row[f"score_{side}"] = song_score(data[key])
                        except ValueError as exc:
                            return jsonify(error=f"{key}: {exc}"), 400
            match["songs"] = songs
            if any(key.startswith("p") for key in edits):
                match["score_a"] = match["score_b"] = None
            match["updated_at"] = _now_iso()
            state.update(recalculate_tournament(state))

        for k in ("a", "b", "song", "selected_match_id"):
            if k in data:
                state[k] = str(data[k])

        if "tournament_type" in data or ("tournament" in data and isinstance(data["tournament"], str)):
            label = str(data.get("tournament_type", data.get("tournament", "")))
            state["tournament_type"] = stage_label(label, state["format"])

        # Main gameplay scores are independent of the three-song bracket.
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
        response = jsonify({**state, **result_fields()})

    broadcast_state("state")
    return response


@app.route("/api/reload", methods=["POST"])
def api_reload():
    with lock:
        refresh_songs()
        state["version"] += 1
        save_state()

    broadcast_state("state")
    return jsonify(ok=True)


@app.route("/api/import", methods=["POST"])
def api_import():
    """Reimport names and the linked song library into the database/state."""
    fmt = state.get("format", FORMAT_1V1)
    imported_names = 0
    imported_songs = 0

    with lock:
        # ---- names -> teams ----
        names = read_lines(NAMES_FILE)
        teams = state.get("teams", [])
        if fmt == FORMAT_1V1:
            for i, t in enumerate(teams):
                if i < len(names):
                    t["player_1_name"] = sanitize_player_name(names[i])
                    imported_names += 1 if names[i] else 0
        else:
            for i, t in enumerate(teams):
                if 2 * i < len(names):
                    t["player_1_name"] = sanitize_player_name(names[2 * i])
                    if names[2 * i]:
                        imported_names += 1
                if 2 * i + 1 < len(names):
                    t["player_2_name"] = sanitize_player_name(names[2 * i + 1])
                    if names[2 * i + 1]:
                        imported_names += 1

        # ---- songs -> songs catalog ----
        imported_songs = refresh_songs()

        recalculated = recalculate_tournament(state, clear_stale_scores=False)
        state.clear()
        state.update(recalculated)
        state["version"] += 1
        save_state()

    broadcast_state("state")
    return jsonify(ok=True, imported_names=imported_names, imported_songs=imported_songs)


@app.route("/api/reset-scores", methods=["POST"])
def api_reset_scores():
    """Clear all match and overlay scores and song selections, keeping players and the catalog."""
    with lock:
        nxt = deepcopy(state)
        nxt["song"] = ""
        nxt["score_a"] = "0.00"
        nxt["score_b"] = "0.00"
        winner_key = "winner_player_id" if nxt.get("format", FORMAT_1V1) == FORMAT_1V1 else "winner_team_id"
        for m in nxt.get("matches", []):
            for i, row in enumerate(m["songs"], 1):
                row["title"] = f"Song #{i}"
                row["jacket_url"] = ""
                row["score_a"] = row["score_b"] = None
            m["score_a"] = None
            m["score_b"] = None
            m["owner_a_team_id"] = m.get("participant_a_id")
            m["owner_b_team_id"] = m.get("participant_b_id")
            m["stale_a"] = False
            m["stale_b"] = False
            m["stale_notice_a"] = None
            m["stale_notice_b"] = None
            m["status"] = "pending"
            m[winner_key] = None
            m["updated_at"] = _now_iso()
        recalculated = recalculate_tournament(nxt, clear_stale_scores=True)
        state.clear()
        state.update(recalculated)
        state["version"] += 1
        save_state()

    broadcast_state("state")
    return jsonify(ok=True, version=state["version"])


@app.route("/api/state")
def api_state():
    return jsonify(build_public_payload())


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
    title, _, _, _, sid = parse_song(state["song"])
    if sid.isdigit() and pack_jackets:
        sid = next((e["sid"] for e in library if e["title"] == title), sid)

    if (
        sid.isalnum()
        and (f"{sid}.png" in pack_jackets or os.path.isfile(os.path.join(JACKETS_DIR, f"{sid}.png")))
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
    image = pack_jackets.get(filename)
    if image:
        return send_from_directory(image.parent, image.name)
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
            init_payload = build_public_payload()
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
# LEADERBOARD: TOURNAMENT UPDATE / RESET
# ============================================================

@app.route("/api/tournament/update", methods=["POST"])
def api_tournament_update():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify(error="Expected a JSON object."), 400

    with lock:
        if "expected_version" in data and data["expected_version"] != state["version"]:
            return jsonify(error="Data changed. Reload and review before editing again."), 409
        nxt = deepcopy(state)

        if "tournament_name" in data:
            name = sanitize_player_name(data["tournament_name"])
            nxt["tournament"]["name"] = name or "SCORE BOARD"
        if "spotlight_match_id" in data:
            if not any(m["id"] == data["spotlight_match_id"] for m in nxt["matches"]):
                return jsonify(error=f'Invalid match ID: {data["spotlight_match_id"]}'), 400
            nxt["tournament"]["spotlight_match_id"] = data["spotlight_match_id"]

        if "format" in data:
            new_format = data["format"]
            if new_format not in (FORMAT_1V1, FORMAT_2V2):
                return jsonify(error='format must be "1v1" or "2v2".'), 400
            if new_format != nxt.get("format", FORMAT_2V2):
                nxt["format"] = new_format
                nxt["tournament"]["format"] = new_format
                nxt["tournament"]["subtitle"] = (
                    "16-Player 1v1 Single-Elimination Tournament" if new_format == FORMAT_1V1
                    else "16-Player 2v2 Single-Elimination Tournament"
                )
                nxt["teams"] = create_initial_teams(new_format)
                nxt["matches"] = create_initial_matches(new_format)
                nxt["selected_match_id"] = ""

        if "player" in data and data["player"] is not None:
            p = data["player"]
            team = next((t for t in nxt["teams"] if t["id"] == p.get("teamId")), None)
            slot = p.get("slot")
            if not team or slot not in (1, 2):
                return jsonify(error="Invalid player slot update."), 400
            team[f"player_{slot}_name"] = sanitize_player_name(p.get("name"))

        if isinstance(data.get("teams"), list):
            for item in data["teams"]:
                if not isinstance(item, dict):
                    return jsonify(error="Invalid team update."), 400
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
            if has_song_scores(match):
                return jsonify(error="Edit individual song scores, not calculated totals."), 409
            match["status"] = "pending"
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
                        if has_song_scores(match):
                            return jsonify(error="Edit individual song scores, not calculated totals."), 409
                        parsed = parse_score_input(item[k])
                        if not parsed["valid"]:
                            return jsonify(error=f"{match['label']} Side {side.upper()}: {parsed['error']}"), 400
                        match["status"] = "pending"
                        match[k] = parsed["value"]
                        match[f"owner_{side}_team_id"] = match[f"participant_{side}_id"]
                        match[f"stale_{side}"] = False
                        match[f"stale_notice_{side}"] = None
                match["updated_at"] = _now_iso()

        updates = data.get("songsUpdate")
        if updates is None:
            updates = []
        if not isinstance(updates, list):
            updates = [updates]
        for su in updates:
            if not isinstance(su, dict):
                return jsonify(error="Invalid song update."), 400
            match = next((m for m in nxt["matches"] if m["id"] == su.get("matchId")), None)
            songs = su.get("songs")
            if not match or not isinstance(songs, list) or len(songs) != 3:
                return jsonify(error="songsUpdate requires matchId and exactly 3 songs."), 400
            cleaned = []
            for idx, s in enumerate(songs):
                if not isinstance(s, dict):
                    return jsonify(error=f"Invalid song #{idx + 1}."), 400
                try:
                    a = song_score(s.get("score_a"))
                    b = song_score(s.get("score_b"))
                except ValueError as exc:
                    return jsonify(error=f"Song #{idx + 1}: {exc}"), 400
                cleaned.append({
                    "title": sanitize_player_name(s.get("title")) or f"Song #{idx + 1}",
                    "jacket_url": s["jacket_url"].strip()[:500] if isinstance(s.get("jacket_url"), str) else "",
                    "score_a": a,
                    "score_b": b,
                })
            changed_scores = any(old[key] != new[key] for old, new in zip(match["songs"], cleaned)
                                 for key in ("score_a", "score_b"))
            match["songs"] = cleaned
            if has_song_scores(match) and not (match["participant_a_id"] and match["participant_b_id"]):
                return jsonify(error="Both competitors must be known before scoring."), 409
            if changed_scores:
                match["score_a"] = match["score_b"] = None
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

        recalculated = recalculate_tournament(nxt, clear_stale_scores=True)
        recalculated["version"] = state["version"] + 1
        try:
            sync_state_to_db(recalculated)
        except sqlite3.Error:
            return jsonify(error="Could not write to SQLite. Retry the save."), 503
        state.clear()
        state.update(recalculated)
        save_state(mirror_only=True)

    broadcast_state("state")
    return jsonify(build_public_payload())


@app.route("/api/tournament/reset", methods=["POST"])
def api_tournament_reset():
    data = request.get_json(silent=True) or {}

    with lock:
        fresh = create_default_tournament_state()
        if data.get("keepPlayers"):
            fresh["teams"] = deepcopy(state["teams"])
        recalculated = recalculate_tournament(fresh, clear_stale_scores=True)
        state.clear()
        state.update(recalculated)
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
        nxt = deepcopy(state)
        match_id = nxt["tournament"].get("spotlight_match_id")
        match = next((m for m in nxt["matches"] if m["id"] == match_id), None)
        if not match:
            return jsonify(error="Spotlight match not found."), 400

        if has_song_scores(match):
            return jsonify(error="Edit individual song scores, not calculated totals."), 409
        match["status"] = "pending"
        match[f"score_{player}"] = parsed["value"]
        match[f"owner_{player}_team_id"] = match.get(f"participant_{player}_id")
        match[f"stale_{player}"] = False
        match[f"stale_notice_{player}"] = None
        match["updated_at"] = _now_iso()
        recalculated = recalculate_tournament(nxt, clear_stale_scores=True)
        recalculated["version"] = state["version"] + 1
        state.clear()
        state.update(recalculated)
        save_state()

    broadcast_state("state")
    return jsonify(build_public_payload())


def _overlay_signature(s: dict) -> tuple:
    return (
        s.get("selected_match_id", ""),
        s.get("a", ""),
        s.get("b", ""),
        s.get("song", ""),
        s.get("score_a", "0.00"),
        s.get("score_b", "0.00"),
        s.get("tournament_type", ""),
        get_state_signature(s),
    )


def sync_from_db_if_changed() -> bool:
    """Reload state from data.db if an external process (e.g. sqlite MCP) modified it."""
    with lock:
        db_state = load_state_from_db()
        if db_state is None:
            return False
        if _overlay_signature(db_state) == _overlay_signature(state):
            return False
        db_state["version"] = int(state.get("version", 0)) + 1
        state.clear()
        state.update(db_state)
        save_state(mirror_only=True)
    broadcast_state("state")
    return True


def _poller_loop(stop_event: threading.Event) -> None:
    db_conn = None
    last_data_version = None
    while not stop_event.is_set():
        try:
            if db_conn is None and os.path.exists(DB_FILE):
                db_conn = sqlite3.connect(DB_FILE, timeout=2.0)
            if db_conn is not None:
                dv = db_conn.execute("PRAGMA data_version").fetchone()[0]
                if last_data_version is not None and dv != last_data_version:
                    sync_from_db_if_changed()
                last_data_version = dv
        except Exception:
            if db_conn is not None:
                try:
                    db_conn.close()
                except Exception:
                    pass
                db_conn = None
        _poller_wake.wait(timeout=1.0)
        _poller_wake.clear()
    if db_conn is not None:
        try:
            db_conn.close()
        except Exception:
            pass


# ============================================================
# MAIMAI OVERLAY: SONGS LIST API
# ============================================================

@app.route("/api/names")
def api_names():
    return jsonify(current_player_names())


def current_player_names():
    if state.get("format") == FORMAT_1V1:
        return [t.get("player_1_name", "") for t in state.get("teams", []) if t.get("player_1_name")]
    return [name for t in state.get("teams", []) for name in (t.get("player_1_name", ""), t.get("player_2_name", "")) if name]


@app.route("/api/songs")
def api_songs():
    """Return parsed song list for overlay song selection."""
    return jsonify([{**e, "name": e["title"]} for e in library])


# ============================================================
# PUBLIC PAYLOAD
# ============================================================

def build_public_payload() -> dict:
    with lock:
        return {
            **state,
            **result_fields(),
        }


# ============================================================
# START SERVER
# ============================================================

if __name__ == "__main__":
    stop_event = threading.Event()
    if is_running_from_reloader():
        threading.Thread(target=_poller_loop, args=(stop_event,), daemon=True).start()

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False,
        use_reloader=True,
        threaded=True,
    )
    stop_event.set()
    _poller_wake.set()
