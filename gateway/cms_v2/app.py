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
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path

from flask import (
    Flask, Response, jsonify, redirect, render_template, request, send_file,
    session, url_for,
)
from flask_bcrypt import check_password_hash
from flask_socketio import SocketIO, join_room, leave_room

import database as db
import gateway_client as gw
import placement_service as placements
import session_state as sm
import reporting
import scoring_service
import five_stage
import incident_authority as authority
import tlr_adapter
import news_service
import system_service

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

# ─── Branding (CMS-063 app_config) ────────────────────────────────────
# 客户 2026-11-30 要求把 CMS 软件标题改为 Techtroplois。标题改为可配置项，
# 管理员可在 Administration → System Operations → Service Configuration 改写，
# 不必再改源码重新部署；改写会写审计日志。
DEFAULT_APP_TITLE = "Techtroplois"


def _branding():
    """读取可配置的软件标题；数据库不可用时退回默认值，绝不让页面 500。"""
    try:
        title = db.get_config("app_title", DEFAULT_APP_TITLE)
    except Exception:
        title = DEFAULT_APP_TITLE
    return {"app_title": str(title or DEFAULT_APP_TITLE)}


@app.context_processor
def inject_branding():
    return _branding()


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

# CMS-012：continue 规则到期后只预警一次，避免每秒刷屏
_overdue_warned = set()
# CMS-040：倒计时预警每会话只发一次（到达配置阈值时）
_countdown_warned = set()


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


def _session_expired(row):
    """CMS-001 显式会话到期：绝对有效期 + 空闲超时，均可在 app_config 配置。"""
    now = time.time()
    lifetime = db.get_config("session_lifetime_minutes", 480) * 60
    idle = db.get_config("idle_timeout_minutes", 60) * 60
    login_at = session.get("login_at", now)
    last_seen = session.get("last_seen", now)
    return (now - login_at > lifetime) or (now - last_seen > idle)


def validate_session():
    """服务端会话校验：存在性、停用状态、改密令牌、显式过期。

    失效时清除会话并返回 False；通过则刷新 last_seen 滑动窗口。
    """
    if "user_id" not in session:
        return False
    row = db.get_user(session["user_id"])
    if not row or row["is_disabled"]:
        session.clear()
        return False
    # CMS-004：改密轮换 token 后，旧会话的 token 不匹配即失效
    if row["session_token"] and session.get("token") != row["session_token"]:
        session.clear()
        return False
    if _session_expired(row):
        session.clear()
        return False
    session["last_seen"] = time.time()
    return True


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not validate_session():
            if request.path.startswith("/api/"):
                return jsonify(ok=False, error="session expired or invalid"), 401
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper


def role_required(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not validate_session():
                if request.path.startswith("/api/"):
                    return jsonify(ok=False, error="session expired or invalid"), 401
                return redirect(url_for("login"))
            if session["role"] not in roles:
                # CMS-002 越权尝试留痕（result=denied）
                db.write_audit(
                    session.get("user_id"), session.get("username"),
                    "cross_role_denied", "route", None,
                    {"path": request.path, "required_roles": list(roles),
                     "actual_role": session.get("role")},
                    ip=request.remote_addr, result="denied",
                )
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


def online_user_ids(session_id):
    """当前在该会话持有 socket 连接的用户 id（CMS-027 在线/掉线判定）。"""
    with _presence_lock:
        return sorted(_presence.get(session_id, {}).keys())


def publish_authority_snapshot(session_id, snapshot):
    """同一权威快照同时供浏览器与 Unity；网络失败只记待同步，不改写状态。"""
    emit_event(session_id, "authoritative_snapshot", snapshot)
    if snapshot["sessionStatus"] != "waiting":
        import tlr_adapter
        return tlr_adapter.deliver_snapshot(snapshot)
    return []


def publish_news_queue(session_id, queue):
    emit_event(session_id, "tv1_broadcast_queue", queue)
    return queue


def incident_http_error(exc):
    if isinstance(exc, authority.IncidentAuthorizationError):
        return jsonify(ok=False, error=str(exc)), 403
    if isinstance(exc, authority.IncidentSessionError):
        return jsonify(ok=False, error=str(exc)), 404
    return jsonify(ok=False, error=str(exc)), 400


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
        if row and row["is_disabled"]:
            # CMS-003 停用账号不得登录
            error = "This account has been disabled"
            db.write_audit(row["id"], username, "login_disabled_denied", "user", row["id"],
                           ip=request.remote_addr, result="denied")
        elif row and check_password_hash(row["password_hash"], password):
            # 确保账号有会话令牌（兼容迁移前的旧账号首次登录）
            token = row["session_token"] or secrets.token_hex(32)
            if not row["session_token"]:
                db.execute("UPDATE users SET session_token=? WHERE id=?", (token, row["id"]))
            session.clear()
            session["user_id"] = row["id"]
            session["username"] = row["username"]
            session["role"] = row["role"]
            session["display_name"] = row["display_name"] or row["username"]
            session["token"] = token
            session["login_at"] = time.time()
            session["last_seen"] = time.time()
            db.write_audit(row["id"], row["username"], "login", "user", row["id"],
                           ip=request.remote_addr)
            return redirect(url_for(ROLE_HOME[row["role"]]))
        else:
            error = "Invalid username or password"
            if row:
                db.write_audit(row["id"], username, "login_bad_password", "user", row["id"],
                               ip=request.remote_addr, result="denied")
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    if "user_id" in session:
        db.write_audit(session["user_id"], session.get("username"), "logout", "user",
                       session["user_id"], ip=request.remote_addr)
    session.clear()
    return redirect(url_for("login"))


def _direct_recipients(session_id, user):
    """私聊可选收件人：学生仅可选实际参与其私聊的教职工。"""
    users = db.list_users()
    if user["role"] in STAFF_ROLES:
        member_ids = {p["user_id"] for p in db.list_participants(session_id)}
        recipients = [u for u in users if u["id"] != user["id"] and
                      (u["role"] in STAFF_ROLES or u["id"] in member_ids)]
    else:
        peer_ids = set(db.list_direct_conversations(session_id, user["id"]))
        recipients = [u for u in users if u["id"] in peer_ids and
                      u["id"] != user["id"] and u["role"] in STAFF_ROLES]
    return [{"id": u["id"], "name": u["display_name"] or u["username"],
             "role": u["role"]} for u in recipients if not u["is_disabled"]]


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
        "directRecipients": _direct_recipients(sess["id"], user),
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
        boot=_dashboard_boot(sess, user), history_session_id=sess["id"] if sess else None,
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
        templates=db.list_session_templates(),
    )


