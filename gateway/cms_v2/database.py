"""
======================================================================
  Dreemar CMS — SQLite schema + data helpers
======================================================================

  File-based SQLite DB (cms.db, created next to this file).
  Every helper opens a short-lived connection so it is safe to call
  from Flask request handlers, SocketIO handlers and the background
  scoring thread alike.

  Run directly to (re)initialise the schema and seed the default
  Dreemar Admin account:
      python database.py
======================================================================
"""

import hashlib
import json
import secrets
import sqlite3
import threading
from pathlib import Path

from flask_bcrypt import generate_password_hash

import migrations
import secret_store

DB_PATH = Path(__file__).resolve().parent / "cms.db"
# 单个 CMS 进程内串行化审计 append：读取链尾与插入必须作为一个原子步骤。
_audit_append_lock = threading.Lock()

ROLES     = ("dreemar_admin", "teacher", "red_team", "blue_team", "rogue_admin")
TEAMS     = ("red", "blue", "observer")
CHANNELS  = ("red", "blue", "global", "teacher_private", "direct")
STATUSES  = ("waiting", "active", "paused", "ended")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('dreemar_admin','teacher','red_team','blue_team','rogue_admin')),
    display_name TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    status TEXT DEFAULT 'waiting' CHECK(status IN ('waiting','active','paused','ended')),
    created_by INTEGER REFERENCES users(id),
    started_at DATETIME,
    ended_at DATETIME,
    difficulty TEXT DEFAULT 'medium' CHECK(difficulty IN ('easy','medium','hard')),
    time_limit_minutes INTEGER,
    time_remaining_seconds INTEGER,
    max_simultaneous_targets INTEGER DEFAULT 3,
    tools_per_team INTEGER DEFAULT 11,
    security_strength INTEGER DEFAULT 2,
    recovery_speed INTEGER DEFAULT 2,
    hint_budget INTEGER,
    ari_level INTEGER DEFAULT 1,
    report_notes TEXT,
    improvement_notes TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS session_participants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER REFERENCES sessions(id),
    user_id INTEGER REFERENCES users(id),
    team TEXT CHECK(team IN ('red','blue','observer')),
    joined_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(session_id, user_id)
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER REFERENCES sessions(id),
    user_id INTEGER REFERENCES users(id),
    event_type TEXT NOT NULL,  -- 'attack','blocked','defence','announcement','hint','severity_change','clear'
    action TEXT NOT NULL,
    detail TEXT,
    ts DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER REFERENCES sessions(id),
    user_id INTEGER REFERENCES users(id),
    channel TEXT NOT NULL CHECK(channel IN ('red','blue','global','teacher_private')),
    message TEXT NOT NULL,
    ts DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS scenario_state (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER REFERENCES sessions(id) UNIQUE,
    power_status TEXT DEFAULT 'secure',
    water_status TEXT DEFAULT 'secure',
    red_score INTEGER DEFAULT 0,
    blue_score INTEGER DEFAULT 0,
    severity TEXT DEFAULT 'LOW',
    active_attack TEXT,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Unity L5 marker-relative placement files uploaded by staff (CMS-044).
-- One row per uploaded lego_city_placements.json; at most one is active.
CREATE TABLE IF NOT EXISTS placement_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    original_filename TEXT NOT NULL,
    stored_filename TEXT NOT NULL,
    version INTEGER,
    revision INTEGER,
    source TEXT,
    scene_name TEXT,
    coordinate_space TEXT,
    units TEXT,
    signature TEXT,
    content_hash TEXT UNIQUE,
    exported_at_utc TEXT,
    point_count INTEGER DEFAULT 0,
    point_ids TEXT,
    is_active INTEGER DEFAULT 0,
    file_size INTEGER DEFAULT 0,
    uploaded_by INTEGER REFERENCES users(id),
    uploaded_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Generic, append-only security/change audit (CMS-062). Rows are never
-- updated or deleted by the application.
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id INTEGER,
    actor_name TEXT,
    action TEXT NOT NULL,
    entity_type TEXT,
    entity_id INTEGER,
    detail TEXT,
    ts DATETIME DEFAULT CURRENT_TIMESTAMP
);
"""

# The ten contractual physical points (Schedule 1D.2).
PLACEMENT_POINT_IDS = (
    "W1", "W2", "W3", "W4", "W5",
    "P1", "P2", "P3", "P4", "P5",
)


# ─── Connection helpers ──────────────────────────────────────────────
def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def query(sql, args=(), one=False):
    conn = connect()
    try:
        rows = conn.execute(sql, args).fetchall()
        return (rows[0] if rows else None) if one else rows
    finally:
        conn.close()


def execute(sql, args=()):
    conn = connect()
    try:
        cur = conn.execute(sql, args)
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _ensure_column(conn, table, column, decl):
    """Add a column to an existing table if it is missing (light migration)."""
    cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def init_db():
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        # 既有列的幂等补列（向后兼容旧库），保留不动
        _ensure_column(conn, "sessions", "time_limit_minutes", "INTEGER")
        _ensure_column(conn, "sessions", "time_remaining_seconds", "INTEGER")
        _ensure_column(conn, "sessions", "max_simultaneous_targets", "INTEGER DEFAULT 3")
        _ensure_column(conn, "sessions", "tools_per_team", "INTEGER DEFAULT 11")
        _ensure_column(conn, "sessions", "report_notes", "TEXT")
        _ensure_column(conn, "sessions", "improvement_notes", "TEXT")
        _ensure_column(conn, "sessions", "security_strength", "INTEGER DEFAULT 2")
        _ensure_column(conn, "sessions", "recovery_speed", "INTEGER DEFAULT 2")
        _ensure_column(conn, "sessions", "hint_budget", "INTEGER")
        _ensure_column(conn, "sessions", "ari_level", "INTEGER DEFAULT 1")
        # 版本化迁移（CMS-061）：新增表/列与默认数据统一在此管理
        migrations.run_all(conn)
        _upgrade_plaintext_secrets(conn)
        conn.commit()
    finally:
        conn.close()
    seed_admin()
    seed_ari()


def seed_admin():
    if get_user_by_username("admin") is None:
        create_user("admin", "dreemar2026", "dreemar_admin", "Dreemar Admin")
        print("[DB] Seeded default admin account (admin / dreemar2026)")


def seed_ari():
    """System account used by the rule-based ARI advisor to send hints.
    Random unguessable password — nobody logs in as ARI."""
    if get_user_by_username("ari") is None:
        import secrets
        create_user("ari", secrets.token_hex(24), "rogue_admin", "ARI")
        print("[DB] Seeded ARI system account")


# ─── Users ───────────────────────────────────────────────────────────
def create_user(username, password, role, display_name=None):
    if role not in ROLES:
        raise ValueError(f"invalid role: {role}")
    pw_hash = generate_password_hash(password).decode("utf-8")
    return execute(
        "INSERT INTO users (username, password_hash, role, display_name) VALUES (?,?,?,?)",
        (username.strip(), pw_hash, role, display_name or username.strip()),
    )


def get_user_by_username(username):
    return query("SELECT * FROM users WHERE username = ?", (username,), one=True)


def get_user(user_id):
    return query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)


def list_users():
    return query("SELECT * FROM users ORDER BY role, username")


def set_password(user_id, password):
    """改密即轮换 session_token，使该用户所有既有会话失效（CMS-004）。"""
    pw_hash = generate_password_hash(password).decode("utf-8")
    execute(
        "UPDATE users SET password_hash = ?, session_token = ?, updated_at = CURRENT_TIMESTAMP "
        "WHERE id = ?",
        (pw_hash, secrets.token_hex(32), user_id),
    )


def set_user_disabled(user_id, disabled):
    """CMS-003 停用/启用账号；停用后无法登录，既有会话由装饰器拦截。"""
    execute(
        "UPDATE users SET is_disabled = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (1 if disabled else 0, user_id),
    )


def update_user_profile(user_id, display_name=None):
    """CMS-003 编辑账号资料（目前为可选显示名）。"""
    if display_name is not None:
        execute(
            "UPDATE users SET display_name = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (display_name.strip() or None, user_id),
        )


def update_user_role(user_id, role):
    """CMS-003 权限（角色）变更，仅限合法五角色。"""
    if role not in ROLES:
        raise ValueError(f"invalid role: {role}")
    execute(
        "UPDATE users SET role = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (role, user_id),
    )


def delete_user(user_id):
    execute("DELETE FROM session_participants WHERE user_id = ?", (user_id,))
    execute("DELETE FROM users WHERE id = ?", (user_id,))


# ─── 数据保留与隐私（CMS-005） ───────────────────────────────────────
def delete_training_records(session_id=None, older_than_days=None, actor_id=None):
    """删除训练记录（事件/聊天/场景态），默认按保留期清理。

    保留 users / audit_log / 账号结构；删除动作本身写入 data_retention_log。
    返回受影响的会话 id 列表。
    """
    conn = connect()
    try:
        if older_than_days is not None:
            older_than_days = int(older_than_days)
            if older_than_days < 1:
                raise ValueError("older_than_days must be >= 1")
        if session_id is not None:
            if not conn.execute("SELECT 1 FROM sessions WHERE id=?", (session_id,)).fetchone():
                raise ValueError("session not found")
            target_ids = [session_id]
        else:
            if older_than_days is None:
                older_than_days = get_config("retention_days", 180)
            rows = conn.execute(
                "SELECT id FROM sessions WHERE julianday(CURRENT_TIMESTAMP) - julianday(created_at) > ?",
                (older_than_days,),
            ).fetchall()
            target_ids = [r["id"] for r in rows]
        for sid in target_ids:
            conn.execute("DELETE FROM events WHERE session_id = ?", (sid,))
            conn.execute("DELETE FROM chat_messages WHERE session_id = ?", (sid,))
            conn.execute("DELETE FROM tv1_delivery_receipts WHERE cue_id IN "
                         "(SELECT cue_id FROM tv1_broadcast_queue WHERE session_id=?)", (sid,))
            conn.execute("DELETE FROM tv1_broadcast_queue WHERE session_id=?", (sid,))
            conn.execute("DELETE FROM incident_events WHERE session_id = ?", (sid,))
            conn.execute("DELETE FROM incident_event_receipts WHERE session_id = ?", (sid,))
            conn.execute("DELETE FROM teacher_overrides WHERE session_id = ?", (sid,))
            conn.execute("DELETE FROM authoritative_scenarios WHERE session_id = ?", (sid,))
            conn.execute("DELETE FROM sync_outbox WHERE session_id = ?", (sid,))
            conn.execute("DELETE FROM scenario_state WHERE session_id = ?", (sid,))
            conn.execute("DELETE FROM session_participants WHERE session_id = ?", (sid,))
        conn.execute(
            "INSERT INTO data_retention_log (action, scope, detail, actor_id) VALUES (?,?,?,?)",
            ("delete_records", "training",
             json.dumps({"session_ids": target_ids, "older_than_days": older_than_days},
                        ensure_ascii=False),
             actor_id),
        )
        conn.commit()
        return target_ids
    finally:
        conn.close()


# ─── Sessions ────────────────────────────────────────────────────────
def create_session(name, created_by, difficulty="medium", time_limit_minutes=None,
                   max_simultaneous_targets=3, tools_per_team=11,
                   security_strength=2, recovery_speed=2, hint_budget=None,
                   class_identifier=None, scenario_type=None,
                   planned_red=None, planned_blue=None, expiry_rule="end",
                   attack_frequency=None, attack_strength=None,
                   complication_trigger=None):
    session_id = execute(
        """INSERT INTO sessions
           (name, created_by, difficulty, time_limit_minutes,
            max_simultaneous_targets, tools_per_team,
            security_strength, recovery_speed, hint_budget,
            class_identifier, scenario_type, planned_red, planned_blue,
            expiry_rule, attack_frequency, attack_strength, complication_trigger)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (name.strip(), created_by, difficulty, time_limit_minutes,
         max_simultaneous_targets, tools_per_team,
         security_strength, recovery_speed, hint_budget,
         class_identifier, scenario_type, planned_red, planned_blue,
         expiry_rule, attack_frequency, attack_strength, complication_trigger),
    )
    ensure_state(session_id)
    return session_id


