# -*- coding: utf-8 -*-
"""
======================================================================
  Dreemar CMS — 版本化数据库迁移框架（CMS-061）
======================================================================

  设计目标（气隙 / SQLite / 无第三方迁移工具）：
    * 每张库维护 schema_migrations 表，记录已应用版本；
    * 迁移按版本号顺序执行，每个版本只应用一次；
    * 全部 DDL 幂等（CREATE TABLE IF NOT EXISTS + 受保护 ALTER），
      在全新库与已存在的旧库上都能安全运行；
    * 不删除、不破坏既有 8 张表与既有数据。

  由 database.init_db() 在基础 SCHEMA 建表后调用 run_all(conn)。
  新增结构一律在本文件追加更高版本的迁移步骤，不要再回头改旧步骤。
"""

# 迁移版本号（整数，单调递增）。每个元组：(version, name, callable)
# callable 签名：step(conn) -> None，仅允许 DDL / 幂等数据准备。


def _has_column(conn, table, column):
    cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]
    return column in cols


def _add_column(conn, table, column, decl):
    """SQLite 不支持 ADD COLUMN IF NOT EXISTS，故先查信息架构再决定。"""
    if not _has_column(conn, table, column):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def _table_exists(conn, table):
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


# ─── 迁移步骤 ────────────────────────────────────────────────────────