@app.route("/teacher/users")
@role_required("teacher", "dreemar_admin")
def teacher_users():
    return render_template(
        "teacher/users.html",
        users=db.list_users(),
        db_roles=db.ROLES,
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


@app.route("/admin/operations")
@role_required("dreemar_admin")
def admin_operations():
    """CMS-061~064/068：备份、配置、诊断、审计与 ARI 占位操作台。"""
    return render_template(
        "admin/operations.html",
        backups=system_service.BACKUP_DIR.glob("cms_backup_*.db")
        if system_service.BACKUP_DIR.exists() else [],
        config=db.list_config(include_secrets=False),
        diagnostics=system_service.diagnostics(),
        sessions=db.list_sessions(),
        history_sessions=db.list_sessions(),
        retention_days=db.get_config("retention_days", 180),
        ari_contract=_ari_placeholder.describe_contract(),
    )


@app.route("/teacher/operations")
@role_required("teacher", "dreemar_admin")
def teacher_operations():
    """教师监督、公告、计分规则与定时指令的统一入口。"""
    session_id = request.args.get("session_id", type=int)
    sess = db.get_session(session_id) if session_id else db.latest_open_session()
    return render_template(
        "teacher/operations.html",
        sess=sess, sessions=db.list_sessions(),
        history_session_id=sess["id"] if sess else None,
        rules=db.list_score_rules(),
        difficulty_profiles=db.list_difficulty_profiles(),
        fields=db.list_bulletin_fields(),
        tv1_catalog=news_service.catalog(),
        instructions=db.list_scheduled_instructions(sess["id"]) if sess else [],
        can_edit_rules=session["role"] == "dreemar_admin",
        five_stage_enabled=bool(db.get_config("five_stage_timer_enabled", 0)),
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
        history_session_id=sess["id"] if sess else None,
        tools=allowed_tools(RED_TOOL_BUTTONS, sess) if sess else [],
        briefing=db.get_briefing(sess["id"], "red") if sess else None,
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
        history_session_id=sess["id"] if sess else None,
        tools=allowed_tools(BLUE_TOOL_BUTTONS, sess) if sess else [],
        briefing=db.get_briefing(sess["id"], "blue") if sess else None,
    )


@app.route("/rogue")
@role_required("rogue_admin")
def rogue_dashboard():
    user = current_user()
    session_id = request.args.get("session_id", type=int)
    sess = db.get_session(session_id) if session_id else db.latest_open_session()
    return render_template(
        "rogue_admin/dashboard.html",
        sess=sess, boot=_dashboard_boot(sess, user),
        history_session_id=sess["id"] if sess else None,
        tv1_catalog=news_service.catalog(),
        history_sessions=db.list_sessions(),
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


# ─── CMS-011 独立难度档：三档均可查看、编辑并写审计 ────────────────
@app.route("/api/difficulty_profiles", methods=["GET"])
@role_required("teacher", "dreemar_admin")
def api_difficulty_profiles():
    return jsonify(ok=True, profiles=[dict(row) for row in db.list_difficulty_profiles()])


@app.route("/api/difficulty_profiles/<level>", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_update_difficulty_profile(level):
    data = request.get_json(silent=True) or {}
    try:
        before = db.get_difficulty_profile(level)
        fields = sm.validate_difficulty_profile(data)
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    profile = db.update_difficulty_profile(level, fields, session["user_id"])
    # 已使用该档的会话切换 tick 基准；其余数值在 apply_profile 时显式应用。
    for sess in db.active_sessions():
        if sess["difficulty"] == level:
            rt(sess["id"])["last_score_tick"] = time.time()
    db.write_audit(
        session["user_id"], session["username"], "difficulty_profile_update",
        "difficulty_profile", None,
        {"level": level, "before": {k: before[k] for k in fields},
         "after": fields}, ip=request.remote_addr,
    )
    return jsonify(ok=True, profile=profile)


# ─── CMS-046 计分规则管理 + 确定性复算 ──────────────────────────────
@app.route("/api/score_rules", methods=["GET"])
@role_required("dreemar_admin", "teacher")
def api_list_score_rules():
    return jsonify(ok=True, rules=[dict(r) for r in db.list_score_rules()])


@app.route("/api/score_rules/<int:rule_id>", methods=["POST"])
@role_required("dreemar_admin")
def api_update_score_rule(rule_id):
    data = request.get_json(silent=True) or {}
    before = [r for r in db.list_score_rules() if r["id"] == rule_id]
    if not before:
        return jsonify(ok=False, error="rule not found"), 404
    try:
        db.update_score_rule(rule_id, delta=data.get("delta"),
                             enabled=data.get("enabled"),
                             cooldown_sec=data.get("cooldown_sec"))
    except (TypeError, ValueError):
        return jsonify(ok=False, error="delta and cooldown must be numbers"), 400
    if "enabled" in data and not isinstance(data["enabled"], (bool, int)):
        return jsonify(ok=False, error="enabled must be boolean"), 400
    db.write_audit(session["user_id"], session["username"], "score_rule_update",
                   "score_rule", rule_id,
                   {"before": before[0]["delta"], "after": data.get("delta")},
                   ip=request.remote_addr)
    return jsonify(ok=True)


@app.route("/api/sessions/<int:session_id>/recompute_scores")
@role_required("dreemar_admin", "teacher")
def api_recompute_scores(session_id):
    """CMS-046 确定性复算：给定事件序列，结果确定（不依赖时间/随机）。"""
    if not db.get_session(session_id):
        return jsonify(ok=False, error="session not found"), 404
    result = scoring_service.audit_score_consistency(
        session_id, RED_ATTACKS, BLUE_DEFENCES)
    return jsonify(ok=True, **result)


# ─── CMS-056/057/058/059 报告导出（CSV + 打印 HTML，气隙无 reportlab）──
def _report_access_guard(session_id):
    if not db.get_session(session_id):
        return "notfound"
    if session["role"] not in STAFF_ROLES and not db.get_participant(
            session_id, session["user_id"]):
        return "forbidden"
    return None


@app.route("/report/<int:session_id>/export.csv")
@login_required
def report_export_csv(session_id):
    guard = _report_access_guard(session_id)
    if guard == "notfound":
        return jsonify(ok=False, error="session not found"), 404
    if guard == "forbidden":
        return jsonify(ok=False, error="forbidden"), 403
    csv_text = reporting.report_to_csv(session_id)
    db.write_audit(session["user_id"], session["username"], "report_export_csv",
                   "session", session_id, ip=request.remote_addr)
    return Response(csv_text, mimetype="text/csv; charset=utf-8", headers={
        "Content-Disposition": f"attachment; filename=report_{session_id}.csv"})


@app.route("/report/<int:session_id>/export.html")
@login_required
def report_export_html(session_id):
    guard = _report_access_guard(session_id)
    if guard == "notfound":
        return jsonify(ok=False, error="session not found"), 404
    if guard == "forbidden":
        return jsonify(ok=False, error="forbidden"), 403
    html = reporting.report_to_html(session_id)
    db.write_audit(session["user_id"], session["username"], "report_export_print",
                   "session", session_id, ip=request.remote_addr)
    return Response(html, mimetype="text/html; charset=utf-8")


@app.route("/api/sessions/<int:session_id>/report_data")
@login_required
def api_report_data(session_id):
    guard = _report_access_guard(session_id)
    if guard == "notfound":
        return jsonify(ok=False, error="session not found"), 404
    if guard == "forbidden":
        return jsonify(ok=False, error="forbidden"), 403
    return jsonify(ok=True, report=reporting.to_jsonable(reporting.build_report(session_id)))


# ─── CMS-055 可选五段计时（默认关闭，不覆盖蓝方有效清除）────────────
@app.route("/api/sessions/<int:session_id>/five_stage", methods=["GET", "POST"])
@role_required("teacher", "dreemar_admin")
def api_five_stage(session_id):
    sess = db.get_session(session_id)
    if not sess:
        return jsonify(ok=False, error="session not found"), 404
    user = current_user()
    if request.method == "POST":
        enabled = 1 if (request.get_json(silent=True) or {}).get("enabled") else 0
        db.set_config("five_stage_timer_enabled", str(enabled), updated_by=user["id"])
        db.write_audit(user["id"], user["username"], "five_stage_toggle",
                       "config", None, {"enabled": enabled}, ip=request.remote_addr)
    enabled = bool(db.get_config("five_stage_timer_enabled", 0))
    state = db.get_state(session_id)
    planned = (sess["time_limit_minutes"] or 0) * 60
    elapsed = db.session_age_seconds(session_id) or 0
    stage = five_stage.effective_stage(sess, state, elapsed, planned) if enabled else None
    return jsonify(ok=True, enabled=enabled, stage=stage,
                   elapsed_seconds=elapsed, planned_seconds=planned)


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
    db.write_audit(session["user_id"], session["username"], "user_create", "user", user_id,
                   {"username": username, "role": role}, ip=request.remote_addr)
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
    db.set_password(user_id, password)  # 轮换 token，旧会话失效（CMS-004）
    db.write_audit(session["user_id"], session["username"], "password_reset", "user", user_id,
                   {"target": target["username"]}, ip=request.remote_addr)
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
    db.set_password(session["user_id"], new)  # 旧凭证失效
    db.write_audit(session["user_id"], session["username"], "self_password_change", "user",
                   session["user_id"], ip=request.remote_addr)
    # 用新令牌刷新当前会话，避免本人被立即登出
    fresh = db.get_user(session["user_id"])
    session["token"] = fresh["session_token"]
    session["last_seen"] = time.time()
    return jsonify(ok=True)


@app.route("/account")
@login_required
def account():
    return render_template("account.html")


@app.route("/api/users/<int:user_id>/disable", methods=["POST"])
@role_required("dreemar_admin", "teacher")
def api_set_user_disabled(user_id):
    """CMS-003 停用/启用账号。停用后该账号无法登录、既有会话失效。"""
    target = db.get_user(user_id)
    if not target:
        return jsonify(ok=False, error="user not found")
    if target["username"] == "ari":
        return jsonify(ok=False, error="ARI is a system account")
    if target["role"] == "dreemar_admin" and session["role"] != "dreemar_admin":
        return jsonify(ok=False, error="only a Dreemar Admin can disable admin accounts")
    data = request.get_json(silent=True) or {}
    disabled = bool(data.get("disabled", True))
    db.set_user_disabled(user_id, disabled)
    db.write_audit(session["user_id"], session["username"],
                   "user_disable" if disabled else "user_enable", "user", user_id,
                   {"target": target["username"]}, ip=request.remote_addr)
    return jsonify(ok=True, is_disabled=disabled)


@app.route("/api/users/<int:user_id>/profile", methods=["POST"])
@role_required("dreemar_admin", "teacher")
def api_edit_user_profile(user_id):
    """CMS-003 编辑账号资料（显示名）。"""
    target = db.get_user(user_id)
    if not target:
        return jsonify(ok=False, error="user not found")
    data = request.get_json(silent=True) or {}
    display_name = (data.get("display_name") or "").strip()
    db.update_user_profile(user_id, display_name or None)
    db.write_audit(session["user_id"], session["username"], "user_profile_update", "user",
                   user_id, {"target": target["username"]}, ip=request.remote_addr)
    return jsonify(ok=True)


@app.route("/api/users/<int:user_id>/role", methods=["POST"])
@role_required("dreemar_admin")
def api_change_user_role(user_id):
    """CMS-003 权限（角色）变更，仅 Dreemar Admin 可执行。"""
    target = db.get_user(user_id)
    if not target:
        return jsonify(ok=False, error="user not found")
    if target["username"] == "ari":
        return jsonify(ok=False, error="ARI is a system account")
    data = request.get_json(silent=True) or {}
    role = data.get("role") or ""
    if role not in db.ROLES:
        return jsonify(ok=False, error="invalid role")
    old_role = target["role"]
    db.update_user_role(user_id, role)
    db.write_audit(session["user_id"], session["username"], "user_role_change", "user", user_id,
                   {"target": target["username"], "from": old_role, "to": role},
                   ip=request.remote_addr)
    return jsonify(ok=True, role=role)


@app.route("/api/admin/retention", methods=["POST"])
@role_required("dreemar_admin")
def api_retention_cleanup():
    """CMS-005 按保留策略删除训练记录（账号与审计保留），全程留痕。"""
    data = request.get_json(silent=True) or {}
    try:
        if "retention_days" in data:
            days = int(data["retention_days"])
            if days < 1:
                return jsonify(ok=False, error="retention_days must be >= 1")
            db.set_config("retention_days", days, updated_by=session["user_id"])
            db.write_audit(session["user_id"], session["username"], "retention_policy_change",
                           "config", None, {"retention_days": days}, ip=request.remote_addr)
        session_id = data.get("session_id")
        if session_id is not None:
            session_id = int(session_id)
            affected = db.delete_training_records(session_id=session_id,
                                                  actor_id=session["user_id"])
        else:
            affected = db.delete_training_records(
                older_than_days=db.get_config("retention_days", 180),
                actor_id=session["user_id"])
    except (TypeError, ValueError) as exc:
        return jsonify(ok=False, error=str(exc)), 400
    db.write_audit(session["user_id"], session["username"], "training_records_delete",
                   "training", None, {"affected_sessions": affected},
                   ip=request.remote_addr)
    return jsonify(ok=True, affected_sessions=affected,
                   retention_days=db.get_config("retention_days", 180))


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
    db.write_audit(session["user_id"], session["username"], "user_delete", "user", user_id,
                   {"target": target["username"], "role": target["role"]},
                   ip=request.remote_addr)
    db.delete_user(user_id)
    return jsonify(ok=True)


# ─── CMS-061 备份 / 恢复（仅管理员）─────────────────────────────────
@app.route("/api/admin/backup", methods=["POST"])
@role_required("dreemar_admin")
def api_admin_backup():
    dest = system_service.backup_database()
    db.write_audit(session["user_id"], session["username"], "backup_create",
                   "database", None, {"file": str(dest)}, ip=request.remote_addr)
    return jsonify(ok=True, file=str(dest), filename=dest.name)


@app.route("/api/admin/backups", methods=["GET"])
@role_required("dreemar_admin")
def api_admin_list_backups():
    d = system_service.BACKUP_DIR
    files = sorted([f.name for f in d.glob("cms_backup_*.db")]) if d.exists() else []
    return jsonify(ok=True, backups=files)


@app.route("/api/admin/restore", methods=["POST"])
@role_required("dreemar_admin")
def api_admin_restore():
    data = request.get_json(silent=True) or {}
    name = (data.get("filename") or "").strip()
    # 防路径穿越：仅允许 backups 目录内的 .db 文件名
    if not name or "/" in name or "\\" in name or ".." in name or not name.endswith(".db"):
        return jsonify(ok=False, error="invalid backup filename"), 400
    path = system_service.BACKUP_DIR / name
    if not path.exists():
        return jsonify(ok=False, error="backup not found"), 404
    ok, msg = system_service.restore_database(path, actor_id=session["user_id"])
    if not ok:
        return jsonify(ok=False, error=msg), 400
    return jsonify(ok=True, message=msg)


# ─── CMS-062 不可篡改审计：校验链 + 授权导出 ─────────────────────────
@app.route("/api/admin/audit/verify", methods=["GET"])
@role_required("dreemar_admin")
def api_admin_audit_verify():
    ok, broken = db.verify_audit_chain()
    return jsonify(ok=True, chain_valid=ok, broken_id=broken)


@app.route("/api/admin/audit/export", methods=["GET"])
@role_required("dreemar_admin")
def api_admin_audit_export():
    import csv as _csv
    import io as _io
    rows = db.export_audit()
    buf = _io.StringIO()
    if rows:
        w = _csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    db.write_audit(session["user_id"], session["username"], "audit_export",
                   "audit_log", None, {"rows": len(rows)}, ip=request.remote_addr)
    return Response("﻿" + buf.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=audit_log.csv"})


# ─── CMS-063 统一服务配置管理（密项脱敏，写审计）─────────────────────
@app.route("/api/admin/config", methods=["GET", "POST"])
@role_required("dreemar_admin")
def api_admin_config():
    if request.method == "GET":
        return jsonify(ok=True, config=db.list_config(include_secrets=False))
    data = request.get_json(silent=True) or {}
    key = (data.get("key") or "").strip()
    if not key:
        return jsonify(ok=False, error="config key is required"), 400
    value = data.get("value")
    is_secret = bool(data.get("is_secret"))
    # 密钥永不回显明文：仅写，读取走 list_config(脱敏)
    db.set_config(key, value, updated_by=session["user_id"], is_secret=is_secret)
    db.write_audit(session["user_id"], session["username"], "config_update",
                   "config", None,
                   {"key": key, "is_secret": is_secret,
                    "value": ("********" if is_secret else value)},
                   ip=request.remote_addr)
    return jsonify(ok=True, key=key)


# ─── CMS-064 Web 诊断视图（脱敏）────────────────────────────────────
@app.route("/api/admin/diagnostics", methods=["GET"])
@role_required("dreemar_admin")
def api_admin_diagnostics():
    return jsonify(ok=True, diagnostics=system_service.diagnostics())


# ─── CMS-068 ARI 未来接口占位（无 live ARI）─────────────────────────
_ari_placeholder = system_service.AriAdapterPlaceholder()


@app.route("/api/admin/ari/contract", methods=["GET"])
@role_required("dreemar_admin", "teacher")
def api_ari_contract():
    return jsonify(ok=True, mode=_ari_placeholder.MODE,
                   contract=_ari_placeholder.describe_contract())


@app.route("/api/admin/ari/suggest", methods=["POST"])
@role_required("dreemar_admin")
def api_ari_suggest():
    data = request.get_json(silent=True) or {}
    result = _ari_placeholder.suggest(data.get("session_id"), data.get("context"))
    return jsonify(ok=True, result=result)


# ─── CMS-069~071 授权适配器、模拟回放与 Unity 状态恢复 ──────────────
def _adapter_call(callback, *args, **kwargs):
    try:
        result = callback(*args, **kwargs)
        return jsonify(result), 200
    except (authority.IncidentValidationError, authority.IncidentAuthorizationError,
            authority.IncidentSessionError) as exc:
        return incident_http_error(exc)


@app.route("/api/adapters/tlr/events", methods=["POST"])
def api_authorised_tlr_event():
    """独立 HMAC 输入，不依赖 CMS 登录 Cookie，也不修改旧网关。"""
    result = _adapter_call(tlr_adapter.receive_http, request)
    if result[1] == 200:
        body = result[0].get_json()
        publish_authority_snapshot(body["snapshot"]["sessionId"],
                                   authority.snapshot(body["snapshot"]["sessionId"]))
    return result


@app.route("/api/adapters/tlr/configuration", methods=["GET"])
@role_required("dreemar_admin", "teacher")
def api_tlr_configuration():
    return jsonify(ok=True, configuration=tlr_adapter.configuration_matrix())


@app.route("/api/sessions/<int:session_id>/simulator/events", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_simulator_event(session_id):
    data = request.get_json(silent=True) or {}
    data.update(sessionId=session_id, source="simulator", origin="mock", authenticated=True)
    data["metadata"] = {**(data.get("metadata") or {}), "triggeredBy": current_user()["username"]}
    result = _adapter_call(authority.ingest, data)
    if result[1] == 200:
        result[0].get_json()  # validate serialisation before broadcasting
        publish_authority_snapshot(session_id, authority.snapshot(session_id))
    return result


@app.route("/api/sessions/<int:session_id>/authority/events", methods=["POST"])
@role_required("teacher", "dreemar_admin", "rogue_admin")
def api_authority_override(session_id):
    """教师/Rogue 控制台统一入口；教师锁、释放和暂停均由 authority 仲裁。"""
    user = current_user()
    data = request.get_json(silent=True) or {}
    data["sessionId"] = session_id
    data["source"] = "teacher" if user["role"] in ("teacher", "dreemar_admin") else "rogue"
    data["origin"] = "manual"
    data["actorId"] = user["id"]
    data["eventId"] = data.get("eventId") or f"control-{session_id}-{user['id']}-{time.time_ns()}"
    result = _adapter_call(authority.ingest, data, actor=user)
    body = result[0].get_json()
    if body.get("outcome") in ("rejected_lock", "rejected_session", "rejected_conflict"):
        return result[0], 409
    if result[1] == 200:
        publish_authority_snapshot(session_id, authority.snapshot(session_id))
    return result


@app.route("/api/sessions/<int:session_id>/tv1/catalog", methods=["GET"])
@role_required("teacher", "dreemar_admin", "rogue_admin")
def api_tv1_catalog(session_id):
    return jsonify(ok=True, channel="TV1", clips=news_service.catalog())


@app.route("/api/sessions/<int:session_id>/tv1/queue", methods=["GET"])
@role_required("teacher", "dreemar_admin", "rogue_admin")
def api_tv1_queue(session_id):
    return jsonify(ok=True, queue=news_service.queue_snapshot(session_id))


@app.route("/api/sessions/<int:session_id>/tv1/manual", methods=["POST"])
@role_required("teacher", "dreemar_admin", "rogue_admin")
def api_tv1_manual(session_id):
    data = request.get_json(silent=True) or {}
    try:
        cue, created = news_service.manual(session_id, data.get("scenario"), data.get("level"),
                                          current_user(), cue_id=data.get("cueId"))
    except news_service.NewsValidationError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    queue = news_service.queue_snapshot(session_id)
    publish_news_queue(session_id, queue)
    return jsonify(ok=True, created=created, cue=cue, queue=queue)


@app.route("/api/sessions/<int:session_id>/tv1/stop", methods=["POST"])
@role_required("teacher", "dreemar_admin", "rogue_admin")
def api_tv1_stop(session_id):
    reason = (request.get_json(silent=True) or {}).get("reason", "operator stop")
    cue = news_service.stop(session_id, current_user(), reason=reason)
    queue = news_service.queue_snapshot(session_id)
    publish_news_queue(session_id, queue)
    return jsonify(ok=True, stoppedCue=cue["cueId"] if cue else None, queue=queue)


@app.route("/api/sessions/<int:session_id>/tv1/replay", methods=["POST"])
@role_required("teacher", "dreemar_admin", "rogue_admin")
def api_tv1_replay(session_id):
    cue_id = (request.get_json(silent=True) or {}).get("cueId")
    try:
        cue = news_service.replay(session_id, cue_id, current_user())
    except news_service.NewsValidationError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    queue = news_service.queue_snapshot(session_id)
    publish_news_queue(session_id, queue)
    return jsonify(ok=True, cue=cue, queue=queue)


@app.route("/api/sessions/<int:session_id>/simulator/replay", methods=["GET"])
@role_required("teacher", "dreemar_admin", "rogue_admin")
def api_simulator_replay(session_id):
    if not db.get_session(session_id):
        return jsonify(ok=False, error="session not found"), 404
    return jsonify(ok=True, origin="mock", results=authority.replay_results(session_id),
                   snapshot=authority.snapshot(session_id))


@app.route("/api/unity/sessions/<int:session_id>/snapshot", methods=["GET", "POST"])
def api_unity_snapshot(session_id):
    """受本地 viewer token 保护；只呈现状态，不在恢复时重放攻击或新闻。"""
    if not tlr_adapter.authorise_viewer(request):
        return jsonify(ok=False, error="valid viewer token is required"), 403
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        return _adapter_call(tlr_adapter.acknowledge_poll, session_id,
                             data.get("deviceId"), data.get("epoch"),
                             data.get("clientVersions"))
    data = request.args
    return jsonify(tlr_adapter.snapshot_for_recovery(session_id, device_id=data.get("deviceId")))


@app.route("/api/unity/sessions/<int:session_id>/news/ack", methods=["POST"])
def api_unity_news_ack(session_id):
    if not tlr_adapter.authorise_viewer(request):
        return jsonify(ok=False, error="valid viewer token is required"), 403
    data = request.get_json(silent=True) or {}
    try:
        return jsonify(news_service.acknowledge(session_id, data.get("cueId"),
                                               data.get("deviceId"), data.get("status"), data.get("epoch")))
    except news_service.NewsValidationError as exc:
        return jsonify(ok=False, error=str(exc)), 400


@app.route("/api/sessions/<int:session_id>/sync", methods=["GET", "POST"])
@role_required("dreemar_admin", "teacher", "rogue_admin")
def api_unity_sync(session_id):
    if request.method == "POST":
        return jsonify(ok=True, results=tlr_adapter.retry_pending(),
                       status=tlr_adapter.outbox_status(session_id))
    return jsonify(ok=True, status=tlr_adapter.outbox_status(session_id),
                   health=tlr_adapter.adapter_health(session_id))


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

    # CMS-011 难度 profile：未显式提供的数值参数按难度默认值填充
    profile = sm.get_difficulty_profile(difficulty)

    def _num(key, default, lo, hi, label):
        raw = data.get(key)
        if raw in (None, ""):
            return default, None
        try:
            v = int(raw)
        except (TypeError, ValueError):
            return None, f"{label} must be a number"
        if not lo <= v <= hi:
            return None, f"{label} must be {lo}-{hi}"
        return v, None

    max_targets, err = _num("max_simultaneous_targets",
                            profile["max_simultaneous_targets"], 1, 3, "max targets")
    if err: return jsonify(ok=False, error=err)
    tools, err = _num("tools_per_team", profile["tools_per_team"], 3, 11, "tools")
    if err: return jsonify(ok=False, error=err)
    security, err = _num("security_strength", profile["security_strength"], 1, 3, "security")
    if err: return jsonify(ok=False, error=err)
    recovery, err = _num("recovery_speed", profile["recovery_speed"], 1, 3, "recovery")
    if err: return jsonify(ok=False, error=err)
    ari_level, err = _num("ari_level", 1, 0, 2, "ARI level")
    if err: return jsonify(ok=False, error=err)

    hint_budget = data.get("hint_budget")
    if hint_budget in (None, ""):
        hint_budget = profile["hint_budget"]  # 难度默认提示预算
    else:
        try:
            hint_budget = int(hint_budget)
        except (TypeError, ValueError):
            return jsonify(ok=False, error="hint budget must be a number")
        if not 1 <= hint_budget <= 50:
            return jsonify(ok=False, error="hint budget must be 1-50 (or blank for unlimited)")

    # CMS-007/012/014 扩展字段校验
    try:
        ext = sm.validate_session_extensions(
            class_identifier=data.get("class_identifier"),
            scenario_type=data.get("scenario_type"),
            planned_red=data.get("planned_red"),
            planned_blue=data.get("planned_blue"),
            expiry_rule=data.get("expiry_rule", "end"),
            attack_frequency=data.get("attack_frequency"),
            attack_strength=data.get("attack_strength"),
            complication_trigger=data.get("complication_trigger"),
        )
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc))

    session_id = db.create_session(
        name, session["user_id"], difficulty, time_limit,
        max_targets, tools, security, recovery, hint_budget,
        class_identifier=ext.get("class_identifier"),
        scenario_type=ext.get("scenario_type"),
        planned_red=ext.get("planned_red"),
        planned_blue=ext.get("planned_blue"),
        expiry_rule=ext.get("expiry_rule", "end"),
        attack_frequency=ext.get("attack_frequency"),
        attack_strength=ext.get("attack_strength"),
        complication_trigger=ext.get("complication_trigger"),
    )
    db.update_session_params(session_id, ari_level=ari_level)
    db.write_audit(session["user_id"], session["username"], "session_create", "session",
                   session_id, {"name": name, "difficulty": difficulty, **ext},
                   ip=request.remote_addr)
    return jsonify(ok=True, session_id=session_id)


# ─── Session templates (CMS-015) ────────────────────────────────────
@app.route("/api/templates", methods=["GET", "POST"])
@role_required("teacher", "dreemar_admin")
def api_templates():
    """会话模板：保存/列出配置快照（不含任何学生身份信息）。"""
    if request.method == "GET":
        return jsonify(ok=True, templates=[dict(t) for t in db.list_session_templates()])
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify(ok=False, error="template name is required")
    # 仅快照会话配置白名单字段，显式排除参与者/学生身份
    payload = {k: data.get(k) for k in db.TEMPLATE_PARAM_KEYS if k in data}
    payload.setdefault("difficulty", data.get("difficulty", "medium"))
    template_id = db.create_session_template(name, payload, session["user_id"])
    db.write_audit(session["user_id"], session["username"], "template_create",
                   "session_template", template_id, {"name": name},
                   ip=request.remote_addr)
    return jsonify(ok=True, template_id=template_id)


@app.route("/api/templates/<int:template_id>", methods=["DELETE"])
@role_required("teacher", "dreemar_admin")
def api_delete_template(template_id):
    tpl = db.get_session_template(template_id)
    if not tpl:
        return jsonify(ok=False, error="template not found"), 404
    db.delete_session_template(template_id)
    db.write_audit(session["user_id"], session["username"], "template_delete",
                   "session_template", template_id, {"name": tpl["name"]},
                   ip=request.remote_addr)
    return jsonify(ok=True)


@app.route("/api/templates/<int:template_id>/instantiate", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_instantiate_template(template_id):
    """从模板新建会话：生成全新会话身份，不复制任何参与者（CMS-015）。"""
    tpl = db.get_session_template(template_id)
    if not tpl:
        return jsonify(ok=False, error="template not found"), 404
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip() or f"{tpl['name']} copy"
    payload = json.loads(tpl["payload"])
    try:
        ext = sm.validate_session_extensions(
            class_identifier=payload.get("class_identifier"),
            scenario_type=payload.get("scenario_type"),
            planned_red=payload.get("planned_red"),
            planned_blue=payload.get("planned_blue"),
            expiry_rule=payload.get("expiry_rule", "end"),
            attack_frequency=payload.get("attack_frequency"),
            attack_strength=payload.get("attack_strength"),
            complication_trigger=payload.get("complication_trigger"),
        )
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc))
    session_id = db.create_session(
        name, session["user_id"],
        difficulty=payload.get("difficulty", "medium"),
        time_limit_minutes=payload.get("time_limit_minutes"),
        max_simultaneous_targets=payload.get("max_simultaneous_targets", 3),
        tools_per_team=payload.get("tools_per_team", 11),
        security_strength=payload.get("security_strength", 2),
        recovery_speed=payload.get("recovery_speed", 2),
        hint_budget=payload.get("hint_budget"),
        class_identifier=ext.get("class_identifier"),
        scenario_type=ext.get("scenario_type"),
        planned_red=ext.get("planned_red"), planned_blue=ext.get("planned_blue"),
        expiry_rule=ext.get("expiry_rule", "end"),
        attack_frequency=ext.get("attack_frequency"),
        attack_strength=ext.get("attack_strength"),
        complication_trigger=ext.get("complication_trigger"),
    )
    if payload.get("ari_level") is not None:
        db.update_session_params(session_id, ari_level=payload["ari_level"])
    # 新会话无任何参与者，确认参与者表为空
    assert not db.list_participants(session_id)
    db.write_audit(session["user_id"], session["username"], "template_instantiate",
                   "session", session_id, {"from_template": template_id},
                   ip=request.remote_addr)
    return jsonify(ok=True, session_id=session_id)


def end_session(session_id, user=None):
    """Finalise a session — used by the End button and the countdown timer."""
    db.set_session_status(session_id, "ended")
    # 会话控制必须统一进入权威服务，结束时阻止所有场景的旧事件复活。
    authority_snapshot = authority.snapshot(session_id)
    for scenario, current in authority_snapshot["scenarios"].items():
        if current["level"] <= 0:
            continue
        result = authority.ingest({
            "eventId": f"system-end-{session_id}-{scenario}-{authority_snapshot['epoch']}-{time.time_ns()}",
            "sessionId": session_id, "scenario": scenario, "action": "CLEAR", "level": 0,
            "eventTime": authority.iso_utc(authority.utc_now()), "source": "system",
            "origin": "manual", "metadata": {"reason": "session ended or timer expiry"},
        })
        authority_snapshot = result["snapshot"]
    publish_authority_snapshot(session_id, authority_snapshot)
    state = db.get_state(session_id)
    winner = "red_win" if state["red_score"] >= 100 else "blue_win"
    db.log_event(session_id, user["id"] if user else None, "clear", "session_ended",
                 json.dumps({"winner": winner, "by": "trainer" if user else "timer"}))
    # CMS-048 双方结果公告补全：蓝方守住（红未破百）也发全局胜态公告
    if winner == "blue_win":
        text = ("DEFENCE HELD — the city survived the exercise. "
                "BLUE TEAM has won (red breach contained before 100).")
        gw.trigger_announcement(text, "LOW")
        emit_event(session_id, "announcement", {
            "text": text, "severity": "LOW", "user": "SYSTEM",
            "ts": time.strftime("%H:%M:%S")})
        emit_feed(session_id, "BLUE TEAM held the line — breach contained", "defence")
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
        return jsonify(ok=False, error="session not found"), 404
    if status not in ("waiting", "active", "paused", "ended"):
        return jsonify(ok=False, error="invalid status"), 400

    user = current_user()
    current = sess["status"]

    # 严格状态机校验（CMS-009/010）：非法转移 -> 409 + denied 审计
    try:
        sm.assert_transition(current, status)
    except sm.IllegalTransition as exc:
        db.write_audit(user["id"], user["username"], "session_transition_denied",
                       "session", session_id,
                       {"from": current, "to": status, "reason": exc.reason},
                       ip=request.remote_addr, result="denied")
        return jsonify(ok=False, error="illegal state transition",
                       detail=exc.reason, current_status=current), 409

    if status == "ended":
        end_session(session_id, user)
        return jsonify(ok=True, status="ended")

    db.set_session_status(session_id, status)

    # 暂停保留当前等级但冻结普通输入；恢复不重新触发攻击，只同步权威状态。
    if status in ("active", "paused"):
        publish_authority_snapshot(session_id, authority.snapshot(session_id))

    # 首次激活计时会话时武装倒计时；暂停/恢复保留剩余（ticker 仅在 active 倒数）
    if (status == "active" and sess["time_limit_minutes"]
            and sess["time_remaining_seconds"] is None):
        remaining = sess["time_limit_minutes"] * 60
        db.set_time_remaining(session_id, remaining)
        emit_event(session_id, "timer_update", {"remaining_seconds": remaining})

    db.log_event(session_id, user["id"], "severity_change", f"session_{status}")
    db.write_audit(user["id"], user["username"], "session_status_change", "session",
                   session_id, {"from": current, "to": status}, ip=request.remote_addr)
    emit_feed(session_id, f"Session {status}", "system", user)
    emit_event(session_id, "session_status", {"status": status, "stage": status})
    return jsonify(ok=True, status=status)


@app.route("/api/sessions/<int:session_id>/reset", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_session_reset(session_id):
    """CMS-010 显式复位：清除运行态/计分/事件，回到 waiting，绝不自动触发。"""
    sess = db.get_session(session_id)
    if not sess:
        return jsonify(ok=False, error="session not found"), 404
    user = current_user()
    # 复位只由权威服务开启一个新纪元，旧报告/事件完整保留。
    db.reset_scenario_state(session_id)
    authority_snapshot = authority.reset_authority(session_id)
    db.set_session_status(session_id, "waiting")
    db.execute("UPDATE sessions SET time_remaining_seconds = NULL, "
               "started_at = NULL, ended_at = NULL WHERE id = ?", (session_id,))
    with _runtime_lock:
        _runtime.pop(session_id, None)
    _overdue_warned.discard(session_id)
    _countdown_warned.discard(session_id)
    db.log_event(session_id, user["id"], "clear", "session_reset",
                 json.dumps({"from_status": sess["status"]}))
    db.write_audit(user["id"], user["username"], "session_reset", "session", session_id,
                   {"from_status": sess["status"]}, ip=request.remote_addr)
    emit_feed(session_id, "Session reset to waiting room", "system", user)
    emit_event(session_id, "session_status", {"status": "waiting", "stage": "waiting"})
    emit_scores(session_id)
    emit_event(session_id, "authoritative_snapshot", authority_snapshot)
    return jsonify(ok=True, status="waiting")


def _guard_lobby(session_id, action):
    """CMS-009 等候室守卫：非 active 会话的玩法动作一律 409。返回错误响应或 None。"""
    sess = db.get_session(session_id)
    if not sess:
        return jsonify(ok=False, error="session not found"), 404
    try:
        sm.assert_lobby_guard(sess["status"], action)
    except sm.IllegalTransition as exc:
        user = current_user()
        if user:
            db.write_audit(user["id"], user["username"], "lobby_action_denied",
                           "session", session_id, {"action": action,
                           "status": sess["status"]}, ip=request.remote_addr,
                           result="denied")
        return jsonify(ok=False, error="session not active",
                       detail=exc.reason, current_status=sess["status"]), 409
    return None


@app.route("/api/sessions/<int:session_id>/extend", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_session_extend(session_id):
    """CMS-012 对 freeze 规则下到期暂停的会话授予一次性宽限，恢复 active。"""
    sess = db.get_session(session_id)
    if not sess:
        return jsonify(ok=False, error="session not found"), 404
    if (sess["expiry_rule"] or "end") != "freeze":
        return jsonify(ok=False, error="grace extension only applies to freeze-rule sessions"), 400
    if sess["status"] != "paused":
        return jsonify(ok=False, error="session must be paused (expired) to extend"), 409
    decision = sm.apply_expiry_rule(sess, grant_extension=True)
    db.set_time_remaining(session_id, decision["remaining_seconds"])
    db.set_session_status(session_id, "active")
    user = current_user()
    db.log_event(session_id, user["id"], "severity_change", "expiry_grace_extended",
                 json.dumps({"seconds": decision["remaining_seconds"]}))
    db.write_audit(user["id"], user["username"], "session_grace_extend", "session",
                   session_id, {"seconds": decision["remaining_seconds"]},
                   ip=request.remote_addr)
    _overdue_warned.discard(session_id)
    _countdown_warned.discard(session_id)
    emit_event(session_id, "timer_update",
               {"remaining_seconds": decision["remaining_seconds"]})
    emit_event(session_id, "session_status", {"status": "active", "stage": "active"})
    emit_feed(session_id, "Grace extension granted — session resumed", "system", user)
    return jsonify(ok=True, remaining_seconds=decision["remaining_seconds"])


@app.route("/api/sessions/<int:session_id>/lobby")
@login_required
def api_session_lobby(session_id):
    """CMS-009 等候室轮询：返回会话状态、参与者名单与是否可进入玩法。"""
    sess = db.get_session(session_id)
    if not sess:
        return jsonify(ok=False, error="session not found"), 404
    participants = []
    for p in db.list_participants(session_id):
        u = db.get_user(p["user_id"])
        participants.append({
            "user_id": p["user_id"], "team": p["team"],
            "name": (u["display_name"] if u and u["display_name"]
                     else (u["username"] if u else None)),
        })
    return jsonify(ok=True, status=sess["status"], can_play=sess["status"] == "active",
                   participants=participants,
                   class_identifier=sess["class_identifier"],
                   scenario_type=sess["scenario_type"])


# ─── 任务简报（CMS-016）────────────────────────────────────────────
BRIEFING_FIELDS = ("objectives", "sectors", "phases", "constraints", "tools", "progress")


@app.route("/api/sessions/<int:session_id>/briefing/<team>", methods=["GET", "POST"])
@login_required
def api_briefing(session_id, team):
    """结构化任务简报：教师/Rogue 写，红/蓝队读自己队伍的简报。"""
    if team not in ("red", "blue"):
        return jsonify(ok=False, error="team must be red or blue"), 400
    sess = db.get_session(session_id)
    if not sess:
        return jsonify(ok=False, error="session not found"), 404

    if request.method == "GET":
        # 学生只能读自己队伍；教职工可读全部
        if session["role"] in ("red_team", "blue_team"):
            part = db.get_participant(session_id, session["user_id"])
            if not part or part["team"] != team:
                return jsonify(ok=False, error="forbidden — not your team briefing"), 403
        b = db.get_briefing(session_id, team)
        return jsonify(ok=True, briefing=b)

    # 写：仅教职工
    if session["role"] not in ("teacher", "dreemar_admin", "rogue_admin"):
        return jsonify(ok=False, error="forbidden"), 403
    data = request.get_json(silent=True) or {}
    payload = {k: data.get(k, []) for k in BRIEFING_FIELDS}
    db.upsert_briefing(session_id, team, payload, updated_by=session["user_id"])
    db.write_audit(session["user_id"], session["username"], "briefing_update",
                   "session", session_id, {"team": team}, ip=request.remote_addr)
    emit_event(session_id, "briefing_updated", {"team": team},
               channel=team)
    return jsonify(ok=True, briefing=db.get_briefing(session_id, team))


# ─── 蓝队 10 点位基础设施视图（CMS-022）────────────────────────────
@app.route("/api/sessions/<int:session_id>/infrastructure")
@login_required
def api_infrastructure(session_id):
    """双场景 10 点位（W1–W5/P1–P5）健康总览；B 类阶段来源标注 mock。"""
    if not db.get_session(session_id):
        return jsonify(ok=False, error="session not found"), 404
    sites = db.site_health_overview(session_id)
    compromised = sum(1 for s in sites if s["status"] == "compromised")
    under = sum(1 for s in sites if s["status"] == "under_attack")
    state = db.get_state(session_id)
    sess = db.get_session(session_id)
    return jsonify(ok=True, sites=sites,
                   summary={"total": len(sites), "compromised": compromised,
                            "under_attack": under, "secure": len(sites) - compromised - under,
                            "power_status": state["power_status"],
                            "water_status": state["water_status"]},
                   origin="mock",
                   security_strength=sess["security_strength"],
                   patch_remaining_seconds=max(0, int(rt(session_id)["patch_until"] - time.time())),
                   patch_duration_seconds=sess["patch_duration_seconds"] or db.get_config("patch_duration_seconds", 30))


# ─── CMS-027 逐人在线状态与最近活动（支持 10 人名单）────────
@app.route("/api/sessions/<int:session_id>/oversight")
@role_required("teacher", "dreemar_admin", "rogue_admin")
def api_oversight(session_id):
    if not db.get_session(session_id):
        return jsonify(ok=False, error="session not found"), 404
    online = online_user_ids(session_id)
    roster = db.oversight_roster(session_id, online)
    return jsonify(ok=True, roster=roster,
                   online_count=len(online), total=len(roster))


# ─── CMS-028 教师战斗总览：阶段/攻防/健康/威胁/防护/计时/提示/公告/分数 ──
@app.route("/api/sessions/<int:session_id>/battle_overview")
@role_required("teacher", "dreemar_admin", "rogue_admin")
def api_battle_overview(session_id):
    sess = db.get_session(session_id)
    if not sess:
        return jsonify(ok=False, error="session not found"), 404
    authoritative = authority.snapshot(session_id)
    state = db.get_state(session_id)
    sites = db.site_health_overview(session_id)
    compromised = sum(1 for s in sites if s["status"] == "compromised")
    under = sum(1 for s in sites if s["status"] == "under_attack")
    r = rt(session_id)
    return jsonify(ok=True, origin="mock", overview={
        "session_id": session_id,
        "status": sess["status"],
        "stage": sess["status"],
        "difficulty": sess["difficulty"],
        "time_remaining_seconds": sess["time_remaining_seconds"],
        "red_score": state["red_score"],
        "blue_score": state["blue_score"],
        "severity": state["severity"],
        "active_attack": state["active_attack"],
        "active_complication": state["target_availability"],
        "power_status": state["power_status"],
        "water_status": state["water_status"],
        "sites": sites,
        "threats": {"compromised": compromised, "under_attack": under,
                    "secure": len(sites) - compromised - under},
        "patch_remaining_seconds": max(0, int(r["patch_until"] - time.time())),
        "patch_duration_seconds": sess["patch_duration_seconds"] or db.get_config("patch_duration_seconds", 30),
        "security_strength": sess["security_strength"],
        "epoch": authoritative["epoch"],
        "authoritative_scenarios": authoritative["scenarios"],
        "authoritative_sites": authoritative["sites"],
        "hints_given": db.count_events(session_id, "hint"),
        "hint_budget": sess["hint_budget"],
        "announcements": db.count_events(session_id, "announcement"),
        "online_count": len(online_user_ids(session_id)),
    })


# ─── CMS-031 逐事故批注（带审计关联，不可由应用层删除）────────────────
@app.route("/api/events/<int:event_id>/annotation", methods=["POST"])
@role_required("teacher", "dreemar_admin", "rogue_admin")
def api_annotate_event(event_id):
    data = request.get_json(silent=True) or {}
    note = (data.get("annotation") or "").strip()
    if not note:
        return jsonify(ok=False, error="annotation text is required")
    event = db.get_event(event_id)
    if not event:
        return jsonify(ok=False, error="event not found"), 404
    user = current_user()
    updated = db.annotate_event(event_id, note, user["id"])
    db.write_audit(user["id"], user["username"], "event_annotate",
                   "event", event_id,
                   {"session_id": event["session_id"], "annotation": note},
                   ip=request.remote_addr, session_id=event["session_id"])
    return jsonify(ok=True, annotation=updated["annotation"])


@app.route("/api/sessions/<int:session_id>/annotations")
@role_required("teacher", "dreemar_admin", "rogue_admin")
def api_list_annotations(session_id):
    if not db.get_session(session_id):
        return jsonify(ok=False, error="session not found"), 404
    rows = db.list_annotated_events(session_id)
    return jsonify(ok=True, annotations=[
        {"event_id": r["id"], "event_type": r["event_type"], "action": r["action"],
         "annotation": r["annotation"], "ts": r["ts"]} for r in rows])


# ─── CMS-032 约定新闻标题字段管理（不改源码即可编辑 + Socket 推送）──────
@app.route("/api/bulletin_fields", methods=["GET", "POST"])
@role_required("teacher", "dreemar_admin", "rogue_admin")
def api_bulletin_fields():
    if request.method == "GET":
        return jsonify(ok=True,
                       fields=[dict(r) for r in db.list_bulletin_fields()])
    data = request.get_json(silent=True) or {}
    key = (data.get("field_key") or "").strip()
    headline = (data.get("headline") or "").strip()
    if not key or not headline:
        return jsonify(ok=False, error="field_key and headline are required")
    user = current_user()
    db.upsert_bulletin_field(key, headline, user["id"])
    db.write_audit(user["id"], user["username"], "bulletin_field_update",
                   "bulletin_field", None, {"key": key, "headline": headline},
                   ip=request.remote_addr)
    # 即时推送到所有打开的会话仪表盘（TV1/042 数据源，本期仅网页）
    for sess in db.active_sessions():
        emit_event(sess["id"], "bulletin_field_updated",
                   {"field_key": key, "headline": headline})
    # CMS-040 新闻标题自动广播：broadcast=true 时同步到全局频道并落事件
    if data.get("broadcast"):
        for sess in db.active_sessions():
            db.log_event(sess["id"], user["id"], "announcement",
                         f"bulletin_{key}", headline)
            db.save_chat(sess["id"], user["id"], "global", f"📰 {headline}")
            emit_event(sess["id"], "announcement", {
                "text": headline, "severity": "LOW",
                "user": user["display_name"], "ts": time.strftime("%H:%M:%S")})
            emit_event(sess["id"], "chat_message", {
                "channel": "global", "user": user["display_name"],
                "role": user["role"], "message": f"📰 {headline}",
                "ts": time.strftime("%H:%M:%S")})
    return jsonify(ok=True, field_key=key, headline=headline)


@app.route("/api/bulletin_fields/<field_key>", methods=["DELETE"])
@role_required("teacher", "dreemar_admin")
def api_bulletin_field_delete(field_key):
    if not db.get_bulletin_field(field_key):
        return jsonify(ok=False, error="field not found"), 404
    user = current_user()
    db.delete_bulletin_field(field_key)
    db.write_audit(user["id"], user["username"], "bulletin_field_delete",
                   "bulletin_field", None, {"key": field_key},
                   ip=request.remote_addr)
    return jsonify(ok=True)


# ─── CMS-039 个人级私聊（教师/Rogue/管理员定向，带收件校验）────────────
@app.route("/api/sessions/<int:session_id>/direct_message", methods=["POST"])
@login_required
def api_direct_message(session_id):
    sess = db.get_session(session_id)
    if not sess:
        return jsonify(ok=False, error="session not found"), 404
    data = request.get_json(silent=True) or {}
    recipient_id = data.get("recipient_id")
    message = (data.get("message") or "").strip()[:500]
    if not recipient_id or not message:
        return jsonify(ok=False, error="recipient_id and message are required")
    recipient = db.get_user(recipient_id)
    if not recipient:
        return jsonify(ok=False, error="recipient not found"), 404
    user = current_user()
    role = user["role"]
    # 收件校验：学生只能给教职工发；教职工可发给会话内任何人
    if role not in STAFF_ROLES:
        if recipient["role"] not in STAFF_ROLES:
            return jsonify(ok=False, error="students may only message staff"), 403
        if not db.get_participant(session_id, user["id"]):
            return jsonify(ok=False, error="not a session member"), 403
    else:
        # 教职工给学生发私聊，对方须是本会话成员
        if recipient["role"] not in STAFF_ROLES and not db.get_participant(
                session_id, recipient_id):
            return jsonify(ok=False, error="recipient is not in this session"), 403
    db.save_chat(session_id, user["id"], "direct", message,
                 recipient_id=recipient_id, delivery_status="delivered")
    db.write_audit(user["id"], user["username"], "direct_message",
                   "chat_message", None,
                   {"session_id": session_id, "recipient_id": recipient_id},
                   ip=request.remote_addr, session_id=session_id)
    payload = {"channel": "direct", "from_id": user["id"],
               "user": user["display_name"], "role": role,
               "recipient_id": recipient_id, "message": message,
               "ts": time.strftime("%H:%M:%S")}
    # 仅投递到收发双方的个人房间（私聊不入队伍/全局房间）
    for uid in (user["id"], recipient_id):
        socketio.emit("direct_message", payload, room=f"user_{uid}")
    return jsonify(ok=True)


@app.route("/api/sessions/<int:session_id>/direct_messages/<int:peer_id>")
@login_required
def api_direct_thread(session_id, peer_id):
    if not db.get_session(session_id):
        return jsonify(ok=False, error="session not found"), 404
    user = current_user()
    peer = db.get_user(peer_id)
    if not peer:
        return jsonify(ok=False, error="peer not found"), 404
    # 仅允许界面中实际列出的收件人，避免通过遍历 id 读取其他私聊。
    if not any(r["id"] == peer_id for r in _direct_recipients(session_id, user)):
        return jsonify(ok=False, error="forbidden"), 403
    rows = db.direct_messages(session_id, user["id"], peer_id)
    return jsonify(ok=True, messages=[
        {"from_id": r["user_id"], "user": r["display_name"] or r["username"],
         "role": r["role"], "recipient_id": r["recipient_id"],
         "message": r["message"], "ts": r["ts"]} for r in rows])


# ─── CMS-041 通信历史：授权查询 + 投递状态（学生仅限本队/全局/自己私聊）──
@app.route("/api/sessions/<int:session_id>/chat_history")
@login_required
def api_chat_history(session_id):
    if not db.get_session(session_id):
        return jsonify(ok=False, error="session not found"), 404
    user = current_user()
    role = user["role"]
    if role in STAFF_ROLES:
        channels = None  # 教职工可见全部频道（含教师私有与私聊）
    else:
        part = db.get_participant(session_id, user["id"])
        if part is None:
            return jsonify(ok=False, error="not a participant of this session"), 403
        team = part["team"]
        # 学生可见 global + 本队 + direct（随后按收发双方过滤私聊）
        channels = ["global", "direct"] + ([team] if team in ("red", "blue") else [])
    rows = db.chat_history(session_id, channels)
    # 学生视角过滤掉不属于自己的私聊
    if role not in STAFF_ROLES:
        rows = [r for r in rows if r["channel"] != "direct"
                or r["user_id"] == user["id"]
                or r["recipient_id"] == user["id"]]
    return jsonify(ok=True, messages=[
        {"channel": r["channel"], "user": r["display_name"] or r["username"],
         "role": r["role"], "message": r["message"],
         "recipient_id": r["recipient_id"], "recipient_name": r["recipient_name"],
         "delivery_status": r["delivery_status"], "ts": r["ts"]}
        for r in rows])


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
        if "time_limit_minutes" in data:
            value = data["time_limit_minutes"]
            if value in (None, ""):
                updates["time_limit_minutes"] = None
            else:
                value = int(value)
                if not 1 <= value <= 600:
                    return jsonify(ok=False, error="time limit must be 1-600 minutes (or blank)")
                updates["time_limit_minutes"] = value
        if "patch_duration_seconds" in data:
            value = int(data["patch_duration_seconds"])
            if not 1 <= value <= 3600:
                return jsonify(ok=False, error="patch duration must be 1-3600 seconds")
            updates["patch_duration_seconds"] = value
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
        # CMS-007/014 扩展参数（枚举/范围统一走 session_state 校验）
        ext_keys = ("class_identifier", "scenario_type", "planned_red", "planned_blue",
                    "expiry_rule", "attack_frequency", "attack_strength",
                    "complication_trigger")
        if any(k in data for k in ext_keys):
            try:
                updates.update(sm.validate_session_extensions(
                    **{k: data[k] for k in ext_keys if k in data}))
            except ValueError as exc:
                return jsonify(ok=False, error=str(exc))
    except (TypeError, ValueError):
        return jsonify(ok=False, error="parameters must be numbers")
    if not updates:
        return jsonify(ok=False, error="nothing to update")

    db.update_session_params(session_id, **updates)
    if "difficulty" in updates:
        rt(session_id)["last_score_tick"] = 0.0
        profile = sm.get_difficulty_profile(updates["difficulty"])
        db.update_state(session_id, severity=profile["default_severity"])
    user = current_user()
    db.log_event(session_id, user["id"], "severity_change", "params_changed",
                 json.dumps(updates))
    emit_feed(session_id,
              "Scenario parameters updated: "
              + ", ".join(f"{k.replace('_', ' ')} → {v if v is not None else 'unlimited'}"
                          for k, v in updates.items()),
              "system", user)
    if "time_limit_minutes" in updates:
        # 调整时限按新总时长减去已进行的课堂时间，不把已消耗时间重置。
        elapsed = db.session_age_seconds(session_id)
        remaining = None if updates["time_limit_minutes"] is None else max(
            0, updates["time_limit_minutes"] * 60 - int(elapsed or 0))
        db.set_time_remaining(session_id, remaining)
        emit_event(session_id, "timer_update", {"remaining_seconds": remaining})
    emit_params(session_id)
    return jsonify(ok=True)


@app.route("/api/sessions/<int:session_id>/difficulty", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_session_difficulty(session_id):
    data = request.get_json(silent=True) or {}
    if not db.get_session(session_id):
        return jsonify(ok=False, error="session not found"), 404
    difficulty = data.get("difficulty")
    if difficulty not in ("easy", "medium", "hard"):
        return jsonify(ok=False, error="invalid difficulty")
    db.set_difficulty(session_id, difficulty)
    rt(session_id)["last_score_tick"] = 0.0
    user = current_user()
    applied = None
    profile = sm.get_difficulty_profile(difficulty)
    # CMS-011 apply_profile=true 时按难度 profile 重设可调参数
    if data.get("apply_profile"):
        profile = sm.get_difficulty_profile(difficulty)
        applied = {k: profile[k] for k in (
            "max_simultaneous_targets", "tools_per_team",
            "security_strength", "recovery_speed", "hint_budget")}
        db.update_session_params(session_id, **applied)
        db.update_state(session_id, severity=profile["default_severity"])
    emit_params(session_id)
    db.log_event(session_id, user["id"], "severity_change", f"difficulty_{difficulty}",
                 json.dumps({"apply_profile": bool(data.get("apply_profile")),
                             "applied": applied,
                             "default_severity": profile["default_severity"] if data.get("apply_profile") else None}))
    db.write_audit(user["id"], user["username"], "difficulty_change", "session", session_id,
                   {"difficulty": difficulty, "applied": applied}, ip=request.remote_addr)
    emit_feed(session_id, f"Difficulty set to {difficulty.upper()}", "system", user)
    return jsonify(ok=True, applied=applied)


@app.route("/api/sessions/<int:session_id>/assign", methods=["POST"])
@role_required("teacher", "dreemar_admin")
def api_assign(session_id):
    data = request.get_json(silent=True) or {}
    user_id = data.get("user_id")
    team = data.get("team")
    target = db.get_user(user_id) if user_id else None
    if not target:
        return jsonify(ok=False, error="user not found")
    actor = current_user()
    if team == "remove":
        db.remove_participant(session_id, user_id)
        db.write_audit(actor["id"], actor["username"], "participant_remove", "session",
                       session_id, {"user": target["username"]}, ip=request.remote_addr)
        # CMS-010 通知该用户旧房间/聊天范围失效
        emit_event(session_id, "team_reassigned",
                   {"user_id": user_id, "team": None})
        return jsonify(ok=True)
    if team not in db.TEAMS:
        return jsonify(ok=False, error="invalid team")
    previous = db.get_participant(session_id, user_id)
    old_team = previous["team"] if previous else None
    db.assign_participant(session_id, user_id, team)
    db.write_audit(actor["id"], actor["username"], "participant_reassign", "session",
                   session_id, {"user": target["username"], "from": old_team, "to": team},
                   ip=request.remote_addr)
    emit_feed(session_id,
              f"{target['display_name'] or target['username']} assigned to {team.upper()} team",
              "system")
    # CMS-010 强制该用户重订阅房间、刷新聊天/权限范围
    emit_event(session_id, "team_reassigned",
               {"user_id": user_id, "team": team, "old_team": old_team})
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
    rt(session_id)["red_won"] = red >= 100
    user = current_user()
    db.record_teacher_score_override(session_id, user["id"], red, blue)
    # CMS-062 分数变更须入不可篡改审计链
    db.write_audit(user["id"], user["username"], "score_adjust", "session",
                   session_id, {"red": red, "blue": blue}, ip=request.remote_addr,
                   session_id=session_id)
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


def patch_window_seconds(sess):
    """CMS-024 补丁时长解析：会话级覆盖 > 全局 app_config > 基线常量 30s。

    基线 30s 与既有玩法 1:1 保持；任何覆盖都必须为正整数。
    """
    try:
        override = sess["patch_duration_seconds"]
    except (IndexError, KeyError):
        override = None
    if override:
        return max(1, int(override))
    configured = db.get_config("patch_duration_seconds", PATCH_WINDOW)
    return max(1, int(configured or PATCH_WINDOW))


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
    red_delta, blue_delta, score_rule = scoring_service.attack_deltas(action, spec)
    attack_cooldown = scoring_service.action_cooldown(score_rule, ATTACK_COOLDOWN)
    r = rt(session_id)
    now = time.time()
    state = db.get_state(session_id)

    if not via_rogue:
        if action not in {t["action"] for t in allowed_tools(RED_TOOL_BUTTONS, sess)}:
            return {"ok": False, "error": "this tool is not available in this session"}
        last = r["cooldowns"].get(action, 0)
        if now - last < attack_cooldown:
            wait = int(attack_cooldown - (now - last)) + 1
            return {"ok": False, "error": f"cooldown — wait {wait}s"}
        if action in ("power_attack", "water_attack", "multi_attack") and now < r["patch_until"]:
            blocked_rule = db.get_score_rule("attack_blocked", "blue")
            db.log_scored_event(
                session_id, user["id"], "blocked", action, "blocked_by_patch",
                event_kind="attack_blocked",
                blue_delta=blocked_rule["delta"] if blocked_rule else 0,
                reason="Blocked attack applies attack_blocked rule",
            )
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

    severity = sm.get_difficulty_profile(sess["difficulty"])["default_severity"]
    updates = {}

    if action == "escalate":
        idx = SEVERITIES.index(state["severity"]) if state["severity"] in SEVERITIES else 0
        updates["severity"] = SEVERITIES[min(idx + 1, len(SEVERITIES) - 1)]
    # network_breach / disrupt_comms etc.: narrative only — score + log

    if action in ("power_attack", "water_attack", "multi_attack"):
        # start the passive-scoring clock from the moment the attack lands
        r["last_score_tick"] = now
        r["isolated"] = False

    if updates:
        db.update_state(session_id, **updates)

    authority_results = []
    authority_snapshot = None
    gateway_ok = True
    # 旧的 severity 仅保留计分/界面兼容；AR 等级只能来自统一权威服务。
    for scenario in (("POWER", "WATER") if action == "multi_attack" else
                     ("POWER",) if action == "power_attack" else
                     ("WATER",) if action == "water_attack" else ()):
        try:
            result = authority.ingest({
                "eventId": f"attack-{session_id}-{action}-{time.time_ns()}-{scenario}",
                "sessionId": session_id, "scenario": scenario, "action": "SET_LEVEL",
                "level": min(5, authority_snapshot["scenarios"][scenario]["level"] + 1)
                    if authority_snapshot else
                    min(5, authority.snapshot(session_id)["scenarios"][scenario]["level"] + 1),
                "eventTime": authority.iso_utc(authority.utc_now()),
                "source": "rogue" if via_rogue else "red", "actorId": user["id"],
                "origin": "manual", "metadata": {"action": action},
            }, actor=user)
        except (authority.IncidentValidationError, authority.IncidentAuthorizationError,
                authority.IncidentSessionError) as exc:
            return incident_http_error(exc)[0].get_json()
        authority_results.append(result)
        authority_snapshot = result["snapshot"]
        if not result["ok"]:
            return {"ok": False, "error": result["reason"], "outcome": result["outcome"],
                    "authoritative": authority_snapshot}
    if authority_results and all(item["outcome"] == "ignored_level" for item in authority_results):
        return {"ok": False, "error": "maximum Level 5 is already active",
                "outcome": "ignored_level", "authoritative": authority_snapshot}
    if authority_snapshot:
        sync_results = publish_authority_snapshot(session_id, authority_snapshot)
        gateway_ok = all(item["delivered"] for item in sync_results)

    db.log_scored_event(
        session_id, user["id"], "attack", action,
        {"severity": severity, "via_rogue": via_rogue, "gateway_ok": gateway_ok},
        event_kind=f"attack:{action}", red_delta=red_delta, blue_delta=blue_delta,
        reason=score_rule["note"] if score_rule else "Default attack catalogue delta",
    )

    state = emit_scores(session_id)
    emit_event(session_id, "attack_fired", {
        "action": action, "type": spec["label"], "severity": state["severity"],
        "user": user["display_name"], "ts": time.strftime("%H:%M:%S"),
    })
    who = "Rogue Admin" if via_rogue else user["display_name"]
    emit_feed(session_id, f"{spec['label']} launched by {who}", "attack")
    _check_red_win(session_id)

    result = {"ok": True, "red_score": state["red_score"], "blue_score": state["blue_score"],
              "authorityResults": authority_results, "authoritative": authority_snapshot}
    if not gateway_ok and action in ("power_attack", "water_attack", "multi_attack"):
        result["warning"] = "AR sync pending — CMS state is saved; presentation is not confirmed"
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
        r["isolated"] = False
    elif action == "patch_vulnerability":
        patch_secs = patch_window_seconds(sess)
        r["patch_until"] = time.time() + patch_secs
        emit_event(session_id, "patch_active", {"seconds": patch_secs})

    if updates:
        db.update_state(session_id, **updates)

    # 只有真正的缓解/清除动作改变权威场景；其余防守仍保持原计分与反馈。
    authority_snapshot = None
    if action in ("emergency_response", "restore_backup", "isolate_system", "recover_infra"):
        policy, decrease_by = authority.defence_policy()
        for scenario in authority.SCENARIOS:
            try:
                incident = authority.ingest({
                    "eventId": f"defence-{session_id}-{action}-{time.time_ns()}-{scenario}",
                    "sessionId": session_id, "scenario": scenario,
                    "action": "CLEAR" if action == "emergency_response" else "DEFEND",
                    "level": 0, "policy": policy, "decreaseBy": decrease_by,
                    "eventTime": authority.iso_utc(authority.utc_now()),
                    "source": "rogue" if via_rogue else "blue", "actorId": user["id"],
                    "origin": "manual", "metadata": {"action": action},
                }, actor=user)
            except (authority.IncidentValidationError, authority.IncidentAuthorizationError,
                    authority.IncidentSessionError) as exc:
                return incident_http_error(exc)[0].get_json()
            authority_snapshot = incident["snapshot"]
            if not incident["ok"]:
                return {"ok": False, "error": incident["reason"], "outcome": incident["outcome"],
                        "authoritative": authority_snapshot}
        sync_results = publish_authority_snapshot(session_id, authority_snapshot)
        gateway_ok = all(item["delivered"] for item in sync_results)

    mult_key = "recovery_speed" if action in RECOVERY_ACTIONS else "security_strength"
    mult = STRENGTH_MULT.get(sess[mult_key] or 2, 1.0)
    red_delta, blue_delta = scoring_service.defence_deltas(action, spec, mult)
    db.log_scored_event(
        session_id, user["id"], "defence", action,
        {"gateway_ok": gateway_ok, "mult": mult, "via_rogue": via_rogue},
        event_kind=f"defence:{action}", red_delta=red_delta, blue_delta=blue_delta,
        reason="Editable defence delta with documented strength/recovery multiplier",
    )

    state = emit_scores(session_id)
    emit_event(session_id, "defence_deployed", {
        "action": action, "label": spec["label"],
        "user": user["display_name"], "ts": time.strftime("%H:%M:%S"),
    })
    emit_feed(session_id, f"{spec['label']} by {user['display_name']}", "defence")

    result = {"ok": True, "red_score": state["red_score"], "blue_score": state["blue_score"],
              "label": spec["label"], "red_delta": red_delta, "blue_delta": blue_delta,
              "patch_seconds": patch_window_seconds(sess) if action == "patch_vulnerability" else 0,
              "mitigation": ("Power and Water were cleared" if action == "emergency_response" else
                             "Power and Water intensities were reduced" if action in ("restore_backup", "isolate_system", "recover_infra") else
                             "Scores updated; incident intensity unchanged by this action")}
    if not gateway_ok and authority_snapshot is not None:
        result["warning"] = "CMS saved the authoritative defence; AR presentation is not confirmed"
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
    blocked = _guard_lobby(sess["id"], "announce")
    if blocked:
        return blocked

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
    blocked = _guard_lobby(sess["id"], "hint")
    if blocked:
        return blocked

    if sess["hint_budget"] is not None:
        used = db.count_events(sess["id"], "hint")
        if used >= sess["hint_budget"]:
            return jsonify(ok=False,
                           error=f"hint budget exhausted ({used}/{sess['hint_budget']} used)")

    user = current_user()
    red_delta, blue_delta = scoring_service.hint_deltas(team)
    db.log_scored_event(
        sess["id"], user["id"], "hint", f"hint_{team}", message,
        event_kind="hint_issued", red_delta=red_delta, blue_delta=blue_delta,
        reason="Hint issued to authorised team; rule default is zero",
    )
    db.save_chat(sess["id"], user["id"], team, f"[HINT] {message}")
    emit_scores(sess["id"])
    _check_red_win(sess["id"])
    payload = {"team": team, "message": message,
               "from": user["display_name"], "ts": time.strftime("%H:%M:%S")}
    emit_event(sess["id"], "hint_sent", payload, channel=team)
    emit_event(sess["id"], "hint_sent", payload, channel="teacher_private")
    emit_event(sess["id"], "chat_message", {
        "channel": team, "user": user["display_name"], "role": user["role"],
        "message": f"[HINT] {message}", "ts": time.strftime("%H:%M:%S"),
    }, channel=team)
    emit_stats(sess["id"])
    # CMS-030 计数回显：已用提示数与预算，便于教师控件实时显示
    used = db.count_events(sess["id"], "hint")
    return jsonify(ok=True, hints_used=used,
                   hint_budget=sess["hint_budget"],
                   remaining=(None if sess["hint_budget"] is None
                              else max(0, sess["hint_budget"] - used)))


COMPLICATIONS = {
    "storm_warning": {
        "text": "SEVERE STORM WARNING — high winds approaching the city grid. Expect instability.",
        "severity": "MEDIUM", "vfx": None, "availability": "degraded",
    },
    "power_fluctuation": {
        "text": "POWER FLUCTUATION detected across the CBD feeder network. Crews investigating.",
        "severity": "MEDIUM", "vfx": "power", "availability": "degraded",
    },
    "network_failure": {
        "text": "NETWORK FAILURE — city communications degraded. Response times impacted.",
        "severity": "HIGH", "vfx": None, "availability": "offline",
    },
    "traffic_incident": {
        "text": "TRAFFIC CONTROL FAILURE — signals down across the city grid. Major congestion expected.",
        "severity": "MEDIUM", "vfx": None, "availability": "degraded",
    },
    "emergency_event": {
        "text": "CITY EMERGENCY DECLARED — all services moving to emergency response protocols.",
        "severity": "HIGH", "vfx": None, "availability": "offline",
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
    blocked = _guard_lobby(sess["id"], "complication")
    if blocked:
        return blocked

    spec = COMPLICATIONS[kind]
    user = current_user()
    gw.trigger_announcement(spec["text"], spec["severity"])
    if with_vfx and spec["vfx"] == "power":
        gw.fire_power_attack(spec["severity"])
    # CMS-034 持久化目标可用性状态变化（不只是公告）
    availability = spec.get("availability", "degraded")
    db.update_state(sess["id"], target_availability=availability,
                    active_complication=kind)
    db.log_event(sess["id"], user["id"], "announcement", f"complication_{kind}",
                 json.dumps({"text": spec["text"], "availability": availability}))
    emit_event(sess["id"], "announcement", {
        "text": spec["text"], "severity": spec["severity"],
        "user": "CITY ALERT", "ts": time.strftime("%H:%M:%S"),
    })
    emit_event(sess["id"], "complication_state", {
        "kind": kind, "availability": availability})
    emit_feed(sess["id"], f"Complication injected: {kind.replace('_', ' ')}", "announce")
    _announce_to_global_chat(sess["id"], user, spec["text"], spec["severity"])
    emit_stats(sess["id"])
    db.write_audit(user["id"], user["username"], "complication_inject",
                   "session", sess["id"], {"kind": kind, "availability": availability},
                   ip=request.remote_addr)
    return jsonify(ok=True, availability=availability, active_complication=kind)


@app.route("/api/rogue/severity", methods=["POST"])
@role_required("rogue_admin", "dreemar_admin")
def api_rogue_severity():
    data = request.get_json(silent=True) or {}
    direction = data.get("direction")
    sess = db.latest_open_session()
    if not sess:
        return jsonify(ok=False, error="no open session")
    blocked = _guard_lobby(sess["id"], "rogue_severity")
    if blocked:
        return blocked
    state = db.get_state(sess["id"])
    idx = SEVERITIES.index(state["severity"]) if state["severity"] in SEVERITIES else 0
    if direction == "up":
        idx = min(idx + 1, len(SEVERITIES) - 1)
        red_delta = 5
    elif direction == "down":
        idx = max(idx - 1, 0)
        red_delta = 0
    else:
        return jsonify(ok=False, error="direction must be up or down")
    db.update_state(sess["id"], severity=SEVERITIES[idx])

    user = current_user()
    db.log_scored_event(
        sess["id"], user["id"], "severity_change", f"severity_{direction}", SEVERITIES[idx],
        event_kind="severity_change", red_delta=red_delta,
        reason="Rogue severity increase preserves the existing +5 Red score",
    )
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
    blocked = _guard_lobby(sess["id"], "rogue_security")
    if blocked:
        return blocked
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
    blocked = _guard_lobby(sess["id"], "rogue_nudge")
    if blocked:
        return blocked
    red_delta, blue_delta = scoring_service.rogue_nudge_deltas(team, direction)

    user = current_user()
    db.log_scored_event(
        sess["id"], user["id"], "score", f"rogue_{direction}_{team}",
        event_kind="rogue_nudge", red_delta=red_delta, blue_delta=blue_delta,
        reason="Rogue authorised bounded score nudge",
    )
    emit_scores(sess["id"])
    _check_red_win(sess["id"])
    return jsonify(ok=True)


# ─── Rogue 定时指令（CMS-035）───────────────────────────────────────
@app.route("/api/sessions/<int:session_id>/instructions", methods=["GET", "POST"])
@role_required("rogue_admin", "dreemar_admin", "teacher")
def api_instructions(session_id):
    if not db.get_session(session_id):
        return jsonify(ok=False, error="session not found"), 404
    user = current_user()
    if request.method == "GET":
        rows = db.list_scheduled_instructions(session_id)
        return jsonify(ok=True, instructions=[dict(r) for r in rows])

    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    team = data.get("team", "global")
    delay_seconds = data.get("delay_seconds")
    run_at_iso = data.get("run_at")
    if not text:
        return jsonify(ok=False, error="instruction text is required")
    if team not in ("red", "blue", "global"):
        return jsonify(ok=False, error="team must be red, blue or global")
    # 支持相对秒数（便于离线测试）或绝对 ISO 时间
    if delay_seconds is not None:
        run_at = (datetime.now() + timedelta(seconds=int(delay_seconds))).strftime("%Y-%m-%d %H:%M:%S")
    elif run_at_iso:
        try:
            run_at = datetime.fromisoformat(run_at_iso).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            return jsonify(ok=False, error="run_at must be ISO datetime")
    else:
        return jsonify(ok=False, error="delay_seconds or run_at is required")
    instr_id = db.schedule_instruction(session_id, team, text, run_at, user["id"])
    db.write_audit(user["id"], user["username"], "instruction_schedule",
                   "scheduled_instruction", instr_id,
                   {"session_id": session_id, "team": team, "run_at": run_at},
                   ip=request.remote_addr)
    return jsonify(ok=True, instruction_id=instr_id, run_at=run_at)


@app.route("/api/instructions/<int:instruction_id>/cancel", methods=["POST"])
@role_required("rogue_admin", "dreemar_admin", "teacher")
def api_cancel_instruction(instruction_id):
    # 定时指令表无单独 get；按 id 查找后软删（标记 done 视为取消）
    target = db.get_scheduled_instruction(instruction_id)
    if not target:
        return jsonify(ok=False, error="instruction not found"), 404
    db.mark_instruction_done(instruction_id)
    user = current_user()
    db.write_audit(user["id"], user["username"], "instruction_cancel",
                   "scheduled_instruction", instruction_id, ip=request.remote_addr)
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
    uid = session["user_id"]
    base = f"session_{session_id}"
    # CMS-039 个人房间：私聊只投递到收发双方，不进队伍/全局房间
    join_room(f"user_{uid}")
    join_room(base)
    if role in STAFF_ROLES:
        join_room(f"{base}_red")
        join_room(f"{base}_blue")
        join_room(f"{base}_staff")
    else:
        # CMS-037/038 服务端强制频道隔离：先离开两队房间，再只加入本队。
        # 这样换队后客户端重新 join 即自动撤销旧队伍订阅（CMS-010）。
        leave_room(f"{base}_red")
        leave_room(f"{base}_blue")
        part = db.get_participant(session_id, uid)
        if part and part["team"] in ("red", "blue"):
            join_room(f"{base}_{part['team']}")

    # Presence: mark this user online in the session
    sid = request.sid
    if sid not in _socket_index:
        with _presence_lock:
            _socket_index[sid] = (session_id, uid)
            users = _presence.setdefault(session_id, {})
            users[uid] = users.get(uid, 0) + 1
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


def process_due_instructions(now_iso=None):
    """CMS-035 投递所有到期定时指令到对应频道（可独立离线调用/测试）。

    返回已处理指令 id 列表。global 进全局频道，red/blue 进对应队伍频道。
    """
    now_iso = now_iso or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    processed = []
    for instr in db.due_instructions(now_iso):
        channel = "global" if instr["team"] == "global" else instr["team"]
        db.save_chat(instr["session_id"], instr["created_by"], channel,
                     f"[SCHEDULED] {instr['text']}")
        db.mark_instruction_done(instr["id"])
        db.write_audit(instr["created_by"], "rogue_admin", "instruction_delivered",
                       "scheduled_instruction", instr["id"],
                       {"session_id": instr["session_id"], "team": instr["team"]})
        emit_event(instr["session_id"], "chat_message", {
            "channel": channel, "user": "Rogue Admin", "role": "rogue_admin",
            "message": f"[SCHEDULED] {instr['text']}",
            "ts": time.strftime("%H:%M:%S"),
        }, channel=None if channel == "global" else channel)
        processed.append(instr["id"])
    return processed


def instruction_ticker():
    """每秒轮询到期定时指令并投递。"""
    while True:
        socketio.sleep(1)
        try:
            process_due_instructions()
        except Exception as e:
            print(f"[INSTRUCTION] error: {e}")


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
def _evaluate_score_tick(sess, runtime, state, now):
    """单次 tick 判定供线程与离线验收共用；暂停会话不会传入此函数。"""
    if not state["active_attack"] or runtime["isolated"] or state["red_score"] >= 100:
        return False, 0
    profile = sm.get_difficulty_profile(sess["difficulty"])
    if runtime["last_score_tick"] == 0.0:
        runtime["last_score_tick"] = now
        return False, 0
    if now - runtime["last_score_tick"] < profile["tick_interval_seconds"]:
        return False, 0
    runtime["last_score_tick"] = now
    rule = db.get_score_rule("passive_tick", "red")
    return True, (rule["delta"] if rule else 0)


def score_ticker():
    """+1 red while an attack is running undefended. The interval between
    ticks comes from the persisted difficulty profile; the loop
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
                tick_due, red_delta = _evaluate_score_tick(sess, r, state, now)
                if tick_due:
                    if red_delta:
                        db.log_scored_event(
                            sess["id"], None, "score", "passive_tick",
                            {"difficulty": sess["difficulty"]},
                            event_kind="passive_tick", red_delta=red_delta,
                            reason="Configured passive tick while attack is active and undefended",
                        )
                        emit_scores(sess["id"])
                        _check_red_win(sess["id"])
        except Exception as e:
            print(f"[TICKER] error: {e}")


def evaluate_countdown_warning(sess, remaining):
    """CMS-040 倒计时预警：剩余时间到达配置阈值时发一次全局公告。

    独立于后台线程，便于离线测试；每个会话只预警一次（_countdown_warned），
    reset/extend 会清除该标记。返回是否本次触发。
    """
    warn_at = db.get_config("countdown_warning_seconds", 60) or 0
    if not (0 < remaining <= warn_at) or sess["id"] in _countdown_warned:
        return False
    _countdown_warned.add(sess["id"])
    msg = f"TIME WARNING — only {remaining} seconds remaining"
    db.log_event(sess["id"], None, "announcement", "countdown_warning", msg)
    emit_event(sess["id"], "announcement", {
        "text": msg, "severity": "HIGH",
        "user": "SYSTEM", "ts": time.strftime("%H:%M:%S")})
    emit_feed(sess["id"], msg, "system")
    return True


def timer_ticker():
    """1s countdown for timed sessions. On reaching zero, applies the
    session's CMS-012 expiry rule (end / freeze / continue).

    Only 'active' sessions are returned by db.active_sessions(), so pausing
    the session pauses the clock. 'continue' sessions stay active at 0 and
    only emit a one-off overdue warning (tracked in _overdue_warned)."""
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
                # CMS-040 倒计时预警：剩余时间到达配置阈值时发一次全局公告
                evaluate_countdown_warning(sess, remaining)
                if remaining == 0:
                    decision = sm.apply_expiry_rule(sess)
                    if decision["action"] == "end":
                        print(f"[TIMER] Session {sess['id']} time expired — auto-ending")
                        end_session(sess["id"], None)
                    elif decision["action"] == "pause":
                        db.set_session_status(sess["id"], "paused")
                        db.log_event(sess["id"], None, "severity_change", "auto_paused_expiry")
                        emit_feed(sess["id"], "TIME EXPIRED — session auto-paused (freeze rule)",
                                  "system")
                        emit_event(sess["id"], "session_status",
                                   {"status": "paused", "stage": "paused"})
                    else:  # hold / continue
                        if sess["id"] not in _overdue_warned:
                            _overdue_warned.add(sess["id"])
                            emit_feed(sess["id"],
                                      "TIMER AT ZERO — session continues; trainer must end it manually",
                                      "system")
                            emit_event(sess["id"], "session_overdue", {"status": "active"})
                else:
                    _overdue_warned.discard(sess["id"])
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
    socketio.start_background_task(instruction_ticker)
    print("=" * 60)
    print(f"  {_branding()['app_title']} — Cyber War Games control room")
    cms_port = int(os.environ.get("CMS_PORT", "5000"))
    print(f"  http://0.0.0.0:{cms_port}   (gateway expected on :8080)")
    print("=" * 60)
    socketio.run(app, host="0.0.0.0", port=cms_port, debug=False,
                 allow_unsafe_werkzeug=True)