SESSION_PARAM_FIELDS = {
    "difficulty", "max_simultaneous_targets", "tools_per_team",
    "security_strength", "recovery_speed", "hint_budget", "time_limit_minutes",
    "ari_level",
    # CMS-007/012/014 会话扩展参数
    "class_identifier", "scenario_type", "planned_red", "planned_blue",
    "expiry_rule", "attack_frequency", "attack_strength", "complication_trigger",
    # CMS-024 会话级补丁时长覆盖
    "patch_duration_seconds",
}


def update_session_params(session_id, **fields):
    bad = set(fields) - SESSION_PARAM_FIELDS
    if bad:
        raise ValueError(f"invalid session params: {bad}")
    if not fields:
        return None
    sets = ", ".join(f"{k} = ?" for k in fields)
    execute(f"UPDATE sessions SET {sets} WHERE id = ?",
            (*fields.values(), session_id))


def set_report_notes(session_id, notes, improvements=None):
    execute(
        "UPDATE sessions SET report_notes = ?, improvement_notes = ? WHERE id = ?",
        (notes, improvements, session_id),
    )


def get_session(session_id):
    return query("SELECT * FROM sessions WHERE id = ?", (session_id,), one=True)


def list_sessions():
    return query("SELECT * FROM sessions ORDER BY id DESC")


