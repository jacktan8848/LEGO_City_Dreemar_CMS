"""
======================================================================
  Dreemar CMS — Flask app (control room for the cyber war game)
======================================================================

  Runs fully air-gapped on the same Windows PC as tlr_gateway.py.

      CMS (this app, port 5000)  --HTTP-->  tlr_gateway.py (port 8080)
                                              --/status poll-->  Unity AR

  Roles: dreemar_admin, teacher, red_team, blue_team, rogue_admin.
  Real-time updates + chat via Flask-SocketIO (threading mode with
  simple-websocket — no eventlet/gevent needed on Windows).

  Run with:
      pip install -r requirements.txt
      python app.py
======================================================================
"""

import json
import os
import secrets
import sys
import threading
import time
from functools import wraps
from pathlib import Path

from flask import (
    Flask, jsonify, redirect, render_template, request, send_file, session, url_for,
)
from flask_bcrypt import check_password_hash
from flask_socketio import SocketIO, join_room

import database as db
import gateway_client as gw
import placement_service as placements

# ─── App setup ───────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent
SECRET_FILE = BASE_DIR / ".secret_key"

app = Flask(__name__)

if not SECRET_FILE.exists():
    SECRET_FILE.write_text(secrets.token_hex(32))
app.config["SECRET_KEY"] = SECRET_FILE.read_text().strip()

socketio = SocketIO(app, async_mode="threading", cors_allowed_origins="*")

STAFF_ROLES = ("dreemar_admin", "teacher", "rogue_admin")
SEVERITIES = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
DIFFICULTY_SEVERITY = {"easy": "MEDIUM", "medium": "HIGH", "hard": "CRITICAL"}

ROLE_HOME = {
    "dreemar_admin": "admin_dashboard",
    "teacher": "teacher_dashboard",
    "red_team": "red_dashboard",
    "blue_team": "blue_dashboard",
    "rogue_admin": "rogue_dashboard",
}

ATTACK_COOLDOWN = 10   # seconds between red team attack actions
PATCH_WINDOW = 30      # seconds attacks are blocked after a patch

# Passive scoring speed: +1 red every N seconds while an attack is
# active and undefended, by session difficulty.
TICK_INTERVALS = {"easy": 10, "medium": 5, "hard": 3}

# Defence effect scaling. security_strength (1 weak / 2 normal / 3 strong)
# scales regular defences; recovery_speed (1 slow / 2 normal / 3 fast)
# scales the recovery actions instead.
STRENGTH_MULT = {1: 0.5, 2: 1.0, 3: 1.5}
RECOVERY_ACTIONS = {"restore_backup", "recover_infra", "emergency_response"}


def _scale_delta(value, mult):
    """Scale a score delta, keeping sign and a minimum magnitude of 1."""
    if not value:
        return 0
    scaled = max(1, round(abs(value) * mult))
    return scaled if value > 0 else -scaled

# ─── Per-session runtime state (not persisted; rebuilt on restart) ───
_runtime = {}
_runtime_lock = threading.Lock()

# Live presence: which users have a connected socket in which session.
_presence = {}        # session_id -> {user_id: open socket count}
_socket_index = {}    # socket sid -> (session_id, user_id)
_presence_lock = threading.Lock()


def rt(session_id):
    with _runtime_lock:
        return _runtime.setdefault(
            session_id,
            {"isolated": False, "patch_until": 0.0, "cooldowns": {},
             "red_won": False, "last_score_tick": 0.0},
        )


# ─── Auth helpers ────────────────────────────────────────────────────
def current_user():
    if "user_id" not in session:
        return None
    return {
        "id": session["user_id"],
        "username": session["username"],
        "role": session["role"],
        "display_name": session["display_name"],
    }


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            if request.path.startswith("/api/"):
                return jsonify(ok=False, error="not logged in"), 401
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper


