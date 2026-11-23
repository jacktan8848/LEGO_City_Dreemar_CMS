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

import json
import sqlite3
from pathlib import Path

from flask_bcrypt import generate_password_hash

DB_PATH = Path(__file__).resolve().parent / "cms.db"

ROLES     = ("dreemar_admin", "teacher", "red_team", "blue_team", "rogue_admin")
TEAMS     = ("red", "blue", "observer")
CHANNELS  = ("red", "blue", "global", "teacher_private")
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
    pw_hash = generate_password_hash(password).decode("utf-8")
    execute("UPDATE users SET password_hash = ? WHERE id = ?", (pw_hash, user_id))


def delete_user(user_id):
    execute("DELETE FROM session_participants WHERE user_id = ?", (user_id,))
    execute("DELETE FROM users WHERE id = ?", (user_id,))


# ─── Sessions ────────────────────────────────────────────────────────
def create_session(name, created_by, difficulty="medium", time_limit_minutes=None,
                   max_simultaneous_targets=3, tools_per_team=11,
                   security_strength=2, recovery_speed=2, hint_budget=None):
    session_id = execute(
        """INSERT INTO sessions
           (name, created_by, difficulty, time_limit_minutes,
            max_simultaneous_targets, tools_per_team,
            security_strength, recovery_speed, hint_budget)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (name.strip(), created_by, difficulty, time_limit_minutes,
         max_simultaneous_targets, tools_per_team,
         security_strength, recovery_speed, hint_budget),
    )
    ensure_state(session_id)
    return session_id


SESSION_PARAM_FIELDS = {
    "difficulty", "max_simultaneous_targets", "tools_per_team",
    "security_strength", "recovery_speed", "hint_budget", "time_limit_minutes",
    "ari_level",
}


def update_session_params(session_id, **fields):
    bad = set(fields) - SESSION_PARAM_FIELDS
    if bad:
        raise ValueError(f"invalid session params: {bad}")
    if not fields:
        return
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
def save_chat(session_id, user_id, channel, message):
    if channel not in CHANNELS:
        raise ValueError(f"invalid channel: {channel}")
    return execute(
        "INSERT INTO chat_messages (session_id, user_id, channel, message) VALUES (?,?,?,?)",
        (session_id, user_id, channel, message),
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


def chat_counts_by_channel(session_id):
    rows = query(
        "SELECT channel, COUNT(*) AS n FROM chat_messages WHERE session_id = ? GROUP BY channel",
        (session_id,),
    )
    return {r["channel"]: r["n"] for r in rows}


# ─── Scenario state ──────────────────────────────────────────────────
def ensure_state(session_id):
    execute(
        "INSERT OR IGNORE INTO scenario_state (session_id) VALUES (?)",
        (session_id,),
    )


def get_state(session_id):
    ensure_state(session_id)
    return query(
        "SELECT * FROM scenario_state WHERE session_id = ?", (session_id,), one=True
    )


ALLOWED_STATE_FIELDS = {
    "power_status", "water_status", "red_score", "blue_score", "severity", "active_attack",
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
def write_audit(actor_id, actor_name, action, entity_type=None, entity_id=None, detail=None):
    """Append an immutable audit entry. Never updated or removed by the app."""
    return execute(
        """INSERT INTO audit_log (actor_id, actor_name, action, entity_type, entity_id, detail)
           VALUES (?,?,?,?,?,?)""",
        (actor_id, actor_name, action, entity_type, entity_id,
         json.dumps(detail, ensure_ascii=False) if isinstance(detail, (dict, list)) else detail),
    )


def list_audit(limit=200):
    return query(
        "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
    )


if __name__ == "__main__":
    init_db()
    print(f"[DB] Initialised {DB_PATH}")