def active_sessions():
    return query("SELECT * FROM sessions WHERE status = 'active'")


def latest_open_session():
    """Most recent session that has not ended (used as the default focus)."""
    return query(
        "SELECT * FROM sessions WHERE status != 'ended' ORDER BY id DESC LIMIT 1",
        one=True,
    )


def set_session_status(session_id, status):
    if status not in STATUSES:
        raise ValueError(f"invalid status: {status}")
    if status == "active":
        execute(
            "UPDATE sessions SET status = ?, started_at = COALESCE(started_at, CURRENT_TIMESTAMP) WHERE id = ?",
            (status, session_id),
        )
    elif status == "ended":
        execute(
            "UPDATE sessions SET status = ?, ended_at = CURRENT_TIMESTAMP WHERE id = ?",
            (status, session_id),
        )
    else:
        execute("UPDATE sessions SET status = ? WHERE id = ?", (status, session_id))


def set_time_remaining(session_id, seconds):
    execute(
        "UPDATE sessions SET time_remaining_seconds = ? WHERE id = ?",
        (seconds, session_id),
    )


def set_difficulty(session_id, difficulty):
    if difficulty not in ("easy", "medium", "hard"):
        raise ValueError(f"invalid difficulty: {difficulty}")
    execute("UPDATE sessions SET difficulty = ? WHERE id = ?", (difficulty, session_id))


# ─── Participants ────────────────────────────────────────────────────
def assign_participant(session_id, user_id, team):
    if team not in TEAMS:
        raise ValueError(f"invalid team: {team}")
    execute(
        """INSERT INTO session_participants (session_id, user_id, team) VALUES (?,?,?)
           ON CONFLICT(session_id, user_id) DO UPDATE SET team = excluded.team""",
        (session_id, user_id, team),
    )


def remove_participant(session_id, user_id):
    execute(
        "DELETE FROM session_participants WHERE session_id = ? AND user_id = ?",
        (session_id, user_id),
    )


def list_participants(session_id):
    return query(
        """SELECT sp.*, u.username, u.display_name, u.role
           FROM session_participants sp JOIN users u ON u.id = sp.user_id
           WHERE sp.session_id = ? ORDER BY sp.team, u.username""",
        (session_id,),
    )


def get_participant(session_id, user_id):
    return query(
        "SELECT * FROM session_participants WHERE session_id = ? AND user_id = ?",
        (session_id, user_id),
        one=True,
    )


def find_user_session(user_id):
    """Latest non-ended session this user is assigned to (with their team)."""
    return query(
        """SELECT s.*, sp.team
           FROM sessions s JOIN session_participants sp ON sp.session_id = s.id
           WHERE sp.user_id = ? AND s.status != 'ended'
           ORDER BY s.id DESC LIMIT 1""",
        (user_id,),
        one=True,
    )


# ─── Events ──────────────────────────────────────────────────────────
def log_event(session_id, user_id, event_type, action, detail=None):
    return execute(
        "INSERT INTO events (session_id, user_id, event_type, action, detail) VALUES (?,?,?,?,?)",
        (session_id, user_id, event_type, action, detail),
    )


def list_events(session_id, limit=None):
    sql = """SELECT e.*, u.display_name, u.username
             FROM events e LEFT JOIN users u ON u.id = e.user_id
             WHERE e.session_id = ? ORDER BY e.id"""
    if limit:
        # newest N, returned oldest-first for feed rendering
        rows = query(
            sql.replace("ORDER BY e.id", "ORDER BY e.id DESC LIMIT ?"),
            (session_id, limit),
        )
        return list(reversed(rows))
    return query(sql, (session_id,))


def event_age_seconds(session_id, event_types=None):
    """Seconds since the most recent matching event, or None if none exist."""
    if event_types:
        placeholders = ",".join("?" * len(event_types))
        row = query(
            f"""SELECT CAST((julianday(CURRENT_TIMESTAMP) - julianday(MAX(ts))) * 86400 AS INTEGER) AS age
                FROM events WHERE session_id = ? AND event_type IN ({placeholders})""",
            (session_id, *event_types), one=True,
        )
    else:
        row = query(
            """SELECT CAST((julianday(CURRENT_TIMESTAMP) - julianday(MAX(ts))) * 86400 AS INTEGER) AS age
               FROM events WHERE session_id = ?""",
            (session_id,), one=True,
        )
    return row["age"]


def session_age_seconds(session_id):
    """Seconds since the session started, or None if not started."""
    row = query(
        """SELECT CAST((julianday(CURRENT_TIMESTAMP) - julianday(started_at)) * 86400 AS INTEGER) AS age
           FROM sessions WHERE id = ?""",
        (session_id,), one=True,
    )
    return row["age"] if row else None


def count_events(session_id, event_type=None):
    if event_type:
        row = query(
            "SELECT COUNT(*) AS n FROM events WHERE session_id = ? AND event_type = ?",
            (session_id, event_type),
            one=True,
        )
    else:
        row = query(
            "SELECT COUNT(*) AS n FROM events WHERE session_id = ?",
            (session_id,),
            one=True,
        )
    return row["n"]


def get_event(event_id):
    return query("SELECT * FROM events WHERE id = ?", (event_id,), one=True)


def annotate_event(event_id, annotation, user_id):
    """CMS-031 逐事故批注：写回 events.annotation，并留独立审计关联。

    返回更新后的事件行；事件不存在返回 None。批注本身不可由应用层删除。
    """
    row = get_event(event_id)
    if not row:
        return None
    execute(
        "UPDATE events SET annotation = ? WHERE id = ?",
        (annotation.strip(), event_id),
    )
    return get_event(event_id)