def role_required(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                if request.path.startswith("/api/"):
                    return jsonify(ok=False, error="not logged in"), 401
                return redirect(url_for("login"))
            if session["role"] not in roles:
                if request.path.startswith("/api/"):
                    return jsonify(ok=False, error="forbidden"), 403
                return redirect(url_for("home"))
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def allowed_channels(role, team):
    if role in STAFF_ROLES:
        return ["global", "red", "blue", "teacher_private"]
    if team == "red":
        return ["global", "red"]
    if team == "blue":
        return ["global", "blue"]
    return ["global"]


# ─── SocketIO emit helpers ───────────────────────────────────────────
def room_for(session_id, channel=None):
    base = f"session_{session_id}"
    if channel in ("red", "blue"):
        return f"{base}_{channel}"
    if channel == "teacher_private":
        return f"{base}_staff"
    return base


def emit_event(session_id, event, data, channel=None):
    socketio.emit(event, data, room=room_for(session_id, channel))


def emit_feed(session_id, text, kind, user=None):
    """One line in every dashboard's live event feed."""
    emit_event(session_id, "event_logged", {
        "text": text, "kind": kind,
        "user": user["display_name"] if user else None,
        "ts": time.strftime("%H:%M:%S"),
    })


def emit_presence(session_id):
    with _presence_lock:
        online = sorted(_presence.get(session_id, {}).keys())
    emit_event(session_id, "presence_update", {"online": online})


def emit_stats(session_id):
    emit_event(session_id, "stats_update", {
        "hints": db.count_events(session_id, "hint"),
        "announcements": db.count_events(session_id, "announcement"),
    })


def emit_scores(session_id):
    state = db.get_state(session_id)
    emit_event(session_id, "score_update", {
        "red_score": state["red_score"],
        "blue_score": state["blue_score"],
        "severity": state["severity"],
        "power_status": state["power_status"],
        "water_status": state["water_status"],
        "active_attack": state["active_attack"],
    })
    return state


# ─── Pages ───────────────────────────────────────────────────────────
@app.route("/")
def home():
    user = current_user()
    if not user:
        return redirect(url_for("login"))
    return redirect(url_for(ROLE_HOME[user["role"]]))


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = db.get_user_by_username(username)
        if row and check_password_hash(row["password_hash"], password):
            session.clear()
            session["user_id"] = row["id"]
            session["username"] = row["username"]
            session["role"] = row["role"]
            session["display_name"] = row["display_name"] or row["username"]
            return redirect(url_for(ROLE_HOME[row["role"]]))
        error = "Invalid username or password"
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


def _dashboard_boot(sess, user, team=None):
    """Common bootstrap payload injected into dashboard pages."""
    if not sess:
        return {"sessionId": None, "user": user, "team": team}
    channels = allowed_channels(user["role"], team)
    chat = db.recent_chat(sess["id"], channels)
    r = rt(sess["id"])
    with _presence_lock:
        online = sorted(_presence.get(sess["id"], {}).keys())
    return {
        "hintsGiven": db.count_events(sess["id"], "hint"),
        "hintBudget": sess["hint_budget"],
        "announcementsMade": db.count_events(sess["id"], "announcement"),
        "patchRemaining": max(0, int(r["patch_until"] - time.time())),
        "onlineUserIds": online,
        "sessionId": sess["id"],
        "sessionName": sess["name"],
        "sessionStatus": sess["status"],
        "difficulty": sess["difficulty"],
        "timeLimitMinutes": sess["time_limit_minutes"],
        "timeRemainingSeconds": sess["time_remaining_seconds"],
        "user": user,
        "team": team,
        "channels": channels,
        "state": dict(db.get_state(sess["id"])),
        "chatHistory": [
            {"channel": c["channel"], "user": c["display_name"] or c["username"],
             "role": c["role"], "message": c["message"], "ts": c["ts"]}
            for c in chat
        ],
    }


@app.route("/teacher")
@role_required("teacher", "dreemar_admin")
def teacher_dashboard():
    user = current_user()
    session_id = request.args.get("session_id", type=int)
    sess = db.get_session(session_id) if session_id else db.latest_open_session()
    participants = db.list_participants(sess["id"]) if sess else []
    events = db.list_events(sess["id"], limit=40) if sess else []
    return render_template(
        "teacher/dashboard.html",
        sess=sess, participants=participants, events=events,
        boot=_dashboard_boot(sess, user),
    )


@app.route("/teacher/sessions")
@role_required("teacher", "dreemar_admin")
def teacher_sessions():
    session_id = request.args.get("session_id", type=int)
    sessions = db.list_sessions()
    selected = db.get_session(session_id) if session_id else None
    participants = db.list_participants(selected["id"]) if selected else []
    assigned_ids = {p["user_id"] for p in participants}
    students = [
        u for u in db.list_users()
        if u["role"] in ("red_team", "blue_team") and u["id"] not in assigned_ids
    ]
    return render_template(
        "teacher/session.html",
        sessions=sessions, selected=selected,
        participants=participants, students=students,
    )


@app.route("/teacher/users")
@role_required("teacher", "dreemar_admin")
def teacher_users():
    return render_template(
        "teacher/users.html",
        users=db.list_users(),
        creatable_roles=(
            db.ROLES if session["role"] == "dreemar_admin"
            else ("red_team", "blue_team", "rogue_admin")
        ),
    )


@app.route("/admin")
@role_required("dreemar_admin")
def admin_dashboard():
    return render_template(
        "admin/dashboard.html",
        users=db.list_users(),
        sessions=db.list_sessions(),
        creatable_roles=db.ROLES,
    )


# ─── Unity L5 placement files (upload-side management; CMS-044/062) ──
@app.route("/teacher/placements")
@role_required("teacher", "dreemar_admin")
def teacher_placements():
    return render_template(
        "teacher/placements.html",
        files=db.list_placement_files(),
        active=db.get_active_placement_file(),
        point_ids=db.PLACEMENT_POINT_IDS,
        max_mb=placements.MAX_UPLOAD_BYTES // (1024 * 1024),
    )


@app.route("/api/placements/upload", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_placement_upload():
    user = current_user()
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return jsonify(ok=False, error="no file selected"), 400
    if not upload.filename.lower().endswith(".json"):
        return jsonify(ok=False, error="only .json placement files are accepted"), 400

    raw = upload.read()
    try:
        row = placements.save_upload(upload.filename, raw, user)
    except placements.PlacementValidationError as exc:
        db.write_audit(user["id"], user["display_name"], "placement_upload_rejected",
                       detail={"filename": upload.filename, "reason": str(exc)})
        return jsonify(ok=False, error=str(exc)), 400
    except FileExistsError as exc:
        existing = exc.args[0]
        msg = (f"identical file already uploaded (id #{existing['id']}, "
               f"{existing['original_filename']})")
        return jsonify(ok=False, error=msg), 409

    db.write_audit(user["id"], user["display_name"], "placement_uploaded",
                   entity_type="placement_file", entity_id=row["id"],
                   detail={"filename": row["original_filename"],
                           "points": row["point_ids"], "revision": row["revision"]})
    return jsonify(ok=True, id=row["id"], point_count=row["point_count"],
                   point_ids=row["point_ids"])


@app.route("/api/placements/merge", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_placement_merge():
    """Merge several single placement files into one downloadable collection."""
    user = current_user()
    uploads = request.files.getlist("files")
    uploads = [u for u in uploads if u and u.filename]
    if not uploads:
        return jsonify(ok=False, error="no files selected"), 400

    for upload in uploads:
        if not upload.filename.lower().endswith(".json"):
            return jsonify(
                ok=False,
                error=f"only .json placement files are accepted ({upload.filename})",
            ), 400

    named_files = [(upload.filename, upload.read()) for upload in uploads]
    try:
        result = placements.merge_uploads(named_files, user)
    except placements.PlacementValidationError as exc:
        db.write_audit(user["id"], user["display_name"], "placement_merge_rejected",
                       detail={"reason": str(exc),
                               "files": [name for name, _ in named_files]})
        return jsonify(ok=False, error=str(exc)), 400
    except placements.PlacementMergeError as exc:
        db.write_audit(user["id"], user["display_name"], "placement_merge_rejected",
                       detail={"reason": str(exc),
                               "files": [name for name, _ in named_files]})
        return jsonify(ok=False, error=str(exc)), 400
    except FileExistsError as exc:
        existing = exc.args[0]
        msg = (f"identical merged collection already exists (id #{existing['id']}, "
               f"{existing['original_filename']})")
        return jsonify(ok=False, error=msg), 409

    row = result["row"]
    db.write_audit(user["id"], user["display_name"], "placement_merged",
                   entity_type="placement_file", entity_id=row["id"],
                   detail={"filename": row["original_filename"],
                           "source_files": [f["filename"] for f in result["files"]],
                           "input_count": result["file_count"],
                           "points": result["point_ids"],
                           "revision": result["revision"],
                           "conflicts": result["conflicts"]})
    return jsonify(ok=True, id=row["id"], file_count=result["file_count"],
                   point_count=result["point_count"], point_ids=result["point_ids"],
                   revision=result["revision"], conflict_count=len(result["conflicts"]),
                   conflicts=result["conflicts"],
                   download_url=url_for("api_placement_download", file_id=row["id"]))


@app.route("/api/placements/<int:file_id>/activate", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_placement_activate(file_id):
    user = current_user()
    row = db.get_placement_file(file_id)
    if not row:
        return jsonify(ok=False, error="placement file not found"), 404
    db.set_active_placement(file_id)
    db.write_audit(user["id"], user["display_name"], "placement_activated",
                   entity_type="placement_file", entity_id=file_id,
                   detail={"filename": row["original_filename"],
                           "points": row["point_ids"]})
    return jsonify(ok=True)


@app.route("/api/placements/<int:file_id>/delete", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_placement_delete(file_id):
    user = current_user()
    row = db.get_placement_file(file_id)
    if not row:
        return jsonify(ok=False, error="placement file not found"), 404
    placements.delete_file(row["stored_filename"])
    db.delete_placement_file(file_id)
    db.write_audit(user["id"], user["display_name"], "placement_deleted",
                   entity_type="placement_file", entity_id=file_id,
                   detail={"filename": row["original_filename"],
                           "was_active": bool(row["is_active"])})
    return jsonify(ok=True)


@app.route("/api/placements/<int:file_id>/download")
@role_required("teacher", "dreemar_admin")
def api_placement_download(file_id):
    """Staff retrieval of a stored upload (not the iPad pull API)."""
    row = db.get_placement_file(file_id)
    if not row:
        return jsonify(ok=False, error="placement file not found"), 404
    target = placements.stored_path(row["stored_filename"])
    if not target.exists():
        return jsonify(ok=False, error="stored file missing on disk"), 410
    return send_file(
        target, as_attachment=True, download_name=row["original_filename"]
    )


@app.route("/red")
@role_required("red_team")
def red_dashboard():
    user = current_user()
    sess = db.find_user_session(user["id"])
    team = sess["team"] if sess else None
    return render_template(
        "red_team/dashboard.html",
        sess=sess, boot=_dashboard_boot(sess, user, team),
        tools=allowed_tools(RED_TOOL_BUTTONS, sess) if sess else [],
    )


@app.route("/blue")
@role_required("blue_team")
def blue_dashboard():
    user = current_user()
    sess = db.find_user_session(user["id"])
    team = sess["team"] if sess else None
    return render_template(
        "blue_team/dashboard.html",
        sess=sess, boot=_dashboard_boot(sess, user, team),
        tools=allowed_tools(BLUE_TOOL_BUTTONS, sess) if sess else [],
    )


@app.route("/rogue")
@role_required("rogue_admin")
def rogue_dashboard():
    user = current_user()
    sess = db.latest_open_session()
    return render_template(
        "rogue_admin/dashboard.html",
        sess=sess, boot=_dashboard_boot(sess, user),
    )


def build_ari_analysis(sess, state, events, breakdown, stats, blocked):
    """Rule-based post-battle commentary — no internet or AI model needed."""
    from datetime import datetime as dt

    def parse_ts(ts):
        return dt.strptime(str(ts).split(".")[0], "%Y-%m-%d %H:%M:%S")

    insights, suggestions = [], []

    if state["red_score"] >= 100:
        insights.append("Red Team achieved a full breach — the city's infrastructure "
                        "was compromised before the defence could contain it.")
    elif sess["status"] == "ended":
        insights.append(f"Blue Team held the line: Red's breach stalled at "
                        f"{state['red_score']}/100 while Blue built "
                        f"{state['blue_score']}/100 defence.")

    if stats["attacks"] or stats["defences"]:
        ratio = ("an aggressive battle" if stats["attacks"] > stats["defences"] * 1.5
                 else "a defence-heavy battle" if stats["defences"] > stats["attacks"] * 1.5
                 else "an evenly matched battle")
        insights.append(f"{stats['attacks']} attacks landed against "
                        f"{stats['defences']} defences deployed — {ratio}.")

    # Blue reaction time: gap between each attack and the next defence
    gaps, pending = [], None
    for e in events:
        if e["event_type"] == "attack" and pending is None:
            pending = parse_ts(e["ts"])
        elif e["event_type"] == "defence" and pending is not None:
            gaps.append((parse_ts(e["ts"]) - pending).total_seconds())
            pending = None
    if gaps:
        avg = sum(gaps) / len(gaps)
        insights.append(f"Blue's average reaction time to an attack was {avg:.0f} seconds.")
        if avg > 45:
            suggestions.append("Blue Team: practise faster incident response — attacks "
                               "ran undefended for long stretches.")

    red_actions = {e["action"] for e in events if e["event_type"] == "attack"}
    if 0 < len(red_actions) <= 2 and stats["attacks"] >= 3:
        suggestions.append("Red Team: diversify attack methods — most attacks used "
                           "the same one or two tools.")

    for team, label in (("red", "Red"), ("blue", "Blue")):
        members = [b for b in breakdown if b["team"] == team]
        if members:
            top = max(members, key=lambda b: b["total_actions"])
            if top["total_actions"]:
                insights.append(f"Most active on {label} Team: "
                                f"{top['display_name'] or top['username']} "
                                f"({top['total_actions']} actions).")
            idle = [b for b in members if not b["total_actions"]]
            if idle:
                suggestions.append(f"{label} Team: get everyone hands-on — "
                                   f"{len(idle)} member(s) took no actions.")

    if blocked["total"]:
        insights.append(f"Patch Vulnerability stopped {blocked['total']} Red attack(s) — "
                        "well-timed patching paid off.")
    elif stats["defences"]:
        suggestions.append("Blue Team: nobody used Patch Vulnerability to block "
                           "incoming attacks — try pre-emptive patching next time.")

    if stats["hints"] >= 4:
        suggestions.append("The teams needed frequent hints — consider an easier "
                           "difficulty or fewer tools next session.")
    elif stats["hints"] == 0 and sess["status"] == "ended":
        insights.append("No hints were needed — the teams worked independently.")

    chat_total = sum(stats["chat"].values())
    if chat_total < 5:
        suggestions.append("Encourage team communication — the chat channels were "
                           "barely used, and coordination is half the exercise.")

    return {"insights": insights, "suggestions": suggestions}


@app.route("/report/<int:session_id>")
@login_required
def report(session_id):
    sess = db.get_session(session_id)
    if not sess:
        return redirect(url_for("home"))
    # Staff see any report; students only sessions they took part in
    if session["role"] not in STAFF_ROLES and not db.get_participant(session_id, session["user_id"]):
        return redirect(url_for("home"))
    state = db.get_state(session_id)
    events = db.list_events(session_id)
    participants = db.list_participants(session_id)

    if state["red_score"] >= 100:
        winner = "RED TEAM"
    elif sess["status"] == "ended":
        winner = "BLUE TEAM"
    else:
        winner = "IN PROGRESS"

    stats = {
        "attacks": db.count_events(session_id, "attack"),
        "defences": db.count_events(session_id, "defence"),
        "hints": db.count_events(session_id, "hint"),
        "announcements": db.count_events(session_id, "announcement"),
        "chat": db.chat_counts_by_channel(session_id),
    }
    breakdown = db.student_breakdown(session_id)
    hint_counts = db.hint_counts_by_team(session_id)
    blocked = db.blocked_stats(session_id)
    ari = build_ari_analysis(sess, state, events, breakdown, stats, blocked)
    duration = None
    if sess["started_at"]:
        row = db.query(
            """SELECT CAST((julianday(COALESCE(ended_at, CURRENT_TIMESTAMP))
                          - julianday(started_at)) * 24 * 60 AS INTEGER) AS mins
               FROM sessions WHERE id = ?""",
            (session_id,), one=True,
        )
        duration = row["mins"]
    return render_template(
        "teacher/report.html",
        sess=sess, state=state, events=events, participants=participants,
        winner=winner, stats=stats, duration=duration,
        breakdown=breakdown, hint_counts=hint_counts, blocked=blocked, ari=ari,
        can_edit_notes=session["role"] in ("teacher", "dreemar_admin"),
    )


# ─── API: users ──────────────────────────────────────────────────────
@app.route("/api/users", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_create_user():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    role = data.get("role") or ""
    display_name = (data.get("display_name") or "").strip() or None

    if not username or not password:
        return jsonify(ok=False, error="username and password are required")
    if len(password) < 4:
        return jsonify(ok=False, error="password must be at least 4 characters")
    if role not in db.ROLES:
        return jsonify(ok=False, error="invalid role")
    if session["role"] == "teacher" and role in ("teacher", "dreemar_admin"):
        return jsonify(ok=False, error="teachers can only create student and rogue accounts")
    if db.get_user_by_username(username):
        return jsonify(ok=False, error="username already taken")

    user_id = db.create_user(username, password, role, display_name)
    return jsonify(ok=True, user_id=user_id)


@app.route("/api/users/<int:user_id>/password", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_reset_password(user_id):
    target = db.get_user(user_id)
    if not target:
        return jsonify(ok=False, error="user not found")
    if (session["role"] == "teacher" and target["id"] != session["user_id"]
            and target["role"] in ("teacher", "dreemar_admin")):
        return jsonify(ok=False, error="teachers can only reset student and rogue passwords")
    data = request.get_json(silent=True) or {}
    password = data.get("password") or ""
    if len(password) < 4:
        return jsonify(ok=False, error="password must be at least 4 characters")
    db.set_password(user_id, password)
    return jsonify(ok=True)


@app.route("/api/me/password", methods=["POST"])
@login_required
def api_change_own_password():
    data = request.get_json(silent=True) or {}
    current = data.get("current") or ""
    new = data.get("new") or ""
    row = db.get_user(session["user_id"])
    if not row or not check_password_hash(row["password_hash"], current):
        return jsonify(ok=False, error="current password is incorrect")
    if len(new) < 4:
        return jsonify(ok=False, error="new password must be at least 4 characters")
    db.set_password(session["user_id"], new)
    return jsonify(ok=True)


@app.route("/account")
@login_required
def account():
    return render_template("account.html")


@app.route("/api/users/<int:user_id>/delete", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_delete_user(user_id):
    target = db.get_user(user_id)
    if not target:
        return jsonify(ok=False, error="user not found")
    if target["username"] == "ari":
        return jsonify(ok=False, error="ARI is a system account and cannot be deleted")
    if target["id"] == session["user_id"]:
        return jsonify(ok=False, error="you cannot delete your own account")
    if target["role"] == "dreemar_admin" and session["role"] != "dreemar_admin":
        return jsonify(ok=False, error="only a Dreemar Admin can delete admin accounts")
    db.delete_user(user_id)
    return jsonify(ok=True)


# ─── API: sessions ───────────────────────────────────────────────────
@app.route("/api/sessions", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_create_session():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    difficulty = data.get("difficulty", "medium")
    if not name:
        return jsonify(ok=False, error="session name is required")
    if difficulty not in ("easy", "medium", "hard"):
        return jsonify(ok=False, error="invalid difficulty")

    time_limit = data.get("time_limit_minutes")
    if time_limit in (None, ""):
        time_limit = None
    else:
        try:
            time_limit = int(time_limit)
        except (TypeError, ValueError):
            return jsonify(ok=False, error="time limit must be a number of minutes")
        if not 1 <= time_limit <= 600:
            return jsonify(ok=False, error="time limit must be between 1 and 600 minutes")

    try:
        max_targets = int(data.get("max_simultaneous_targets", 3))
        tools = int(data.get("tools_per_team", 11))
        security = int(data.get("security_strength", 2))
        recovery = int(data.get("recovery_speed", 2))
        ari_level = int(data.get("ari_level", 1))
    except (TypeError, ValueError):
        return jsonify(ok=False, error="scenario parameters must be numbers")
    if not 0 <= ari_level <= 2:
        return jsonify(ok=False, error="ARI level must be 0 (off), 1 (advise) or 2 (assist)")
    if not 1 <= max_targets <= 3:
        return jsonify(ok=False, error="max simultaneous targets must be 1-3")
    if not 3 <= tools <= 11:
        return jsonify(ok=False, error="tools per team must be 3-11")
    if not (1 <= security <= 3 and 1 <= recovery <= 3):
        return jsonify(ok=False, error="security strength and recovery speed must be 1-3")

    hint_budget = data.get("hint_budget")
    if hint_budget in (None, ""):
        hint_budget = None
    else:
        try:
            hint_budget = int(hint_budget)
        except (TypeError, ValueError):
            return jsonify(ok=False, error="hint budget must be a number")
        if not 1 <= hint_budget <= 50:
            return jsonify(ok=False, error="hint budget must be 1-50 (or blank for unlimited)")

    session_id = db.create_session(name, session["user_id"], difficulty, time_limit,
                                   max_targets, tools, security, recovery, hint_budget)
    db.update_session_params(session_id, ari_level=ari_level)
    return jsonify(ok=True, session_id=session_id)


def end_session(session_id, user=None):
    """Finalise a session — used by the End button and the countdown timer."""
    db.set_session_status(session_id, "ended")
    gw.fire_clear()
    state = db.get_state(session_id)
    winner = "red_win" if state["red_score"] >= 100 else "blue_win"
    db.log_event(session_id, user["id"] if user else None, "clear", "session_ended",
                 json.dumps({"winner": winner, "by": "trainer" if user else "timer"}))
    emit_feed(session_id,
              "Session ended by trainer" if user else "TIME EXPIRED — session ended",
              "system", user)
    emit_event(session_id, "session_status", {"status": "ended", "stage": winner})
    emit_event(session_id, "session_ended", {
        "winner": winner, "report_url": f"/report/{session_id}",
    })
    return winner


@app.route("/api/sessions/<int:session_id>/status", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_session_status(session_id):
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    sess = db.get_session(session_id)
    if not sess:
        return jsonify(ok=False, error="session not found")
    if status not in ("active", "paused", "ended"):
        return jsonify(ok=False, error="invalid status")

    user = current_user()

    if status == "ended":
        end_session(session_id, user)
        return jsonify(ok=True)

    db.set_session_status(session_id, status)

    # First activation of a timed session arms the countdown; pause/resume
    # keeps whatever is left (the ticker only counts down while active).
    if (status == "active" and sess["time_limit_minutes"]
            and sess["time_remaining_seconds"] is None):
        remaining = sess["time_limit_minutes"] * 60
        db.set_time_remaining(session_id, remaining)
        emit_event(session_id, "timer_update", {"remaining_seconds": remaining})

    db.log_event(session_id, user["id"], "severity_change", f"session_{status}")
    emit_feed(session_id, f"Session {status}", "system", user)
    emit_event(session_id, "session_status", {"status": status, "stage": status})
    return jsonify(ok=True)


def emit_params(session_id):
    sess = db.get_session(session_id)
    emit_event(session_id, "params_changed", {
        "difficulty": sess["difficulty"],
        "max_simultaneous_targets": sess["max_simultaneous_targets"],
        "tools_per_team": sess["tools_per_team"],
        "security_strength": sess["security_strength"],
        "recovery_speed": sess["recovery_speed"],
        "hint_budget": sess["hint_budget"],
    })


@app.route("/api/sessions/<int:session_id>/params", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_session_params(session_id):
    """Adjust scenario parameters — allowed mid-battle."""
    if not db.get_session(session_id):
        return jsonify(ok=False, error="session not found")
    data = request.get_json(silent=True) or {}
    updates = {}
    try:
        if "difficulty" in data:
            if data["difficulty"] not in ("easy", "medium", "hard"):
                return jsonify(ok=False, error="invalid difficulty")
            updates["difficulty"] = data["difficulty"]
        for key, lo, hi in (("max_simultaneous_targets", 1, 3),
                            ("tools_per_team", 3, 11),
                            ("security_strength", 1, 3),
                            ("recovery_speed", 1, 3),
                            ("ari_level", 0, 2)):
            if key in data:
                v = int(data[key])
                if not lo <= v <= hi:
                    return jsonify(ok=False, error=f"{key.replace('_', ' ')} must be {lo}-{hi}")
                updates[key] = v
        if "hint_budget" in data:
            v = data["hint_budget"]
            if v in (None, ""):
                updates["hint_budget"] = None
            else:
                v = int(v)
                if not 1 <= v <= 50:
                    return jsonify(ok=False, error="hint budget must be 1-50 (or blank)")
                updates["hint_budget"] = v
    except (TypeError, ValueError):
        return jsonify(ok=False, error="parameters must be numbers")
    if not updates:
        return jsonify(ok=False, error="nothing to update")

    db.update_session_params(session_id, **updates)
    user = current_user()
    db.log_event(session_id, user["id"], "severity_change", "params_changed",
                 json.dumps(updates))
    emit_feed(session_id,
              "Scenario parameters updated: "
              + ", ".join(f"{k.replace('_', ' ')} → {v if v is not None else 'unlimited'}"
                          for k, v in updates.items()),
              "system", user)
    emit_params(session_id)
    return jsonify(ok=True)


@app.route("/api/sessions/<int:session_id>/difficulty", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_session_difficulty(session_id):
    data = request.get_json(silent=True) or {}
    difficulty = data.get("difficulty")
    if difficulty not in ("easy", "medium", "hard"):
        return jsonify(ok=False, error="invalid difficulty")
    db.set_difficulty(session_id, difficulty)
    user = current_user()
    db.log_event(session_id, user["id"], "severity_change", f"difficulty_{difficulty}")
    emit_feed(session_id, f"Difficulty set to {difficulty.upper()}", "system", user)
    return jsonify(ok=True)


@app.route("/api/sessions/<int:session_id>/assign", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_assign(session_id):
    data = request.get_json(silent=True) or {}
    user_id = data.get("user_id")
    team = data.get("team")
    target = db.get_user(user_id) if user_id else None
    if not target:
        return jsonify(ok=False, error="user not found")
    if team == "remove":
        db.remove_participant(session_id, user_id)
        return jsonify(ok=True)
    if team not in db.TEAMS:
        return jsonify(ok=False, error="invalid team")
    db.assign_participant(session_id, user_id, team)
    emit_feed(session_id,
              f"{target['display_name'] or target['username']} assigned to {team.upper()} team",
              "system")
    return jsonify(ok=True)


@app.route("/api/sessions/<int:session_id>/scores", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_set_scores(session_id):
    data = request.get_json(silent=True) or {}
    try:
        red = max(0, min(100, int(data.get("red", 0))))
        blue = max(0, min(100, int(data.get("blue", 0))))
    except (TypeError, ValueError):
        return jsonify(ok=False, error="scores must be numbers")
    db.update_state(session_id, red_score=red, blue_score=blue)
    rt(session_id)["red_won"] = red >= 100
    user = current_user()
    db.log_event(session_id, user["id"], "severity_change", "score_override",
                 json.dumps({"red": red, "blue": blue}))
    emit_feed(session_id, f"Trainer set scores — Red {red} / Blue {blue}", "system", user)
    emit_scores(session_id)
    return jsonify(ok=True)


@app.route("/api/sessions/<int:session_id>/notes", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_session_notes(session_id):
    if not db.get_session(session_id):
        return jsonify(ok=False, error="session not found")
    data = request.get_json(silent=True) or {}
    notes = (data.get("notes") or "").strip()[:5000]
    improvements = (data.get("improvements") or "").strip()[:5000]
    db.set_report_notes(session_id, notes, improvements)
    return jsonify(ok=True)


# ─── API: state (polling fallback) ───────────────────────────────────
@app.route("/api/state/<int:session_id>")
@login_required
def api_state(session_id):
    sess = db.get_session(session_id)
    if not sess:
        return jsonify(ok=False, error="session not found")
    return jsonify(ok=True, status=sess["status"],
                   time_remaining_seconds=sess["time_remaining_seconds"],
                   state=dict(db.get_state(session_id)))


@app.route("/api/my_session")
@login_required
def api_my_session():
    """Students poll this while waiting to be assigned to a session.
    Staff (e.g. rogue admin waiting for a session to exist) get the
    latest open session instead."""
    if session["role"] in STAFF_ROLES:
        sess = db.latest_open_session()
    else:
        sess = db.find_user_session(session["user_id"])
    if not sess:
        return jsonify(ok=True, session_id=None)
    return jsonify(ok=True, session_id=sess["id"], status=sess["status"])


# ─── Attack / defence engine ─────────────────────────────────────────
RED_ATTACKS = {
    "power_attack": {"label": "Power Station attack", "score": 5},
    "water_attack": {"label": "Water Infrastructure attack", "score": 5},
    "multi_attack": {"label": "MULTI-TARGET attack", "score": 8},
    "escalate": {"label": "Severity escalation", "score": 5},
    "network_breach": {"label": "Network breach attempt", "score": 3},
    "disrupt_comms": {"label": "Communications disruption", "score": 2},
    "system_overload": {"label": "System overload", "score": 8},
    "traffic_attack": {"label": "Traffic systems attack", "score": 6},
    "data_extraction": {"label": "Data extraction attempt", "score": 7},
    "escalate_privileges": {"label": "Privilege escalation", "score": 5},
    "disable_security": {"label": "Security layers disabled", "score": 9, "blue": -5},
}

# Dashboard buttons ordered most basic -> most advanced. A session's
# tools_per_team setting shows (and allows) only the first N of each list.
RED_TOOL_BUTTONS = [
    {"action": "power_attack",        "label": "⚡ Attack Power Station",         "cls": ""},
    {"action": "water_attack",        "label": "💧 Attack Water Infrastructure",  "cls": ""},
    {"action": "traffic_attack",      "label": "🚦 Attack Traffic Systems",       "cls": ""},
    {"action": "system_overload",     "label": "⚙ Trigger System Overload",      "cls": ""},
    {"action": "disrupt_comms",       "label": "📡 Disrupt Communications",       "cls": "btn-ghosted"},
    {"action": "network_breach",      "label": "🖧 Attempt Network Breach",       "cls": "btn-ghosted"},
    {"action": "data_extraction",     "label": "🗄 Attempt Data Extraction",      "cls": "btn-ghosted"},
    {"action": "escalate",            "label": "📈 Escalate Severity",            "cls": ""},
    {"action": "escalate_privileges", "label": "🔑 Escalate Privileges",          "cls": "btn-ghosted"},
    {"action": "multi_attack",        "label": "☠ Multi-Target Attack",          "cls": "btn-danger"},
    {"action": "disable_security",    "label": "🧱 Disable Security Layers",      "cls": "btn-danger"},
]

BLUE_TOOL_BUTTONS = [
    {"action": "strengthen_firewall", "label": "🛡 Strengthen Firewall",            "cls": ""},
    {"action": "monitor_traffic",     "label": "👁 Monitor Suspicious Traffic",     "cls": "btn-ghosted"},
    {"action": "patch_vulnerability", "label": "🩹 Patch Vulnerability",            "cls": ""},
    {"action": "lock_down_access",    "label": "🔒 Lock Down Access",               "cls": "btn-ghosted"},
    {"action": "increase_security",   "label": "🔐 Increase Security Level",        "cls": "btn-ghosted"},
    {"action": "protect_assets",      "label": "🛠 Protect Critical Assets",        "cls": "btn-ghosted"},
    {"action": "isolate_system",      "label": "🔌 Isolate Compromised System",     "cls": ""},
    {"action": "restore_backup",      "label": "💾 Restore Backup",                 "cls": ""},
    {"action": "recover_infra",       "label": "🏗 Recover Damaged Infrastructure", "cls": ""},
    {"action": "emergency_response",  "label": "🚨 Deploy Emergency Response",      "cls": "btn-primary"},
]


def allowed_tools(buttons, sess):
    """First N buttons of a team's ordered list, per the session setting."""
    n = sess["tools_per_team"] or 11
    return buttons[:n]


BLUE_DEFENCES = {
    "strengthen_firewall": {"label": "Firewall strengthened", "red": -5, "blue": 5},
    "isolate_system": {"label": "Compromised system isolated", "red": -10, "blue": 5},
    "restore_backup": {"label": "Backup restored", "red": -15, "blue": 10},
    "emergency_response": {"label": "EMERGENCY RESPONSE deployed", "red": -20, "blue": 15},
    "patch_vulnerability": {"label": "Vulnerability patched", "red": 0, "blue": 5},
    "lock_down_access": {"label": "Access locked down", "red": 0, "blue": 3},
    "increase_security": {"label": "Security level increased", "red": 0, "blue": 5},
    "monitor_traffic": {"label": "Suspicious traffic monitored", "red": 0, "blue": 5},
    "recover_infra": {"label": "Damaged infrastructure recovered", "red": -10, "blue": 8},
    "protect_assets": {"label": "Critical assets protected", "red": 0, "blue": 6},
}


def _check_red_win(session_id):
    state = db.get_state(session_id)
    r = rt(session_id)
    if state["red_score"] >= 100 and not r["red_won"]:
        r["red_won"] = True
        db.log_event(session_id, None, "severity_change", "red_breach_complete")
        text = "CRITICAL BREACH — city infrastructure fully compromised. RED TEAM has won."
        gw.trigger_announcement(text, "CRITICAL")
        emit_event(session_id, "announcement", {
            "text": text, "severity": "CRITICAL", "user": "SYSTEM",
            "ts": time.strftime("%H:%M:%S"),
        })
        emit_event(session_id, "session_status", {"status": "active", "stage": "red_breach"})
        emit_feed(session_id, "RED TEAM reached 100 — full breach!", "attack")


def perform_attack(session_id, user, action, via_rogue=False):
    sess = db.get_session(session_id)
    if not sess or sess["status"] != "active":
        return {"ok": False, "error": "session is not active"}
    if action not in RED_ATTACKS:
        return {"ok": False, "error": "unknown attack action"}

    spec = RED_ATTACKS[action]
    r = rt(session_id)
    now = time.time()
    state = db.get_state(session_id)

    if not via_rogue:
        if action not in {t["action"] for t in allowed_tools(RED_TOOL_BUTTONS, sess)}:
            return {"ok": False, "error": "this tool is not available in this session"}
        last = r["cooldowns"].get(action, 0)
        if now - last < ATTACK_COOLDOWN:
            wait = int(ATTACK_COOLDOWN - (now - last)) + 1
            return {"ok": False, "error": f"cooldown — wait {wait}s"}
        if action in ("power_attack", "water_attack", "multi_attack") and now < r["patch_until"]:
            db.log_event(session_id, user["id"], "blocked", action, "blocked_by_patch")
            emit_feed(session_id, f"{spec['label']} BLOCKED — Blue Team patch is holding",
                      "defence", user)
            return {"ok": False, "blocked": True,
                    "error": "Attack blocked — Blue Team patched the vulnerability!"}
        if action in ("power_attack", "water_attack", "multi_attack"):
            # Enforce the session's simultaneous-target cap
            max_targets = sess["max_simultaneous_targets"] or 3
            under = set()
            if state["power_status"] == "under_attack":
                under.add("power")
            if state["water_status"] == "under_attack":
                under.add("water")
            wanted = {"power_attack": {"power"}, "water_attack": {"water"},
                      "multi_attack": {"power", "water"}}[action]
            if len(under | wanted) > max_targets:
                return {"ok": False,
                        "error": f"target limit reached — this session allows "
                                 f"{max_targets} simultaneous target(s)"}
        r["cooldowns"][action] = now

    severity = DIFFICULTY_SEVERITY.get(sess["difficulty"], "HIGH")
    updates = {}
    gateway_ok = True

    if action == "power_attack":
        gateway_ok = gw.fire_power_attack(severity)
        updates["power_status"] = "under_attack"
        updates["active_attack"] = "multi" if state["water_status"] == "under_attack" else "power"
        updates["severity"] = severity
        r["isolated"] = False
    elif action == "water_attack":
        gateway_ok = gw.fire_water_attack(severity)
        updates["water_status"] = "under_attack"
        updates["active_attack"] = "multi" if state["power_status"] == "under_attack" else "water"
        updates["severity"] = severity
        r["isolated"] = False
    elif action == "multi_attack":
        gateway_ok = gw.fire_multi_attack(severity)
        updates.update(power_status="under_attack", water_status="under_attack",
                       active_attack="multi", severity=severity)
        r["isolated"] = False
    elif action == "escalate":
        idx = SEVERITIES.index(state["severity"]) if state["severity"] in SEVERITIES else 0
        updates["severity"] = SEVERITIES[min(idx + 1, len(SEVERITIES) - 1)]
    # network_breach / disrupt_comms etc.: narrative only — score + log

    if action in ("power_attack", "water_attack", "multi_attack"):
        # start the passive-scoring clock from the moment the attack lands
        r["last_score_tick"] = now

    if updates:
        db.update_state(session_id, **updates)

    db.adjust_scores(session_id, red_delta=spec["score"], blue_delta=spec.get("blue", 0))
    db.log_event(session_id, user["id"], "attack", action,
                 json.dumps({"severity": severity, "via_rogue": via_rogue,
                             "gateway_ok": gateway_ok}))

    state = emit_scores(session_id)
    emit_event(session_id, "attack_fired", {
        "action": action, "type": spec["label"], "severity": state["severity"],
        "user": user["display_name"], "ts": time.strftime("%H:%M:%S"),
    })
    who = "Rogue Admin" if via_rogue else user["display_name"]
    emit_feed(session_id, f"{spec['label']} launched by {who}", "attack")
    _check_red_win(session_id)

    result = {"ok": True, "red_score": state["red_score"], "blue_score": state["blue_score"]}
    if not gateway_ok and action in ("power_attack", "water_attack", "multi_attack"):
        result["warning"] = "gateway unreachable — AR effects were not triggered"
    return result


def perform_defence(session_id, user, action, via_rogue=False):
    sess = db.get_session(session_id)
    if not sess or sess["status"] != "active":
        return {"ok": False, "error": "session is not active"}
    if action not in BLUE_DEFENCES:
        return {"ok": False, "error": "unknown defence action"}
    if not via_rogue and action not in {t["action"] for t in allowed_tools(BLUE_TOOL_BUTTONS, sess)}:
        return {"ok": False, "error": "this tool is not available in this session"}

    spec = BLUE_DEFENCES[action]
    r = rt(session_id)
    gateway_ok = True
    updates = {}

    if action == "isolate_system":
        r["isolated"] = True
    elif action == "emergency_response":
        gateway_ok = gw.fire_clear()
        updates.update(power_status="restored", water_status="restored",
                       active_attack=None, severity="LOW")
        r["isolated"] = False
    elif action == "restore_backup":
        state = db.get_state(session_id)
        if not state["active_attack"]:
            updates.update(power_status="restored", water_status="restored")
    elif action == "patch_vulnerability":
        r["patch_until"] = time.time() + PATCH_WINDOW
        emit_event(session_id, "patch_active", {"seconds": PATCH_WINDOW})

    if updates:
        db.update_state(session_id, **updates)

    mult_key = "recovery_speed" if action in RECOVERY_ACTIONS else "security_strength"
    mult = STRENGTH_MULT.get(sess[mult_key] or 2, 1.0)
    db.adjust_scores(session_id,
                     red_delta=_scale_delta(spec["red"], mult),
                     blue_delta=_scale_delta(spec["blue"], mult))
    db.log_event(session_id, user["id"], "defence", action,
                 json.dumps({"gateway_ok": gateway_ok, "mult": mult,
                             "via_rogue": via_rogue}))

    state = emit_scores(session_id)
    emit_event(session_id, "defence_deployed", {
        "action": action, "label": spec["label"],
        "user": user["display_name"], "ts": time.strftime("%H:%M:%S"),
    })
    emit_feed(session_id, f"{spec['label']} by {user['display_name']}", "defence")

    result = {"ok": True, "red_score": state["red_score"], "blue_score": state["blue_score"]}
    if not gateway_ok and action == "emergency_response":
        result["warning"] = "gateway unreachable — AR clear was not triggered"
    return result


@app.route("/api/attack", methods=["POST"])
@role_required("red_team", "rogue_admin", "dreemar_admin")
def api_attack():
    data = request.get_json(silent=True) or {}
    action = data.get("action")
    user = current_user()

    if user["role"] == "red_team":
        sess = db.find_user_session(user["id"])
        if not sess or sess["team"] != "red":
            return jsonify(ok=False, error="you are not on the red team of an open session")
        return jsonify(**perform_attack(sess["id"], user, action, via_rogue=False))

    # rogue admin / dreemar admin — bypasses cooldown and patch
    session_id = data.get("session_id")
    sess = db.get_session(session_id) if session_id else db.latest_open_session()
    if not sess:
        return jsonify(ok=False, error="no open session")
    return jsonify(**perform_attack(sess["id"], user, action, via_rogue=True))


@app.route("/api/defence", methods=["POST"])
@role_required("blue_team", "rogue_admin", "dreemar_admin")
def api_defence():
    data = request.get_json(silent=True) or {}
    action = data.get("action")
    user = current_user()

    if user["role"] == "blue_team":
        sess = db.find_user_session(user["id"])
        if not sess or sess["team"] != "blue":
            return jsonify(ok=False, error="you are not on the blue team of an open session")
        return jsonify(**perform_defence(sess["id"], user, action))

    # rogue admin / dreemar admin — supports Blue directly, bypasses tool limit
    session_id = data.get("session_id")
    sess = db.get_session(session_id) if session_id else db.latest_open_session()
    if not sess:
        return jsonify(ok=False, error="no open session")
    return jsonify(**perform_defence(sess["id"], user, action, via_rogue=True))


def _announce_to_global_chat(session_id, user, text, severity):
    """TV announcements also land in the global chat so they persist."""
    message = f"📺 [{severity}] {text}"
    db.save_chat(session_id, user["id"], "global", message)
    emit_event(session_id, "chat_message", {
        "channel": "global", "user": user["display_name"], "role": user["role"],
        "message": message, "ts": time.strftime("%H:%M:%S"),
    })


# ─── API: announcements / hints / rogue tools ────────────────────────
@app.route("/api/announce", methods=["POST"])
@role_required("teacher", "dreemar_admin", "rogue_admin")
def api_announce():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    severity = data.get("severity", "LOW")
    session_id = data.get("session_id")
    if not text:
        return jsonify(ok=False, error="announcement text is required")
    if severity not in SEVERITIES:
        severity = "LOW"
    sess = db.get_session(session_id) if session_id else db.latest_open_session()
    if not sess:
        return jsonify(ok=False, error="no open session")

    user = current_user()
    gateway_ok = gw.trigger_announcement(text, severity)
    db.log_event(sess["id"], user["id"], "announcement", "tv_announcement",
                 json.dumps({"text": text, "severity": severity, "gateway_ok": gateway_ok}))
    emit_event(sess["id"], "announcement", {
        "text": text, "severity": severity,
        "user": user["display_name"], "ts": time.strftime("%H:%M:%S"),
    })
    emit_feed(sess["id"], f"TV announcement ({severity}): {text}", "announce", user)
    _announce_to_global_chat(sess["id"], user, text, severity)
    emit_stats(sess["id"])
    result = {"ok": True}
    if not gateway_ok:
        result["warning"] = "gateway unreachable — announcement not shown in AR"
    return jsonify(**result)


@app.route("/api/hint", methods=["POST"])
@role_required("teacher", "dreemar_admin", "rogue_admin")
def api_hint():
    data = request.get_json(silent=True) or {}
    team = data.get("team")
    message = (data.get("message") or "").strip()
    session_id = data.get("session_id")
    if team not in ("red", "blue"):
        return jsonify(ok=False, error="team must be red or blue")
    if not message:
        return jsonify(ok=False, error="hint message is required")
    sess = db.get_session(session_id) if session_id else db.latest_open_session()
    if not sess:
        return jsonify(ok=False, error="no open session")

    if sess["hint_budget"] is not None:
        used = db.count_events(sess["id"], "hint")
        if used >= sess["hint_budget"]:
            return jsonify(ok=False,
                           error=f"hint budget exhausted ({used}/{sess['hint_budget']} used)")

    user = current_user()
    db.log_event(sess["id"], user["id"], "hint", f"hint_{team}", message)
    db.save_chat(sess["id"], user["id"], team, f"[HINT] {message}")
    payload = {"team": team, "message": message,
               "from": user["display_name"], "ts": time.strftime("%H:%M:%S")}
    emit_event(sess["id"], "hint_sent", payload, channel=team)
    emit_event(sess["id"], "hint_sent", payload, channel="teacher_private")
    emit_event(sess["id"], "chat_message", {
        "channel": team, "user": user["display_name"], "role": user["role"],
        "message": f"[HINT] {message}", "ts": time.strftime("%H:%M:%S"),
    }, channel=team)
    emit_stats(sess["id"])
    return jsonify(ok=True)


COMPLICATIONS = {
    "storm_warning": {
        "text": "SEVERE STORM WARNING — high winds approaching the city grid. Expect instability.",
        "severity": "MEDIUM", "vfx": None,
    },
    "power_fluctuation": {
        "text": "POWER FLUCTUATION detected across the CBD feeder network. Crews investigating.",
        "severity": "MEDIUM", "vfx": "power",
    },
    "network_failure": {
        "text": "NETWORK FAILURE — city communications degraded. Response times impacted.",
        "severity": "HIGH", "vfx": None,
    },
    "traffic_incident": {
        "text": "TRAFFIC CONTROL FAILURE — signals down across the city grid. Major congestion expected.",
        "severity": "MEDIUM", "vfx": None,
    },
    "emergency_event": {
        "text": "CITY EMERGENCY DECLARED — all services moving to emergency response protocols.",
        "severity": "HIGH", "vfx": None,
    },
}


@app.route("/api/complication", methods=["POST"])
@role_required("rogue_admin", "dreemar_admin")
def api_complication():
    data = request.get_json(silent=True) or {}
    kind = data.get("kind")
    with_vfx = bool(data.get("vfx", True))
    if kind not in COMPLICATIONS:
        return jsonify(ok=False, error="unknown complication")
    sess = db.latest_open_session()
    if not sess:
        return jsonify(ok=False, error="no open session")

    spec = COMPLICATIONS[kind]
    user = current_user()
    gw.trigger_announcement(spec["text"], spec["severity"])
    if with_vfx and spec["vfx"] == "power":
        gw.fire_power_attack(spec["severity"])
    db.log_event(sess["id"], user["id"], "announcement", f"complication_{kind}",
                 spec["text"])
    emit_event(sess["id"], "announcement", {
        "text": spec["text"], "severity": spec["severity"],
        "user": "CITY ALERT", "ts": time.strftime("%H:%M:%S"),
    })
    emit_feed(sess["id"], f"Complication injected: {kind.replace('_', ' ')}", "announce")
    _announce_to_global_chat(sess["id"], user, spec["text"], spec["severity"])
    emit_stats(sess["id"])
    return jsonify(ok=True)


@app.route("/api/rogue/severity", methods=["POST"])
@role_required("rogue_admin", "dreemar_admin")
def api_rogue_severity():
    data = request.get_json(silent=True) or {}
    direction = data.get("direction")
    sess = db.latest_open_session()
    if not sess:
        return jsonify(ok=False, error="no open session")
    state = db.get_state(sess["id"])
    idx = SEVERITIES.index(state["severity"]) if state["severity"] in SEVERITIES else 0
    if direction == "up":
        idx = min(idx + 1, len(SEVERITIES) - 1)
        db.adjust_scores(sess["id"], red_delta=5)
    elif direction == "down":
        idx = max(idx - 1, 0)
    else:
        return jsonify(ok=False, error="direction must be up or down")
    db.update_state(sess["id"], severity=SEVERITIES[idx])

    user = current_user()
    db.log_event(sess["id"], user["id"], "severity_change", f"severity_{direction}",
                 SEVERITIES[idx])
    emit_scores(sess["id"])
    emit_feed(sess["id"], f"Severity {'escalated' if direction == 'up' else 'reduced'} "
                          f"to {SEVERITIES[idx]}", "system")
    _check_red_win(sess["id"])
    return jsonify(ok=True, severity=SEVERITIES[idx])


@app.route("/api/rogue/security", methods=["POST"])
@role_required("rogue_admin", "dreemar_admin")
def api_rogue_security():
    """Rogue admin raises or lowers Blue's security strength mid-battle."""
    data = request.get_json(silent=True) or {}
    direction = data.get("direction")
    if direction not in ("up", "down"):
        return jsonify(ok=False, error="direction must be up or down")
    sess = db.latest_open_session()
    if not sess:
        return jsonify(ok=False, error="no open session")
    current = sess["security_strength"] or 2
    new = min(3, current + 1) if direction == "up" else max(1, current - 1)
    db.update_session_params(sess["id"], security_strength=new)

    user = current_user()
    db.log_event(sess["id"], user["id"], "severity_change", f"security_{direction}", str(new))
    labels = {1: "WEAK", 2: "NORMAL", 3: "STRONG"}
    emit_feed(sess["id"], f"Security strength set to {labels[new]} ({new}/3)", "system")
    emit_params(sess["id"])
    return jsonify(ok=True, security_strength=new)


@app.route("/api/rogue/nudge", methods=["POST"])
@role_required("rogue_admin", "dreemar_admin")
def api_rogue_nudge():
    """Rogue admin quietly supports or sabotages a team (±5 score)."""
    data = request.get_json(silent=True) or {}
    team = data.get("team")
    direction = data.get("direction")
    if team not in ("red", "blue") or direction not in ("support", "sabotage"):
        return jsonify(ok=False, error="invalid nudge")
    sess = db.latest_open_session()
    if not sess:
        return jsonify(ok=False, error="no open session")
    delta = 5 if direction == "support" else -5
    if team == "red":
        db.adjust_scores(sess["id"], red_delta=delta)
    else:
        db.adjust_scores(sess["id"], blue_delta=delta)

    user = current_user()
    db.log_event(sess["id"], user["id"], "severity_change", f"rogue_{direction}_{team}")
    emit_scores(sess["id"])
    _check_red_win(sess["id"])
    return jsonify(ok=True)


# ─── SocketIO ────────────────────────────────────────────────────────
@socketio.on("connect")
def on_connect():
    if "user_id" not in session:
        return False  # reject unauthenticated sockets


@socketio.on("join")
def on_join(data):
    if "user_id" not in session:
        return
    session_id = (data or {}).get("session_id")
    if not session_id or not db.get_session(session_id):
        return
    role = session["role"]
    join_room(f"session_{session_id}")
    if role in STAFF_ROLES:
        join_room(f"session_{session_id}_red")
        join_room(f"session_{session_id}_blue")
        join_room(f"session_{session_id}_staff")
    else:
        part = db.get_participant(session_id, session["user_id"])
        if part and part["team"] in ("red", "blue"):
            join_room(f"session_{session_id}_{part['team']}")

    # Presence: mark this user online in the session
    sid = request.sid
    if sid not in _socket_index:
        with _presence_lock:
            _socket_index[sid] = (session_id, session["user_id"])
            users = _presence.setdefault(session_id, {})
            users[session["user_id"]] = users.get(session["user_id"], 0) + 1
        emit_presence(session_id)


@socketio.on("disconnect")
def on_disconnect():
    info = _socket_index.pop(request.sid, None)
    if not info:
        return
    session_id, user_id = info
    with _presence_lock:
        users = _presence.get(session_id, {})
        if user_id in users:
            users[user_id] -= 1
            if users[user_id] <= 0:
                del users[user_id]
    emit_presence(session_id)


@socketio.on("chat_message")
def on_chat(data):
    if "user_id" not in session:
        return
    data = data or {}
    session_id = data.get("session_id")
    channel = data.get("channel")
    message = (data.get("message") or "").strip()[:500]
    if not session_id or not message or not db.get_session(session_id):
        return

    role = session["role"]
    team = None
    if role not in STAFF_ROLES:
        part = db.get_participant(session_id, session["user_id"])
        team = part["team"] if part else None
    if channel not in allowed_channels(role, team):
        return

    db.save_chat(session_id, session["user_id"], channel, message)
    emit_event(session_id, "chat_message", {
        "channel": channel, "user": session["display_name"], "role": role,
        "message": message, "ts": time.strftime("%H:%M:%S"),
    }, channel=channel)


# ─── ARI: rule-based advisor (works fully offline) ──────────────────
# ari_level per session: 0 = off, 1 = advise (staff-only suggestions),
# 2 = assist (also auto-sends hints to teams and can inject a
# complication announcement when the battle stalls).
ARI_TICK = 15          # seconds between evaluations
ARI_COOLDOWN = 180     # seconds before the same rule can fire again


def _ari_user_id():
    row = db.get_user_by_username("ari")
    return row["id"] if row else None


def ari_suggest(session_id, key, text):
    """Staff-only suggestion: teacher/rogue dashboards, never students."""
    db.log_event(session_id, _ari_user_id(), "severity_change", f"ari_{key}", text)
    emit_event(session_id, "ari_suggestion",
               {"text": text, "ts": time.strftime("%H:%M:%S")},
               channel="teacher_private")


def ari_hint(session_id, sess, team, message):
    """Assist-level auto-hint. Respects the session hint budget."""
    if sess["hint_budget"] is not None:
        if db.count_events(session_id, "hint") >= sess["hint_budget"]:
            return False
    uid = _ari_user_id()
    db.log_event(session_id, uid, "hint", f"hint_{team}", message)
    db.save_chat(session_id, uid, team, f"[HINT] {message}")
    payload = {"team": team, "message": message, "from": "ARI",
               "ts": time.strftime("%H:%M:%S")}
    emit_event(session_id, "hint_sent", payload, channel=team)
    emit_event(session_id, "hint_sent", payload, channel="teacher_private")
    emit_event(session_id, "chat_message", {
        "channel": team, "user": "ARI", "role": "rogue_admin",
        "message": f"[HINT] {message}", "ts": time.strftime("%H:%M:%S"),
    }, channel=team)
    emit_stats(session_id)
    return True


def _ari_evaluate(sess, level):
    sid = sess["id"]
    state = db.get_state(sid)
    r = rt(sid)
    cooldowns = r.setdefault("ari_cooldowns", {})
    now = time.time()

    def recently(key):
        return now - cooldowns.get(key, 0) < ARI_COOLDOWN

    def mark(key):
        cooldowns[key] = now

    start_age = db.session_age_seconds(sid) or 0
    red_age = db.event_age_seconds(sid, ("attack", "blocked"))
    blue_age = db.event_age_seconds(sid, ("defence",))
    any_age = db.event_age_seconds(sid)
    red_age = start_age if red_age is None else red_age
    blue_age = start_age if blue_age is None else blue_age
    any_age = start_age if any_age is None else any_age

    # 1. Attack in progress and Blue is not reacting
    if state["active_attack"] and blue_age >= 60 and not recently("blue_slow"):
        mark("blue_slow")
        target = "power grid" if state["active_attack"] in ("power", "multi") else "water supply"
        ari_suggest(sid, "blue_slow",
                    f"Blue Team has not responded to the active {target} attack "
                    f"for over a minute — they may need a hint.")
        if level >= 2:
            ari_hint(sid, sess, "blue",
                     "Your systems are under attack! Isolate Compromised System "
                     "stops the bleeding; Emergency Response clears it.")

    # 2. Red has gone quiet
    if state["red_score"] < 100 and red_age >= 120 and not recently("red_stuck"):
        mark("red_stuck")
        ari_suggest(sid, "red_stuck",
                    "Red Team has been inactive for 2+ minutes — they may be stuck.")
        if level >= 2:
            if state["active_attack"]:
                msg = "Keep the pressure on — escalate severity or open a second target."
            else:
                msg = "The city's defences are waiting. Start with the power station or water supply."
            ari_hint(sid, sess, "red", msg)

    # 3. Lopsided battle — recommend parameter changes (humans decide)
    diff = state["red_score"] - state["blue_score"]
    if diff >= 40 and not recently("lopsided"):
        mark("lopsided")
        ari_suggest(sid, "lopsided",
                    "Red is dominating (40+ points ahead). Consider raising "
                    "security strength or sending Blue a hint.")
    elif diff <= -40 and not recently("lopsided"):
        mark("lopsided")
        ari_suggest(sid, "lopsided",
                    "Blue is far ahead. Consider more tools for Red, harder "
                    "difficulty, or injecting a complication.")

    # 4. Battle has stalled completely
    if any_age >= 180 and not recently("quiet"):
        mark("quiet")
        ari_suggest(sid, "quiet",
                    "No actions for 3 minutes — a complication could re-energise the battle.")
        if level >= 2:
            spec = COMPLICATIONS["storm_warning"]
            gw.trigger_announcement(spec["text"], spec["severity"])
            db.log_event(sid, _ari_user_id(), "announcement",
                         "ari_complication_storm", spec["text"])
            emit_event(sid, "announcement", {
                "text": spec["text"], "severity": spec["severity"],
                "user": "ARI // CITY ALERT", "ts": time.strftime("%H:%M:%S"),
            })
            emit_feed(sid, "ARI injected a storm warning to restart the action", "announce")
            emit_stats(sid)

    # 5. Endgame warning
    if state["red_score"] >= 85 and not recently("endgame"):
        mark("endgame")
        ari_suggest(sid, "endgame",
                    "Red Team is close to a full breach (85+). Blue needs "
                    "decisive action — or step in to rebalance.")


def ari_ticker():
    while True:
        socketio.sleep(ARI_TICK)
        try:
            for sess in db.active_sessions():
                level = sess["ari_level"] if sess["ari_level"] is not None else 1
                if level > 0:
                    _ari_evaluate(sess, level)
        except Exception as e:
            print(f"[ARI] error: {e}")


# ─── Background scoring ticker ───────────────────────────────────────
def score_ticker():
    """+1 red while an attack is running undefended. The interval between
    ticks comes from the session's difficulty (TICK_INTERVALS); the loop
    itself runs at 1s resolution and fires per session when its interval
    has elapsed."""
    while True:
        socketio.sleep(1)
        try:
            now = time.time()
            for sess in db.active_sessions():
                r = rt(sess["id"])
                state = db.get_state(sess["id"])
                if (not state["active_attack"] or r["isolated"]
                        or state["red_score"] >= 100):
                    continue
                interval = TICK_INTERVALS.get(sess["difficulty"], 5)
                if r["last_score_tick"] == 0.0:
                    # attack was already running when the server started —
                    # anchor the clock now instead of awarding an instant point
                    r["last_score_tick"] = now
                    continue
                if now - r["last_score_tick"] >= interval:
                    r["last_score_tick"] = now
                    db.adjust_scores(sess["id"], red_delta=1)
                    emit_scores(sess["id"])
                    _check_red_win(sess["id"])
        except Exception as e:
            print(f"[TICKER] error: {e}")


def timer_ticker():
    """1s countdown for timed sessions; auto-ends them when time runs out.
    Only 'active' sessions are returned by db.active_sessions(), so pausing
    the session pauses the clock."""
    while True:
        socketio.sleep(1)
        try:
            for sess in db.active_sessions():
                remaining = sess["time_remaining_seconds"]
                if remaining is None:
                    continue
                remaining = max(0, remaining - 1)
                db.set_time_remaining(sess["id"], remaining)
                emit_event(sess["id"], "timer_update", {"remaining_seconds": remaining})
                if remaining == 0:
                    print(f"[TIMER] Session {sess['id']} time expired — auto-ending")
                    end_session(sess["id"], None)
        except Exception as e:
            print(f"[TIMER] error: {e}")


# ─── Logging: mirror all console output to a daily file ─────────────
class _Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, data):
        for s in self.streams:
            try:
                s.write(data)
                s.flush()
            except Exception:
                pass

    def flush(self):
        for s in self.streams:
            try:
                s.flush()
            except Exception:
                pass


def setup_file_logging():
    log_dir = BASE_DIR / "logs"
    log_dir.mkdir(exist_ok=True)
    logfile = open(log_dir / f"cms_{time.strftime('%Y%m%d')}.log",
                   "a", encoding="utf-8", buffering=1)
    sys.stdout = _Tee(sys.__stdout__, logfile)
    sys.stderr = _Tee(sys.__stderr__, logfile)


# ─── Main ────────────────────────────────────────────────────────────
if __name__ == "__main__":
    setup_file_logging()
    db.init_db()
    socketio.start_background_task(score_ticker)
    socketio.start_background_task(timer_ticker)
    socketio.start_background_task(ari_ticker)
    print("=" * 60)
    print("  Dreemar CMS — Cyber War Games control room")
    cms_port = int(os.environ.get("CMS_PORT", "5000"))
    print(f"  http://0.0.0.0:{cms_port}   (gateway expected on :8080)")
    print("=" * 60)
    socketio.run(app, host="0.0.0.0", port=cms_port, debug=False,
                 allow_unsafe_werkzeug=True)