def m001_foundation_tables(conn):
    """批次0 地基：迁移登记表、统一配置、可编辑计分规则、canonical 事件表。"""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version    INTEGER PRIMARY KEY,
            name       TEXT,
            applied_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        -- CMS-063 统一服务配置（非密项明文；密项仅存密文引用，is_secret=1）
        CREATE TABLE IF NOT EXISTS app_config (
            key         TEXT PRIMARY KEY,
            value       TEXT,
            value_type  TEXT DEFAULT 'str',   -- str|int|bool|json|secret
            is_secret   INTEGER DEFAULT 0,
            updated_by  INTEGER,
            updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        -- CMS-046 可编辑计分规则表（把 app.py 硬编码分值迁出，默认值 1:1 保留）
        CREATE TABLE IF NOT EXISTS score_rules (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            event_kind   TEXT NOT NULL,       -- 事件种类
            team         TEXT NOT NULL,       -- red|blue|any
            delta        INTEGER NOT NULL,    -- 分值增量（带符号）
            cooldown_sec INTEGER DEFAULT 0,   -- 同类事件冷却（秒），0 表示不限
            enabled      INTEGER DEFAULT 1,
            note         TEXT
        );

        -- 合同 1D.5 canonical 事件表；event_id 为幂等唯一键（CMS-053/057 地基）
        CREATE TABLE IF NOT EXISTS incident_events (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id   TEXT UNIQUE NOT NULL,   -- 幂等键（1D.5 eventId）
            session_id INTEGER,
            scenario   TEXT,                  -- POWER_STATION_ATTACK|WATER_ATTACK
            action     TEXT,                  -- SET_LEVEL|CLEAR|RESET|DEFEND|PAUSE
            level      INTEGER,               -- 0-5
            event_time TEXT,
            source     TEXT,                  -- red|blue|teacher|rogue|tlr|simulator
            actor_id   INTEGER,
            metadata   TEXT,                  -- JSON
            origin     TEXT DEFAULT 'mock',   -- mock|live|manual 显式标注（1D.5）
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        -- CMS-015 会话模板（配置快照，不含学生身份）
        CREATE TABLE IF NOT EXISTS session_templates (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            payload     TEXT NOT NULL,        -- 会话参数 JSON 快照
            created_by  INTEGER,
            created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        -- CMS-016 结构化任务简报
        CREATE TABLE IF NOT EXISTS mission_briefings (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id  INTEGER,
            team        TEXT NOT NULL,        -- red|blue
            payload     TEXT NOT NULL,        -- 目标/扇区/阶段/约束/工具/进度 JSON
            updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(session_id, team)
        );

        -- CMS-032 可编辑新闻/公告标题字段（不改源码即可维护）
        CREATE TABLE IF NOT EXISTS bulletin_fields (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            field_key   TEXT UNIQUE NOT NULL,
            headline    TEXT,
            updated_by  INTEGER,
            updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        -- CMS-035 Rogue 定时指令
        CREATE TABLE IF NOT EXISTS scheduled_instructions (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id  INTEGER,
            team        TEXT,                 -- red|blue|global
            text        TEXT NOT NULL,
            run_at      DATETIME NOT NULL,
            done        INTEGER DEFAULT 0,
            created_by  INTEGER,
            created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        -- CMS-005 数据保留/删除作业留痕
        CREATE TABLE IF NOT EXISTS data_retention_log (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            action      TEXT NOT NULL,        -- cleanup|delete_records|policy_change
            scope       TEXT,
            detail      TEXT,
            actor_id    INTEGER,
            created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        """
    )


def m002_audit_and_column_extensions(conn):
    """批次0 地基：审计哈希链列 + 各业务表向后兼容加列。"""
    # CMS-062 审计增强：来源 IP、关联会话、结果、哈希链
    _add_column(conn, "audit_log", "ip", "TEXT")
    _add_column(conn, "audit_log", "session_id", "INTEGER")
    _add_column(conn, "audit_log", "result", "TEXT")        # allowed|denied
    _add_column(conn, "audit_log", "prev_hash", "TEXT")
    _add_column(conn, "audit_log", "row_hash", "TEXT")

    # CMS-003 账号停用
    _add_column(conn, "users", "is_disabled", "INTEGER DEFAULT 0")

    # CMS-007/012/014 会话扩展字段
    _add_column(conn, "sessions", "class_identifier", "TEXT")
    _add_column(conn, "sessions", "scenario_type", "TEXT")
    _add_column(conn, "sessions", "planned_red", "INTEGER")
    _add_column(conn, "sessions", "planned_blue", "INTEGER")
    _add_column(conn, "sessions", "expiry_rule", "TEXT DEFAULT 'end'")
    _add_column(conn, "sessions", "attack_frequency", "TEXT")
    _add_column(conn, "sessions", "attack_strength", "TEXT")
    _add_column(conn, "sessions", "complication_trigger", "TEXT")

    # CMS-039/041 通信：定向私聊收件人、投递状态
    _add_column(conn, "chat_messages", "recipient_id", "INTEGER")
    _add_column(conn, "chat_messages", "delivery_status", "TEXT DEFAULT 'delivered'")

    # CMS-031 逐事故批注
    _add_column(conn, "events", "annotation", "TEXT")


def m003_default_config(conn):
    """CMS-063/005/024 默认配置项（存在则不覆盖，允许管理员后续修改）。"""
    defaults = [
        ("session_lifetime_minutes", "480", "int", 0),    # CMS-001 会话绝对有效期
        ("idle_timeout_minutes", "60", "int", 0),          # CMS-001 空闲超时
        ("retention_days", "180", "int", 0),               # CMS-005 训练数据保留期
        ("patch_duration_seconds", "30", "int", 0),        # CMS-024 补丁时长（基线30s）
        ("local_timezone", "Australia/Melbourne", "str", 0),
        ("five_stage_timer_enabled", "0", "bool", 0),      # CMS-055 可选五段计时
    ]
    for key, value, vtype, is_secret in defaults:
        conn.execute(
            "INSERT OR IGNORE INTO app_config (key, value, value_type, is_secret) "
            "VALUES (?,?,?,?)",
            (key, value, vtype, is_secret),
        )


def m004_default_score_rules(conn):
    """CMS-046 把既有硬编码分值 1:1 迁入可编辑规则表（只在空表时播种）。"""
    count = conn.execute("SELECT COUNT(*) AS n FROM score_rules").fetchone()["n"]
    if count:
        return
    # 与 app.py 既有玩法保持一致的默认规则（delta 带符号，team 为受益方）
    rules = [
        ("attack_success", "red", 10, 0, "Default points for a successful attack"),
        ("attack_blocked", "blue", 5, 0, "Attack blocked by a patch; Blue Team points"),
        ("defence", "blue", 8, 0, "Successful defence action"),
        ("passive_tick", "red", 1, 0, "Passive Red Team points while an attack is active and undefended; interval varies by difficulty"),
        ("teacher_adjust", "any", 0, 0, "Teacher score adjustment; values are supplied by the caller"),
        ("rogue_nudge", "any", 5, 0, "Rogue limited score adjustment (+5 / sabotage -5)"),
        ("hint_issued", "red", 0, 0, "Hints have no score penalty; they are counted for budget control"),
    ]
    for kind, team, delta, cooldown, note in rules:
        conn.execute(
            "INSERT INTO score_rules (event_kind, team, delta, cooldown_sec, enabled, note) "
            "VALUES (?,?,?,1,?,?)",
            (kind, team, delta, cooldown, note),
        )


def m005_user_session_credentialing(conn):
    """批次1：用户会话令牌（CMS-004 改密后旧凭证失效）与资料更新时间。"""
    _add_column(conn, "users", "session_token", "TEXT")
    _add_column(conn, "users", "updated_at", "DATETIME")


def m006_session_patch_override(conn):
    """批次3 CMS-024：会话级补丁时长覆盖（可空，空则读全局 app_config）。"""
    _add_column(conn, "sessions", "patch_duration_seconds", "INTEGER")


def m007_target_availability(conn):
    """批次3 CMS-034：并发症导致的目标可用性状态（normal/degraded/offline）。"""
    _add_column(conn, "scenario_state", "target_availability", "TEXT DEFAULT 'normal'")
    _add_column(conn, "scenario_state", "active_complication", "TEXT")


def m008_direct_chat_channel(conn):
    """批次4 CMS-039：扩展 chat_messages 的频道 CHECK 以支持个人私聊 'direct'。

    SQLite 无法直接 ALTER CHECK 约束，采用标准 12 步重建表；保留 m002 已加的
    recipient_id / delivery_status 列与全部既有数据。幂等：仅当旧约束不含 direct。
    """
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='chat_messages'"
    ).fetchone()
    existing_sql = row["sql"] if row else ""
    if "'direct'" in existing_sql:
        return
    conn.executescript(
        """
        CREATE TABLE chat_messages_new (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id      INTEGER REFERENCES sessions(id),
            user_id         INTEGER REFERENCES users(id),
            channel         TEXT NOT NULL CHECK(channel IN
                                ('red','blue','global','teacher_private','direct')),
            message         TEXT NOT NULL,
            recipient_id    INTEGER,
            delivery_status TEXT DEFAULT 'delivered',
            ts              DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO chat_messages_new
            (id, session_id, user_id, channel, message, recipient_id, delivery_status, ts)
        SELECT id, session_id, user_id, channel, message, recipient_id,
               delivery_status, ts FROM chat_messages;
        DROP TABLE chat_messages;
        ALTER TABLE chat_messages_new RENAME TO chat_messages;
        """
    )
    # CMS-040 倒计时预警阈值（秒），到达该剩余时间发一次全局预警
    conn.execute(
        "INSERT OR IGNORE INTO app_config (key, value, value_type, is_secret) "
        "VALUES ('countdown_warning_seconds','60','int',0)"
    )


def m009_difficulty_and_diagnostic_records(conn):
    """CMS-011 独立难度档、CMS-063 本地密钥元数据、CMS-064 错误诊断。"""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS difficulty_profiles (
            level TEXT PRIMARY KEY CHECK(level IN ('easy','medium','hard')),
            label TEXT NOT NULL,
            default_severity TEXT NOT NULL
                CHECK(default_severity IN ('LOW','MEDIUM','HIGH','CRITICAL')),
            tick_interval_seconds INTEGER NOT NULL CHECK(tick_interval_seconds BETWEEN 1 AND 600),
            max_simultaneous_targets INTEGER NOT NULL CHECK(max_simultaneous_targets BETWEEN 1 AND 3),
            tools_per_team INTEGER NOT NULL CHECK(tools_per_team BETWEEN 3 AND 11),
            security_strength INTEGER NOT NULL CHECK(security_strength BETWEEN 1 AND 3),
            recovery_speed INTEGER NOT NULL CHECK(recovery_speed BETWEEN 1 AND 3),
            hint_budget INTEGER NOT NULL CHECK(hint_budget BETWEEN 1 AND 50),
            updated_by INTEGER,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS system_errors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            component TEXT NOT NULL,
            error_type TEXT NOT NULL,
            message TEXT NOT NULL,
            recoverable INTEGER DEFAULT 1,
            session_id INTEGER,
            occurred_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            resolved_at DATETIME
        );
        CREATE INDEX IF NOT EXISTS idx_system_errors_unresolved
            ON system_errors(component, resolved_at, id);

        CREATE TABLE IF NOT EXISTS app_metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    profiles = [
        ("easy", "Easy", "MEDIUM", 10, 1, 11, 3, 3, 8),
        ("medium", "Medium", "HIGH", 5, 2, 7, 2, 2, 5),
        ("hard", "Hard", "CRITICAL", 3, 3, 3, 1, 1, 3),
    ]
    for row in profiles:
        conn.execute(
            """INSERT OR IGNORE INTO difficulty_profiles
               (level, label, default_severity, tick_interval_seconds,
                max_simultaneous_targets, tools_per_team, security_strength,
                recovery_speed, hint_budget) VALUES (?,?,?,?,?,?,?,?,?)""",
            row,
        )
    _add_column(conn, "app_config", "storage_format", "TEXT DEFAULT 'plaintext'")
    # 仅存不可逆指纹，绝不保存或打印密钥；安装文档说明部署时如何轮换。
    import secret_store
    conn.execute(
        "INSERT OR REPLACE INTO app_metadata (key, value) VALUES ('config_key_fingerprint', ?)",
        (secret_store.fingerprint(),),
    )


def m010_atomic_score_ledger(conn):
    """CMS-046：事件与实际计分同事务写入，支持完整复算和复位边界。"""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS score_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL UNIQUE REFERENCES events(id),
            session_id INTEGER NOT NULL REFERENCES sessions(id),
            event_kind TEXT NOT NULL,
            red_delta INTEGER NOT NULL DEFAULT 0,
            blue_delta INTEGER NOT NULL DEFAULT 0,
            reason TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_score_ledger_session
            ON score_ledger(session_id, id);
        """
    )
    _add_column(conn, "events", "epoch", "INTEGER DEFAULT 0")
    _add_column(conn, "sessions", "score_epoch", "INTEGER DEFAULT 0")


def m011_complete_action_rules(conn):
    """CMS-046：逐攻防动作登记原精确分值，避免通用规则冒充实际配置。"""
    rules = []
    attacks = {
        "power_attack": 5, "water_attack": 5, "multi_attack": 8, "escalate": 5,
        "network_breach": 3, "disrupt_comms": 2, "system_overload": 8,
        "traffic_attack": 6, "data_extraction": 7, "escalate_privileges": 5,
        "disable_security": 9,
    }
    defences = {
        "strengthen_firewall": (-5, 5), "isolate_system": (-10, 5),
        "restore_backup": (-15, 10), "emergency_response": (-20, 15),
        "patch_vulnerability": (0, 5), "lock_down_access": (0, 3),
        "increase_security": (0, 5), "monitor_traffic": (0, 5),
        "recover_infra": (-10, 8), "protect_assets": (0, 6),
    }
    for action, red in attacks.items():
        rules.append((f"attack:{action}", "red", red, 10,
                      "Original Red attack delta; editable; cooldown is seconds"))
    rules.append(("attack:disable_security", "blue", -5, 10,
                  "Original Blue penalty when security layers are disabled"))
    for action, (red, blue) in defences.items():
        rules.append((f"defence:{action}", "red", red, 0,
                      "Original Red defence effect before strength/recovery multiplier"))
        rules.append((f"defence:{action}", "blue", blue, 0,
                      "Original Blue defence effect before strength/recovery multiplier"))
    for kind, team, delta, cooldown, note in rules:
        conn.execute(
            """INSERT INTO score_rules (event_kind, team, delta, cooldown_sec, enabled, note)
               SELECT ?,?,?,?,1,? WHERE NOT EXISTS (
                   SELECT 1 FROM score_rules WHERE event_kind=? AND team=?
               )""",
            (kind, team, delta, cooldown, note, kind, team),
        )
    conn.execute(
        "UPDATE score_rules SET note=? WHERE event_kind IN ('attack_success','defence')",
        ("Legacy generic baseline; per-action rules take precedence",),
    )


def m012_authoritative_incident_state(conn):
    """CMS-044/053/054：持久权威场景、带序号的输入事件和教师安全锁。

    scenario 采用 POWER / WATER 的短规范值；适配器负责映射合同中的
    POWER_STATION_ATTACK / WATER_ATTACK。每条已处理事件都保留来源与接收
    序号，不能用 incident_events 的插入先后替代权威版本判断。
    """
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS authoritative_scenarios (
            session_id INTEGER NOT NULL REFERENCES sessions(id),
            scenario TEXT NOT NULL CHECK(scenario IN ('POWER','WATER')),
            level INTEGER NOT NULL DEFAULT 0 CHECK(level BETWEEN 0 AND 5),
            version INTEGER NOT NULL DEFAULT 0,
            epoch INTEGER NOT NULL DEFAULT 0,
            last_event_id TEXT,
            last_event_time TEXT,
            last_source TEXT,
            origin TEXT NOT NULL DEFAULT 'manual' CHECK(origin IN ('mock','live','manual')),
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(session_id, scenario, epoch)
        );

        CREATE TABLE IF NOT EXISTS incident_event_receipts (
            event_id TEXT PRIMARY KEY,
            request_hash TEXT NOT NULL,
            session_id INTEGER NOT NULL REFERENCES sessions(id),
            scenario TEXT NOT NULL CHECK(scenario IN ('POWER','WATER')),
            action TEXT NOT NULL,
            level INTEGER CHECK(level BETWEEN 0 AND 5),
            event_time TEXT NOT NULL,
            received_order INTEGER NOT NULL UNIQUE,
            source TEXT NOT NULL,
            actor_id INTEGER,
            metadata TEXT NOT NULL DEFAULT '{}',
            origin TEXT NOT NULL CHECK(origin IN ('mock','live','manual')),
            outcome TEXT NOT NULL CHECK(outcome IN
                ('applied','duplicate','ignored_stale','ignored_level',
                 'rejected_lock','rejected_session')),
            outcome_reason TEXT,
            applied_version INTEGER,
            epoch INTEGER NOT NULL DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE UNIQUE INDEX IF NOT EXISTS ux_incident_receipt_order
            ON incident_event_receipts(received_order);
        CREATE INDEX IF NOT EXISTS idx_incident_receipts_session
            ON incident_event_receipts(session_id, epoch, received_order);

        CREATE TABLE IF NOT EXISTS teacher_overrides (
            session_id INTEGER NOT NULL REFERENCES sessions(id),
            scenario TEXT NOT NULL CHECK(scenario IN ('POWER','WATER')),
            epoch INTEGER NOT NULL DEFAULT 0,
            active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
            level INTEGER NOT NULL DEFAULT 0 CHECK(level BETWEEN 0 AND 5),
            reason TEXT NOT NULL,
            actor_id INTEGER,
            actor_name TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            released_at DATETIME,
            released_by INTEGER,
            PRIMARY KEY(session_id, scenario, epoch)
        );
        CREATE INDEX IF NOT EXISTS idx_teacher_override_active
            ON teacher_overrides(session_id, scenario, epoch, active);

        CREATE TABLE IF NOT EXISTS sync_outbox (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel TEXT NOT NULL,
            session_id INTEGER NOT NULL REFERENCES sessions(id),
            scenario TEXT NOT NULL,
            epoch INTEGER NOT NULL DEFAULT 0,
            authority_version INTEGER NOT NULL,
            payload TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK(status IN ('pending','sent','failed','superseded')),
            attempt_count INTEGER NOT NULL DEFAULT 0,
            last_error TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            sent_at DATETIME,
            UNIQUE(channel,session_id,scenario,epoch,authority_version)
        );
        CREATE INDEX IF NOT EXISTS idx_sync_outbox_pending
            ON sync_outbox(channel,status,session_id,id);
        """
    )
    conn.execute(
        """INSERT OR IGNORE INTO app_config (key,value,value_type,is_secret)
           VALUES ('defence_deescalation_policy','clear','str',0)"""
    )
    conn.execute(
        """INSERT OR IGNORE INTO app_config (key,value,value_type,is_secret)
           VALUES ('defence_deescalation_levels','2','int',0)"""
    )
    conn.execute(
        """INSERT OR IGNORE INTO app_config (key,value,value_type,is_secret)
           VALUES ('locked_incident_policy','reject','str',0)"""
    )


def m013_authority_sequence_and_override(conn):
    """补充可选来源序号与覆盖类型；不改写既有事件和审计证据。"""
    _add_column(conn, "authoritative_scenarios", "last_sequence", "INTEGER")
    _add_column(conn, "teacher_overrides", "override_kind",
                "TEXT NOT NULL DEFAULT 'lock' CHECK(override_kind IN ('lock','pause'))")


def m014_tv1_persistent_broadcast_queue(conn):
    """TV1 是唯一新闻频道，不是事故点位；持久 cue 与设备确认分离。"""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS tv1_broadcast_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cue_id TEXT NOT NULL UNIQUE,
            session_id INTEGER NOT NULL REFERENCES sessions(id),
            epoch INTEGER NOT NULL,
            channel TEXT NOT NULL DEFAULT 'TV1' CHECK(channel='TV1'),
            scenario TEXT NOT NULL CHECK(scenario IN ('POWER','WATER')),
            global_level INTEGER NOT NULL CHECK(global_level BETWEEN 1 AND 5),
            site_id TEXT NOT NULL,
            media_id TEXT NOT NULL,
            media_file TEXT NOT NULL,
            headline TEXT NOT NULL,
            event_id TEXT,
            source TEXT NOT NULL,
            origin TEXT NOT NULL CHECK(origin IN ('mock','live','manual')),
            priority INTEGER NOT NULL DEFAULT 40,
            sequence INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued'
                CHECK(status IN ('queued','playing','stopped')),
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            started_at DATETIME,
            stopped_at DATETIME,
            stop_reason TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_tv1_session_order
            ON tv1_broadcast_queue(session_id,epoch,status,priority,sequence);
        CREATE TABLE IF NOT EXISTS tv1_delivery_receipts (
            cue_id TEXT NOT NULL REFERENCES tv1_broadcast_queue(cue_id),
            device_id TEXT NOT NULL,
            epoch INTEGER NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('presented','completed')),
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(cue_id,device_id,status)
        );
        """
        )


def m015_branding_config(conn):
    """CMS-063：软件标题改为可配置，避免每次改名都要改源码重部署。

    客户 2026-11-30 要求 CMS 软件标题改为 Techtroplois。默认值在此播种，
    管理员后续可在 Administration → System Operations → Service Configuration
    改写，不需要改代码（每次修改都会写审计日志）。
    """
    conn.execute(
        "INSERT OR IGNORE INTO app_config (key, value, value_type, is_secret) "
        "VALUES (?,?,?,?)",
        ("app_title", "Techtroplois", "str", 0),
    )


# 注册表：版本号必须唯一且递增
_STEPS = [
    (1, "foundation_tables", m001_foundation_tables),
    (2, "audit_and_column_extensions", m002_audit_and_column_extensions),
    (3, "default_config", m003_default_config),
    (4, "default_score_rules", m004_default_score_rules),
    (5, "user_session_credentialing", m005_user_session_credentialing),
    (6, "session_patch_override", m006_session_patch_override),
    (7, "target_availability", m007_target_availability),
    (8, "direct_chat_channel", m008_direct_chat_channel),
    (9, "difficulty_and_diagnostic_records", m009_difficulty_and_diagnostic_records),
    (10, "atomic_score_ledger", m010_atomic_score_ledger),
    (11, "complete_action_rules", m011_complete_action_rules),
    (12, "authoritative_incident_state", m012_authoritative_incident_state),
    (13, "authority_sequence_and_override", m013_authority_sequence_and_override),
    (14, "tv1_persistent_broadcast_queue", m014_tv1_persistent_broadcast_queue),
    (15, "branding_config", m015_branding_config),
]


def applied_versions(conn):
    if not _table_exists(conn, "schema_migrations"):
        return set()
    rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
    return {r["version"] for r in rows}


def run_all(conn):
    """按顺序执行所有未应用的迁移；每步独立记录版本。"""
    for version, name, step in sorted(_STEPS, key=lambda t: t[0]):
        if not _table_exists(conn, "schema_migrations"):
            # m001 会创建该表，因此首个版本无法预先登记，先执行再登记
            step(conn)
            conn.execute(
                "INSERT INTO schema_migrations (version, name) VALUES (?,?)",
                (version, name),
            )
            continue
        if version in applied_versions(conn):
            continue
        step(conn)
        conn.execute(
            "INSERT INTO schema_migrations (version, name) VALUES (?,?)",
            (version, name),
        )
    conn.commit()


def current_version(conn):
    if not _table_exists(conn, "schema_migrations"):
        return 0
    row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
    return row["v"] or 0