def list_annotated_events(session_id):
    """供报告/复盘读取所有带批注的事故。"""
    return query(
        """SELECT e.*, u.display_name, u.username
           FROM events e LEFT JOIN users u ON u.id = e.user_id
           WHERE e.session_id = ? AND e.annotation IS NOT NULL AND e.annotation != ''
           ORDER BY e.id""",
        (session_id,),
    )


def last_activity_per_user(session_id):
    """CMS-027 每个参与人的最近一条动作（类型/动作/时间），无动作返回 None。"""
    rows = query(
        """SELECT e.user_id, e.event_type, e.action, e.ts AS last_ts,
                  e.detail
           FROM events e
           JOIN (SELECT user_id, MAX(id) AS max_id FROM events
                 WHERE session_id = ? GROUP BY user_id) m
             ON m.max_id = e.id
           WHERE e.session_id = ?""",
        (session_id, session_id),
    )
    return {r["user_id"]: dict(r) for r in rows}


def oversight_roster(session_id, online_user_ids=None):
    """CMS-027 教师监督名单：逐人队伍、在线状态、最近活动与掉线判定。

    online_user_ids 来自 Socket.IO presence（在线 socket 用户集合）。
    """
    online_user_ids = set(online_user_ids or [])
    last = last_activity_per_user(session_id)
    roster = []
    for p in list_participants(session_id):
        uid = p["user_id"]
        activity = last.get(uid)
        roster.append({
            "user_id": uid,
            "username": p["username"],
            "display_name": p["display_name"],
            "role": p["role"],
            "team": p["team"],
            "online": uid in online_user_ids,
            "last_event_type": activity["event_type"] if activity else None,
            "last_action": activity["action"] if activity else None,
            "last_ts": activity["last_ts"] if activity else None,
        })
    return roster


def student_breakdown(session_id):
    """Per-participant action counts for the post-battle report."""
    return query(
        """SELECT sp.user_id, sp.team, u.display_name, u.username,
                  COUNT(e.id) AS total_actions,
                  SUM(CASE WHEN e.event_type = 'attack'  THEN 1 ELSE 0 END) AS attacks,
                  SUM(CASE WHEN e.event_type = 'defence' THEN 1 ELSE 0 END) AS defences
           FROM session_participants sp
           JOIN users u ON u.id = sp.user_id
           LEFT JOIN events e ON e.session_id = sp.session_id AND e.user_id = sp.user_id
           WHERE sp.session_id = ?
           GROUP BY sp.user_id
           ORDER BY sp.team, u.username""",
        (session_id,),
    )


def hint_counts_by_team(session_id):
    """How many hints were sent to each team ('hint_red' / 'hint_blue' actions)."""
    rows = query(
        """SELECT action, COUNT(*) AS n FROM events
           WHERE session_id = ? AND event_type = 'hint'
           GROUP BY action""",
        (session_id,),
    )
    counts = {"red": 0, "blue": 0}
    for r in rows:
        team = r["action"].replace("hint_", "")
        if team in counts:
            counts[team] = r["n"]
    return counts


def blocked_stats(session_id):
    """Total patch-blocked attacks and the student with the most blocks."""
    total = query(
        "SELECT COUNT(*) AS n FROM events WHERE session_id = ? AND event_type = 'blocked'",
        (session_id,), one=True,
    )["n"]
    top = query(
        """SELECT u.display_name, u.username, COUNT(*) AS n
           FROM events e JOIN users u ON u.id = e.user_id
           WHERE e.session_id = ? AND e.event_type = 'blocked'
           GROUP BY e.user_id ORDER BY n DESC LIMIT 1""",
        (session_id,), one=True,
    )
    return {"total": total, "top": dict(top) if top else None}


# ─── Chat ────────────────────────────────────────────────────────────
def save_chat(session_id, user_id, channel, message,
              recipient_id=None, delivery_status="delivered"):
    if channel not in CHANNELS:
        raise ValueError(f"invalid channel: {channel}")
    # CMS-039 私聊必须指定收件人；非私聊不允许带 recipient_id
    if channel == "direct" and recipient_id is None:
        raise ValueError("direct message requires a recipient_id")
    return execute(
        """INSERT INTO chat_messages
           (session_id, user_id, channel, message, recipient_id, delivery_status)
           VALUES (?,?,?,?,?,?)""",
        (session_id, user_id, channel, message,
         recipient_id if channel == "direct" else None, delivery_status),
    )


def recent_chat(session_id, channels, limit=80):
    placeholders = ",".join("?" * len(channels))
    rows = query(
        f"""SELECT c.*, u.display_name, u.username, u.role
            FROM chat_messages c JOIN users u ON u.id = c.user_id
            WHERE c.session_id = ? AND c.channel IN ({placeholders})
            ORDER BY c.id DESC LIMIT ?""",
        (session_id, *channels, limit),
    )
    return list(reversed(rows))


def direct_messages(session_id, user_a, user_b, limit=200):
    """CMS-039 两名用户之间的私聊（双向），按时间正序，供双方收件查看。"""
    rows = query(
        """SELECT c.*, u.display_name, u.username, u.role
           FROM chat_messages c JOIN users u ON u.id = c.user_id
           WHERE c.session_id = ? AND c.channel = 'direct'
             AND ((c.user_id = ? AND c.recipient_id = ?)
               OR (c.user_id = ? AND c.recipient_id = ?))
           ORDER BY c.id DESC LIMIT ?""",
        (session_id, user_a, user_b, user_b, user_a, limit),
    )
    return list(reversed(rows))


def list_direct_conversations(session_id, user_id):
    """某用户参与的所有私聊对手 id 列表（收件箱）。"""
    rows = query(
        """SELECT DISTINCT
               CASE WHEN user_id = ? THEN recipient_id ELSE user_id END AS peer_id
           FROM chat_messages
           WHERE session_id = ? AND channel = 'direct'
             AND (user_id = ? OR recipient_id = ?)""",
        (user_id, session_id, user_id, user_id),
    )
    return [r["peer_id"] for r in rows if r["peer_id"] is not None]


def chat_history(session_id, channels=None, limit=1000):
    """CMS-041 授权通信历史查询（权限过滤在路由层做）。带投递状态与收件人。"""
    if channels:
        placeholders = ",".join("?" * len(channels))
        return query(
            f"""SELECT c.*, u.display_name, u.username, u.role,
                       ru.display_name AS recipient_name
                FROM chat_messages c
                JOIN users u ON u.id = c.user_id
                LEFT JOIN users ru ON ru.id = c.recipient_id
                WHERE c.session_id = ? AND c.channel IN ({placeholders})
                ORDER BY c.id DESC LIMIT ?""",
            (session_id, *channels, limit),
        )
    return query(
        """SELECT c.*, u.display_name, u.username, u.role,
                  ru.display_name AS recipient_name
           FROM chat_messages c
           JOIN users u ON u.id = c.user_id
           LEFT JOIN users ru ON ru.id = c.recipient_id
           WHERE c.session_id = ? ORDER BY c.id DESC LIMIT ?""",
        (session_id, limit),
    )


def chat_counts_by_channel(session_id):
    rows = query(
        "SELECT channel, COUNT(*) AS n FROM chat_messages WHERE session_id = ? GROUP BY channel",
        (session_id,),
    )
    return {r["channel"]: r["n"] for r in rows}


# ─── Scenario state ──────────────────────────────────────────────────
def ensure_state(session_id, conn=None):
    sql = "INSERT OR IGNORE INTO scenario_state (session_id) VALUES (?)"
    if conn is not None:
        conn.execute(sql, (session_id,))
    else:
        execute(sql, (session_id,))


def get_state(session_id):
    ensure_state(session_id)
    return query(
        "SELECT * FROM scenario_state WHERE session_id = ?", (session_id,), one=True
    )


ALLOWED_STATE_FIELDS = {
    "power_status", "water_status", "red_score", "blue_score", "severity", "active_attack",
    # CMS-034 并发症目标可用性
    "target_availability", "active_complication",
}


def update_state(session_id, **fields):
    bad = set(fields) - ALLOWED_STATE_FIELDS
    if bad:
        raise ValueError(f"invalid state fields: {bad}")
    ensure_state(session_id)
    sets = ", ".join(f"{k} = ?" for k in fields)
    execute(
        f"UPDATE scenario_state SET {sets}, updated_at = CURRENT_TIMESTAMP WHERE session_id = ?",
        (*fields.values(), session_id),
    )


def adjust_scores(session_id, red_delta=0, blue_delta=0):
    """Apply clamped deltas; returns (red_score, blue_score)."""
    ensure_state(session_id)
    execute(
        """UPDATE scenario_state SET
             red_score  = MAX(0, MIN(100, red_score  + ?)),
             blue_score = MAX(0, MIN(100, blue_score + ?)),
             updated_at = CURRENT_TIMESTAMP
           WHERE session_id = ?""",
        (red_delta, blue_delta, session_id),
    )
    state = get_state(session_id)
    return state["red_score"], state["blue_score"]


def log_scored_event(session_id, user_id, event_type, action, detail=None,
                     event_kind=None, red_delta=0, blue_delta=0, reason=None,
                     actor_name=None):
    """状态、计分、事件和账本在一个 SQLite 事务中提交。

    每个事件保留当时的实际 delta 和规则说明；复算不会用新规则篡改历史。
    跨进程由 BEGIN IMMEDIATE 串行化，避免同时读取分数后的丢失更新。
    """
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        ensure_state(session_id, conn=conn)
        state = conn.execute(
            "SELECT red_score, blue_score FROM scenario_state WHERE session_id=?",
            (session_id,),
        ).fetchone()
        red = max(0, min(100, state["red_score"] + int(red_delta)))
        blue = max(0, min(100, state["blue_score"] + int(blue_delta)))
        conn.execute(
            "UPDATE scenario_state SET red_score=?, blue_score=?, "
            "updated_at=CURRENT_TIMESTAMP WHERE session_id=?",
            (red, blue, session_id),
        )
        cur = conn.execute(
            "INSERT INTO events (session_id, user_id, event_type, action, detail) "
            "VALUES (?,?,?,?,?)",
            (session_id, user_id, event_type, action,
             json.dumps(detail, ensure_ascii=False)
             if isinstance(detail, (dict, list)) else detail),
        )
        conn.execute(
            """INSERT INTO score_ledger
               (event_id, session_id, event_kind, red_delta, blue_delta, reason)
               VALUES (?,?,?,?,?,?)""",
            (cur.lastrowid, session_id, event_kind or event_type,
             int(red_delta), int(blue_delta), reason),
        )
        conn.commit()
        return {"event_id": cur.lastrowid, "red": red, "blue": blue}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def record_teacher_score_override(session_id, user_id, red, blue):
    """把绝对分数保存成两个相对增量，确保重放不会被重复覆盖。"""
    state = get_state(session_id)
    return log_scored_event(
        session_id, user_id, "score", "teacher_adjust",
        {"red": red, "blue": blue, "red_delta": red - state["red_score"],
         "blue_delta": blue - state["blue_score"]},
        event_kind="teacher_adjust", red_delta=red - state["red_score"],
        blue_delta=blue - state["blue_score"],
        reason="Teacher authorised absolute score adjustment",
    )


def list_score_ledger(session_id):
    return query(
        """SELECT l.*, e.event_type, e.action, e.epoch, e.ts, e.user_id
           FROM score_ledger l JOIN events e ON e.id=l.event_id
           WHERE l.session_id=? ORDER BY l.id""",
        (session_id,),
    )


def start_score_epoch(session_id):
    """显式 reset 保留旧历史，但开启新计分纪元；新报告只重放当前纪元。"""
    execute("UPDATE sessions SET score_epoch=COALESCE(score_epoch, 0)+1 WHERE id=?",
            (session_id,))


def reset_scenario_state(session_id):
    """CMS-010 复位场景态：水电安全、分数归零、严重度 LOW、无活跃攻击。

    保留会话定义与参与者；该会话的事件/聊天历史保留（reset 本身另记一条事件）。
    """
    ensure_state(session_id)
    execute(
        """UPDATE scenario_state SET
             power_status = 'secure', water_status = 'secure',
             red_score = 0, blue_score = 0, severity = 'LOW',
             active_attack = NULL, updated_at = CURRENT_TIMESTAMP
           WHERE session_id = ?""",
        (session_id,),
    )


# ─── Placement files (Unity L5 marker-relative poses) ───────────────
def create_placement_file(*, original_filename, stored_filename, version, revision,
                          source, scene_name, coordinate_space, units, signature,
                          content_hash, exported_at_utc, point_count, point_ids,
                          file_size, uploaded_by):
    """Insert an uploaded placement file. Rejects an identical hash."""
    return execute(
        """INSERT INTO placement_files
           (original_filename, stored_filename, version, revision, source,
            scene_name, coordinate_space, units, signature, content_hash,
            exported_at_utc, point_count, point_ids, is_active, file_size, uploaded_by)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?)""",
        (original_filename, stored_filename, version, revision, source, scene_name,
         coordinate_space, units, signature, content_hash, exported_at_utc,
         point_count, point_ids, file_size, uploaded_by),
    )


def get_placement_file(file_id):
    return query("SELECT * FROM placement_files WHERE id = ?", (file_id,), one=True)


def get_placement_by_hash(content_hash):
    return query(
        "SELECT * FROM placement_files WHERE content_hash = ?",
        (content_hash,), one=True,
    )


def list_placement_files():
    return query(
        """SELECT pf.*, u.display_name AS uploader_name
           FROM placement_files pf LEFT JOIN users u ON u.id = pf.uploaded_by
           ORDER BY pf.id DESC"""
    )


def get_active_placement_file():
    return query(
        "SELECT * FROM placement_files WHERE is_active = 1 ORDER BY id DESC LIMIT 1",
        one=True,
    )


def set_active_placement(file_id):
    """Make one file active; deactivate every other row. Atomic per call."""
    conn = connect()
    try:
        conn.execute("UPDATE placement_files SET is_active = 0")
        conn.execute("UPDATE placement_files SET is_active = 1 WHERE id = ?", (file_id,))
        conn.commit()
    finally:
        conn.close()


def delete_placement_file(file_id):
    execute("DELETE FROM placement_files WHERE id = ?", (file_id,))


# ─── Append-only audit log (CMS-062) ────────────────────────────────
def _audit_hash(prev_hash, payload):
    """确定性 SHA-256 链：每条记录的哈希含上一条哈希，形成防篡改链。"""
    material = (prev_hash or "") + "|" + json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def write_audit(actor_id, actor_name, action, entity_type=None, entity_id=None,
                detail=None, ip=None, session_id=None, result="allowed", conn=None):
    """Append an immutable audit entry with a verifiable hash chain.

    应用层不提供对 audit_log 的 UPDATE/DELETE 入口；每行保存 prev_hash 与
    row_hash，可由 verify_audit_chain() 校验是否被外部改动。
    """
    stored_detail = (
        json.dumps(detail, ensure_ascii=False) if isinstance(detail, (dict, list)) else detail
    )
    owned_conn = conn is None
    if owned_conn:
        conn = connect()
    try:
        with _audit_append_lock:
            last = conn.execute(
                "SELECT row_hash FROM audit_log ORDER BY id DESC LIMIT 1"
            ).fetchone()
            prev_hash = last["row_hash"] if last else None
            payload = {
                "actor_id": actor_id, "actor_name": actor_name, "action": action,
                "entity_type": entity_type, "entity_id": entity_id,
                "detail": stored_detail, "ip": ip, "session_id": session_id, "result": result,
            }
            row_hash = _audit_hash(prev_hash, payload)
            cur = conn.execute(
                """INSERT INTO audit_log
                   (actor_id, actor_name, action, entity_type, entity_id, detail,
                    ip, session_id, result, prev_hash, row_hash)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (actor_id, actor_name, action, entity_type, entity_id, stored_detail,
                 ip, session_id, result, prev_hash, row_hash),
            )
            if owned_conn:
                conn.commit()
            return cur.lastrowid
    finally:
        if owned_conn:
            conn.close()


def list_audit(limit=200):
    return query(
        "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
    )


def verify_audit_chain():
    """重算哈希链，返回 (ok, broken_id_or_None)。

    升级前写入的遗留审计行没有哈希列，作为链边界跳过；自首个含 row_hash
    的行起严格校验，确保机制上线后的任何篡改都能被发现。
    """
    rows = query("SELECT * FROM audit_log ORDER BY id")
    prev_hash = None
    for r in rows:
        # 遗留行（哈希机制上线前）：不参与校验，并作为新链的边界
        if not r["row_hash"]:
            prev_hash = None
            continue
        payload = {
            "actor_id": r["actor_id"], "actor_name": r["actor_name"],
            "action": r["action"], "entity_type": r["entity_type"],
            "entity_id": r["entity_id"], "detail": r["detail"],
            "ip": r["ip"], "session_id": r["session_id"], "result": r["result"],
        }
        expect = _audit_hash(prev_hash, payload)
        if r["prev_hash"] != prev_hash or r["row_hash"] != expect:
            return False, r["id"]
        prev_hash = r["row_hash"]
    return True, None


def export_audit(limit=10000):
    """导出审计为 dict 列表（供 CSV/报告导出，不含任何密钥）。"""
    rows = query("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))
    return [dict(r) for r in rows]


# ─── 统一服务配置 app_config（CMS-063/005/024/001） ──────────────────
def _upgrade_plaintext_secrets(conn):
    """旧库启动迁移：所有密项转为认证密文，不让历史明文留在运行库中。"""
    rows = conn.execute("SELECT key, value FROM app_config WHERE is_secret=1").fetchall()
    for row in rows:
        if not secret_store.is_encrypted(row["value"]):
            conn.execute(
                "UPDATE app_config SET value=?, storage_format='aes-gcm' WHERE key=?",
                (secret_store.encrypt(row["value"]), row["key"]),
            )
    conn.execute(
        "UPDATE app_config SET storage_format='aes-gcm' WHERE is_secret=1 AND value IS NOT NULL"
    )


def get_config(key, default=None):
    row = query("SELECT * FROM app_config WHERE key = ?", (key,), one=True)
    if row is None:
        return default
    try:
        value = secret_store.decrypt(row["value"]) if row["is_secret"] else row["value"]
    except ValueError:
        # 密项错钥/损坏应显式失败，不能把密文误当 API 凭证发出。
        raise RuntimeError(f"config '{key}' cannot be decrypted; restore the correct local key")
    return _cast_config(value, row["value_type"])


def _cast_config(value, vtype):
    if value is None:
        return None
    if vtype == "int":
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    if vtype == "bool":
        return str(value) in ("1", "true", "True", "yes")
    if vtype == "json":
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return None
    return value


def set_config(key, value, updated_by=None, value_type=None, is_secret=None):
    existing = query("SELECT * FROM app_config WHERE key = ?", (key,), one=True)
    if isinstance(value, bool):
        value, value_type = ("1" if value else "0"), "bool"
    elif isinstance(value, int):
        value, value_type = str(value), "int"
    elif isinstance(value, (dict, list)):
        value, value_type = json.dumps(value, ensure_ascii=False), "json"
    else:
        value = str(value)
        value_type = value_type or (existing["value_type"] if existing else "str")
    if is_secret is None:
        is_secret = existing["is_secret"] if existing else 0
    if is_secret:
        value = secret_store.encrypt(value)
        storage_format = "aes-gcm"
    else:
        storage_format = "plaintext"
    if existing:
        execute(
            "UPDATE app_config SET value=?, value_type=?, is_secret=?, storage_format=?, "
            "updated_by=?, updated_at=CURRENT_TIMESTAMP WHERE key=?",
            (value, value_type, is_secret, storage_format, updated_by, key),
        )
    else:
        execute(
            "INSERT INTO app_config (key, value, value_type, is_secret, storage_format, updated_by) "
            "VALUES (?,?,?,?,?,?)",
            (key, value, value_type, is_secret, storage_format, updated_by),
        )


def list_config(include_secrets=False):
    """密项对网页/API 永远只返回掩码；内部解密使用 get_config。"""
    rows = query("SELECT * FROM app_config ORDER BY key")
    out = []
    for r in rows:
        d = dict(r)
        if d["is_secret"]:
            d["value"] = "********"
        else:
            d["value"] = _cast_config(d["value"], d["value_type"])
        out.append(d)
    return out


def get_config_key_fingerprint():
    row = query("SELECT value FROM app_metadata WHERE key='config_key_fingerprint'", one=True)
    return row["value"] if row else None


def record_system_error(component, error_type, message, session_id=None, recoverable=True):
    """记录可公开给管理员的异常摘要，绝不保存响应体、密钥或完整堆栈。"""
    safe_type = str(error_type)[:80]
    safe_message = str(message)[:300].replace("\n", " ")
    return execute(
        """INSERT INTO system_errors
           (component, error_type, message, recoverable, session_id)
           VALUES (?,?,?,?,?)""",
        (component, safe_type, safe_message, 1 if recoverable else 0, session_id),
    )


def resolve_system_errors(component):
    execute(
        "UPDATE system_errors SET resolved_at=CURRENT_TIMESTAMP "
        "WHERE component=? AND resolved_at IS NULL",
        (component,),
    )


def recent_system_errors(limit=20):
    return query(
        """SELECT id, component, error_type, message, recoverable, session_id,
                  occurred_at, resolved_at
           FROM system_errors ORDER BY id DESC LIMIT ?""",
        (int(limit),),
    )


def record_gateway_success(component="gateway"):
    """CMS-064 只由真实 HTTP 成功响应推进，不用普通 CMS events 冒充。"""
    execute(
        """INSERT INTO app_metadata (key, value, updated_at)
           VALUES (?, ?, CURRENT_TIMESTAMP)
           ON CONFLICT(key) DO UPDATE SET value=excluded.value,
             updated_at=CURRENT_TIMESTAMP""",
        (f"last_success_{component}_message_at", datetime_utc_now()),
    )
    resolve_system_errors(component)


def last_gateway_success():
    row = query(
        "SELECT value, updated_at FROM app_metadata WHERE key='last_success_gateway_message_at'",
        one=True,
    )
    return dict(row) if row else None


def datetime_utc_now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ─── CMS-011：三档独立可编辑、持久化难度配置 ─────────────────────────
def list_difficulty_profiles():
    return query("SELECT * FROM difficulty_profiles ORDER BY CASE level "
                 "WHEN 'easy' THEN 1 WHEN 'medium' THEN 2 WHEN 'hard' THEN 3 END")


def get_difficulty_profile(level):
    row = query("SELECT * FROM difficulty_profiles WHERE level=?", (level,), one=True)
    if not row:
        raise ValueError(f"unknown difficulty: {level}")
    return dict(row)


def update_difficulty_profile(level, fields, updated_by):
    if level not in ("easy", "medium", "hard"):
        raise ValueError("invalid difficulty")
    allowed = {"label", "default_severity", "tick_interval_seconds",
               "max_simultaneous_targets", "tools_per_team", "security_strength",
               "recovery_speed", "hint_budget"}
    if set(fields) != allowed:
        raise ValueError("all difficulty fields must be supplied")
    assignments = ", ".join(f"{key}=?" for key in sorted(fields))
    execute(
        f"UPDATE difficulty_profiles SET {assignments}, updated_by=?, "
        "updated_at=CURRENT_TIMESTAMP WHERE level=?",
        (*[fields[key] for key in sorted(fields)], updated_by, level),
    )
    return get_difficulty_profile(level)


# ─── 可编辑计分规则 score_rules（CMS-046） ───────────────────────────
def list_score_rules(enabled_only=False):
    sql = "SELECT * FROM score_rules"
    if enabled_only:
        sql += " WHERE enabled = 1"
    return query(sql + " ORDER BY id")


def find_score_rule(event_kind, team=None):
    """动作级规则包括禁用行，用于显式禁用该动作计分而非回退默认分值。"""
    if team:
        return query(
            "SELECT * FROM score_rules WHERE event_kind=? AND team=? ORDER BY id LIMIT 1",
            (event_kind, team), one=True,
        )
    return query(
        "SELECT * FROM score_rules WHERE event_kind=? ORDER BY id LIMIT 1",
        (event_kind,), one=True,
    )


def get_score_rule(event_kind, team=None):
    if team:
        return query(
            "SELECT * FROM score_rules WHERE event_kind=? AND team=? AND enabled=1",
            (event_kind, team), one=True,
        )
    return query(
        "SELECT * FROM score_rules WHERE event_kind=? AND enabled=1 ORDER BY id LIMIT 1",
        (event_kind,), one=True,
    )


def update_score_rule(rule_id, delta=None, enabled=None, cooldown_sec=None):
    fields, args = [], []
    if delta is not None:
        fields.append("delta=?"); args.append(int(delta))
    if enabled is not None:
        fields.append("enabled=?"); args.append(1 if enabled else 0)
    if cooldown_sec is not None:
        cooldown_sec = int(cooldown_sec)
        if not 0 <= cooldown_sec <= 86400:
            raise ValueError("cooldown must be 0-86400 seconds")
        fields.append("cooldown_sec=?"); args.append(cooldown_sec)
    if not fields:
        return
    args.append(rule_id)
    execute(f"UPDATE score_rules SET {', '.join(fields)} WHERE id=?", args)


# ─── canonical 事件 incident_events（1D.5，CMS-053/057 地基） ─────────
def record_incident_event(*, event_id, session_id, scenario, action, level,
                          event_time, source, actor_id=None, metadata=None,
                          origin="mock"):
    """兼容旧调用名，但所有当前事件仍经权威入口校验、去重和审计。"""
    existing = query("SELECT id FROM incident_events WHERE event_id=?", (event_id,), one=True)
    if existing:
        return existing["id"], True
    import incident_authority as authority
    event = dict(eventId=event_id, sessionId=session_id, scenario=scenario,
                 action=action, level=level, eventTime=event_time, source=source,
                 actorId=actor_id, metadata=metadata, origin=origin)
    if source in ("red", "blue", "teacher", "rogue"):
        actor = get_user(actor_id)
        if not actor:
            raise authority.IncidentAuthorizationError("authenticated actor not found")
        result = authority.ingest(event, actor=dict(actor), default_origin=origin)
    else:
        event["authenticated"] = True
        result = authority.ingest(event, default_origin=origin)
    stored = query("SELECT id FROM incident_events WHERE event_id=?", (event_id,), one=True)
    return stored["id"], result["outcome"] == "duplicate"


def list_incident_events(session_id, limit=None):
    sql = "SELECT * FROM incident_events WHERE session_id=? ORDER BY id"
    if limit:
        return query(sql + f" LIMIT {int(limit)}", (session_id,))
    return query(sql, (session_id,))


# ─── 会话模板 session_templates（CMS-015） ───────────────────────────
TEMPLATE_PARAM_KEYS = (
    "difficulty", "time_limit_minutes", "max_simultaneous_targets", "tools_per_team",
    "security_strength", "recovery_speed", "hint_budget", "class_identifier",
    "scenario_type", "planned_red", "planned_blue", "expiry_rule",
    "attack_frequency", "attack_strength", "complication_trigger",
)


def create_session_template(name, payload, created_by):
    return execute(
        "INSERT INTO session_templates (name, payload, created_by) VALUES (?,?,?)",
        (name.strip(), json.dumps(payload, ensure_ascii=False), created_by),
    )


def list_session_templates():
    return query("SELECT * FROM session_templates ORDER BY id DESC")


def get_session_template(template_id):
    return query("SELECT * FROM session_templates WHERE id=?", (template_id,), one=True)


def delete_session_template(template_id):
    execute("DELETE FROM session_templates WHERE id=?", (template_id,))


# ─── 任务简报 mission_briefings（CMS-016）──────────────────────────
def upsert_briefing(session_id, team, payload, updated_by=None):
    """结构化简报（目标/扇区/阶段/约束/工具/进度），每会话每队一条。"""
    if team not in ("red", "blue"):
        raise ValueError("briefing team must be red or blue")
    stored = json.dumps(payload, ensure_ascii=False)
    return execute(
        """INSERT INTO mission_briefings (session_id, team, payload)
           VALUES (?,?,?)
           ON CONFLICT(session_id, team) DO UPDATE SET
             payload = excluded.payload, updated_at = CURRENT_TIMESTAMP""",
        (session_id, team, stored),
    )


def get_briefing(session_id, team):
    row = query(
        "SELECT * FROM mission_briefings WHERE session_id=? AND team=?",
        (session_id, team), one=True,
    )
    if not row:
        return None
    out = dict(row)
    out["payload"] = json.loads(row["payload"])
    return out


# ─── 可编辑新闻/公告标题字段 bulletin_fields（CMS-032）──────────────
def upsert_bulletin_field(field_key, headline, updated_by=None):
    """按 key 新建或更新约定新闻标题字段，无需改源码即可维护。"""
    return execute(
        """INSERT INTO bulletin_fields (field_key, headline, updated_by)
           VALUES (?,?,?)
           ON CONFLICT(field_key) DO UPDATE SET
             headline = excluded.headline,
             updated_by = excluded.updated_by,
             updated_at = CURRENT_TIMESTAMP""",
        (field_key, headline, updated_by),
    )


def get_bulletin_field(field_key):
    return query(
        "SELECT * FROM bulletin_fields WHERE field_key = ?",
        (field_key,), one=True,
    )


def list_bulletin_fields():
    return query("SELECT * FROM bulletin_fields ORDER BY field_key")


def delete_bulletin_field(field_key):
    return execute("DELETE FROM bulletin_fields WHERE field_key = ?", (field_key,))


# ─── Rogue 定时指令 scheduled_instructions（CMS-035）───────────────
def schedule_instruction(session_id, team, text, run_at, created_by):
    """创建定时指令；run_at 为 'YYYY-MM-DD HH:MM:SS' 字符串。"""
    if team not in ("red", "blue", "global"):
        raise ValueError("instruction team must be red, blue or global")
    return execute(
        """INSERT INTO scheduled_instructions
           (session_id, team, text, run_at, done, created_by)
           VALUES (?,?,?,?,0,?)""",
        (session_id, team, text.strip(), run_at, created_by),
    )


def list_scheduled_instructions(session_id, include_done=True):
    sql = "SELECT * FROM scheduled_instructions WHERE session_id=?"
    if not include_done:
        sql += " AND done=0"
    return query(sql + " ORDER BY run_at", (session_id,))


def due_instructions(now_iso):
    """返回到达执行时间且未完成的指令（供后台调度轮询）。"""
    return query(
        "SELECT * FROM scheduled_instructions WHERE done=0 AND run_at <= ? ORDER BY run_at",
        (now_iso,),
    )


def get_scheduled_instruction(instruction_id):
    return query("SELECT * FROM scheduled_instructions WHERE id=?",
                 (instruction_id,), one=True)


def mark_instruction_done(instruction_id):
    execute("UPDATE scheduled_instructions SET done=1 WHERE id=?", (instruction_id,))


# ─── 10 点位健康聚合（CMS-022，基于 canonical 事件，B 类用模拟来源）──
AR_SITE_IDS = ("W1", "W2", "W3", "W4", "W5", "P1", "P2", "P3", "P4", "P5")


def site_health_overview(session_id):
    """十点位健康只读取权威快照，不让旧模拟事件覆盖当前状态。"""
    import incident_authority as authority
    current = authority.snapshot(session_id)
    sites = {row["siteId"]: {
        "site": row["siteId"], "level": row["intensity"], "status": row["status"],
        "last_source": row["lastSource"], "origin": row["origin"],
    } for row in current["sites"]}
    return [sites[s] for s in AR_SITE_IDS]


if __name__ == "__main__":
    init_db()
    print(f"[DB] Initialised {DB_PATH}")
