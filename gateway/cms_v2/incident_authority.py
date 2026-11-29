# -*- coding: utf-8 -*-
"""CMS-044/053/054：单一权威事件入口、幂等/顺序、教师锁与规范化快照。

此模块只访问 CMS 自己的 SQLite 数据库，不访问或修改旧网关。外部 TLR
schema 在适配器边界映射后才可进入；Unity 只消费本模块生成的快照。
"""
import hashlib
import json
import time
from datetime import datetime, timedelta, timezone

import database as db

SCENARIOS = ("POWER", "WATER")
SCENARIO_ALIASES = {
    "POWER": "POWER",
    "POWER_STATION_ATTACK": "POWER",
    "WATER": "WATER",
    "WATER_ATTACK": "WATER",
}
ACTIONS = {"SET_LEVEL", "CLEAR", "RESET", "DEFEND", "PAUSE", "RELEASE_OVERRIDE"}
SOURCE_ROLES = {
    "red": "red_team",
    "blue": "blue_team",
    "teacher": "teacher",
    "rogue": "rogue_admin",
    "simulator": None,
    "tlr": None,
    "system": None,
}
LOCKED_LEVEL_ACTIONS = {"SET_LEVEL", "CLEAR", "RESET"}
ATTACK_ACTIONS = {"SET_LEVEL"}
DEFENCE_ACTIONS = {"CLEAR", "DEFEND"}
MAX_EVENT_CLOCK_SKEW = timedelta(minutes=5)
SCHEMA_VERSION = 1


class IncidentValidationError(ValueError):
    """可由 HTTP 400 表达的输入校验错误。"""


class IncidentAuthorizationError(PermissionError):
    """来源身份不匹配（HTTP 403）。"""


class IncidentSessionError(RuntimeError):
    """没有可写入的会话（HTTP 404/409 由调用层决定）。"""


def utc_now():
    return datetime.now(timezone.utc)


def iso_utc(value):
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def normalize_scenario(value):
    if not isinstance(value, str):
        raise IncidentValidationError("scenario is required")
    scenario = SCENARIO_ALIASES.get(value.strip().upper())
    if not scenario:
        raise IncidentValidationError("scenario must be POWER or WATER")
    return scenario


def _strict_level(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 5:
        raise IncidentValidationError("level must be an integer between 0 and 5")
    return value


def _strict_id(value, name, maximum):
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= maximum:
        raise IncidentValidationError(f"{name} must be a positive integer")
    return value


def parse_event_time(value):
    if not isinstance(value, str) or len(value) > 64:
        raise IncidentValidationError("eventTime must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise IncidentValidationError("eventTime must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise IncidentValidationError("eventTime must include a timezone")
    return parsed.astimezone(timezone.utc)


def _metadata(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise IncidentValidationError("metadata must be an object")
    try:
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                             allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise IncidentValidationError("metadata must contain valid JSON values") from exc
    if len(encoded.encode("utf-8")) > 8192:
        raise IncidentValidationError("metadata exceeds 8 KiB")
    return json.loads(encoded)


def normalize_event(payload, *, default_origin="mock"):
    """严格校验 canonical 输入；不把 severity 字符串冒充 Level。"""
    if not isinstance(payload, dict):
        raise IncidentValidationError("event payload must be an object")
    event_id = payload.get("eventId")
    if not isinstance(event_id, str) or not event_id.strip() or len(event_id.strip()) > 128:
        raise IncidentValidationError("eventId must contain 1-128 characters")
    action = payload.get("action")
    if not isinstance(action, str) or action.strip().upper() not in ACTIONS:
        raise IncidentValidationError("unsupported incident action")
    action = action.strip().upper()
    raw_level = payload.get("level")
    if action in {"SET_LEVEL", "DEFEND"} or raw_level is not None:
        level = _strict_level(raw_level)
    else:
        level = None
    source = payload.get("source")
    if not isinstance(source, str) or source.strip().lower() not in SOURCE_ROLES:
        raise IncidentValidationError("unknown event source")
    source = source.strip().lower()
    if source in ("tlr", "simulator") and not isinstance(payload.get("authenticated"), bool):
        raise IncidentValidationError("external events require explicit authentication evidence")
    if source in ("tlr", "simulator") and not payload["authenticated"]:
        raise IncidentAuthorizationError("external event source is not authorised")
    origin = payload.get("origin", default_origin)
    if origin not in ("mock", "live", "manual"):
        raise IncidentValidationError("origin must be mock, live or manual")
    if source == "tlr" and origin != "live":
        raise IncidentValidationError("TLR input must be labelled live")
    if source != "tlr" and origin == "live":
        raise IncidentValidationError("only authenticated TLR input may be labelled live")
    if action == "DEFEND":
        policy = payload.get("policy", "clear")
        if policy not in ("clear", "decrease"):
            raise IncidentValidationError("defence policy must be clear or decrease")
        decrease_by = payload.get("decreaseBy", 2)
        if isinstance(decrease_by, bool) or not isinstance(decrease_by, int) or not 1 <= decrease_by <= 5:
            raise IncidentValidationError("decreaseBy must be an integer between 1 and 5")
    else:
        policy, decrease_by = None, None
    event_time = parse_event_time(payload.get("eventTime") or iso_utc(utc_now()))
    if abs(utc_now() - event_time) > MAX_EVENT_CLOCK_SKEW:
        raise IncidentValidationError("eventTime is outside the accepted clock-skew window")
    normalized = {
        "eventId": event_id.strip(),
        "sessionId": _strict_id(payload.get("sessionId"), "sessionId", 2**63 - 1),
        "scenario": normalize_scenario(payload.get("scenario")),
        "action": action,
        "level": level,
        "sequence": payload.get("sequence"),
        "epoch": payload.get("epoch"),
        "eventTime": iso_utc(event_time),
        "source": source,
        "actorId": payload.get("actorId"),
        "metadata": _metadata(payload.get("metadata")),
        "origin": origin,
        "policy": policy,
        "decreaseBy": decrease_by,
    }
    if normalized["actorId"] is not None:
        normalized["actorId"] = _strict_id(normalized["actorId"], "actorId", 2**63 - 1)
    if normalized["sequence"] is not None:
        normalized["sequence"] = _strict_id(normalized["sequence"], "sequence", 2**63 - 1)
    if normalized["epoch"] is not None and (isinstance(normalized["epoch"], bool)
            or not isinstance(normalized["epoch"], int) or not 0 <= normalized["epoch"] <= 2**63 - 1):
        raise IncidentValidationError("epoch must be a non-negative integer")
    return normalized


def event_hash(event):
    """绑定完整输入内容；重复 ID 不得被用来替换成另一条事件。"""
    material = {key: event[key] for key in
                ("eventId", "sessionId", "scenario", "action", "level", "eventTime",
                 "source", "actorId", "metadata", "origin", "policy", "decreaseBy", "sequence", "epoch")}
    encoded = json.dumps(material, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def local_intensity(global_level, site_index):
    """合同 1D.2：global N 激活第 1..N 点位，旧点位继续增强。"""
    if isinstance(global_level, bool) or not isinstance(global_level, int) or not 0 <= global_level <= 5:
        raise ValueError("global level must be 0-5")
    if isinstance(site_index, bool) or not isinstance(site_index, int) or not 1 <= site_index <= 5:
        raise ValueError("site index must be 1-5")
    return max(0, global_level - site_index + 1) if site_index <= global_level else 0


def _audit_in_transaction(conn, event, outcome, reason, version=None, epoch=0):
    """审计与状态同一事务提交，避免权威变更成功但审计丢失。"""
    previous = conn.execute("SELECT row_hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    previous_hash = previous["row_hash"] if previous else None
    detail = json.dumps({
        "eventId": event["eventId"], "scenario": event["scenario"],
        "action": event["action"], "level": event["level"], "source": event["source"],
        "origin": event["origin"], "outcome": outcome, "reason": reason,
        "version": version, "epoch": epoch, "metadata": event["metadata"],
    }, ensure_ascii=False, sort_keys=True)
    payload = {
        "actor_id": event["actorId"], "actor_name": event["source"],
        "action": "incident_event", "entity_type": "authoritative_scenario",
        "entity_id": event["sessionId"], "detail": detail, "ip": None,
        "session_id": event["sessionId"],
        "result": "allowed" if outcome in ("applied", "duplicate", "ignored_stale", "ignored_level") else "denied",
    }
    row_hash = db._audit_hash(previous_hash, payload)
    conn.execute(
        """INSERT INTO audit_log
           (actor_id,actor_name,action,entity_type,entity_id,detail,ip,session_id,result,prev_hash,row_hash)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (event["actorId"], event["source"], "incident_event", "authoritative_scenario",
         event["sessionId"], detail, None, event["sessionId"], payload["result"], previous_hash, row_hash),
    )


def _write_incident_history(conn, event, target_level, outcome, reason, version, epoch):
    metadata = dict(event["metadata"])
    metadata.update({"targetLevel": target_level, "authorityOutcome": outcome,
                     "authorityReason": reason, "authorityVersion": version, "epoch": epoch})
    conn.execute(
        """INSERT OR IGNORE INTO incident_events
           (event_id,session_id,scenario,action,level,event_time,source,actor_id,metadata,origin)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (event["eventId"], event["sessionId"], event["scenario"], event["action"],
         target_level, event["eventTime"], event["source"], event["actorId"],
         json.dumps(metadata, ensure_ascii=False), event["origin"]),
    )


def _epoch(conn, session_id):
    row = conn.execute("SELECT COALESCE(score_epoch,0) AS epoch FROM sessions WHERE id=?", (session_id,)).fetchone()
    return int(row["epoch"] or 0)


def _ensure_scenarios(conn, session_id, epoch):
    for scenario in SCENARIOS:
        conn.execute(
            """INSERT OR IGNORE INTO authoritative_scenarios
               (session_id,scenario,epoch,level,version,origin) VALUES (?,?,?,0,0,'manual')""",
            (session_id, scenario, epoch),
        )


def _snapshot_in_transaction(conn, session_id):
    session = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if not session:
        raise IncidentSessionError("session not found")
    epoch = _epoch(conn, session_id)
    _ensure_scenarios(conn, session_id, epoch)
    override_rows = conn.execute(
        """SELECT scenario,level FROM teacher_overrides
           WHERE session_id=? AND epoch=? AND active=1""", (session_id, epoch)).fetchall()
    held_levels = {row["scenario"]: row["level"] for row in override_rows}
    state = conn.execute("SELECT * FROM scenario_state WHERE session_id=?", (session_id,)).fetchone()
    scenarios = {}
    sites = []
    for scenario in SCENARIOS:
        row = conn.execute(
            "SELECT * FROM authoritative_scenarios WHERE session_id=? AND scenario=? AND epoch=?",
            (session_id, scenario, epoch),
        ).fetchone()
        override = conn.execute(
            """SELECT * FROM teacher_overrides
               WHERE session_id=? AND scenario=? AND epoch=? AND active=1""",
            (session_id, scenario, epoch),
        ).fetchone()
        effective_level = row["level"]
        levels = [local_intensity(effective_level, index) for index in range(1, 6)]
        for index, level in enumerate(levels, 1):
            sites.append({
                "siteId": f"{scenario[0]}{index}", "scenario": scenario,
                "intensity": level, "visible": level > 0, "state": "active" if level else "off",
                "status": "compromised" if level >= 4 else "under_attack" if level else "secure",
                "lastSource": row["last_source"], "origin": row["origin"], "version": row["version"],
            })
        scenarios[scenario] = {
            "sites": {
                site["siteId"]: dict(site) for site in sites if site["scenario"] == scenario
            },
            "level": effective_level, "version": row["version"], "epoch": row["epoch"],
            "baseLevel": row["level"], "heldLevel": override["level"] if override else None,
            "effectiveLevel": effective_level,
            "origin": row["origin"], "lastSource": row["last_source"], "lastEventId": row["last_event_id"],
            "updatedAt": row["last_event_time"], "receivedAt": row["updated_at"],
            "lastSequence": row["last_sequence"],
            "localIntensities": levels,
            "activeSites": [
                {"siteId": f"{scenario[0]}{index}", "intensity": level}
                for index, level in enumerate(levels, 1) if level > 0
            ],
            "override": override["override_kind"] if override else None,
            "overrideDetail": {
                "active": bool(override), "level": override["level"] if override else None,
                "reason": override["reason"] if override else None,
                "actorId": override["actor_id"] if override else None,
                "actorName": override["actor_name"] if override else None,
                "createdAt": override["created_at"] if override else None,
            },
        }
    versions = [scenarios[scenario]["version"] for scenario in SCENARIOS]
    return {
        "schema": "cms.authoritative-snapshot.v1", "schemaVersion": SCHEMA_VERSION,
        "sessionId": session_id, "sessionStatus": session["status"], "epoch": epoch,
        "version": max(versions, default=0),
        "scores": {"red": state["red_score"] if state else 0, "blue": state["blue_score"] if state else 0},
        "timer": {"remainingSeconds": session["time_remaining_seconds"]},
        "scenarios": scenarios, "sites": sites,
        "legacyCompatibility": {
            "severity": state["severity"] if state else "LOW",
            "activeAttack": state["active_attack"] if state else None,
            "powerStatus": state["power_status"] if state else "secure",
            "waterStatus": state["water_status"] if state else "secure",
        },
    }


def snapshot(session_id, *, include_news=True, device_id=None):
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        db.ensure_state(session_id, conn=conn)
        result = _snapshot_in_transaction(conn, session_id)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    if include_news:
        import news_service
        result["newsQueue"] = news_service.queue_snapshot(session_id, device_id=device_id)
    return result


def _apply_legacy_projection(conn, session_id):
    """兼容既有 B 类页面；所有值由新权威状态派生，不另建玩法状态。"""
    rows = conn.execute(
        "SELECT * FROM authoritative_scenarios WHERE session_id=? AND epoch=?",
        (session_id, _epoch(conn, session_id)),
    ).fetchall()
    by_scenario = {row["scenario"]: row for row in rows}
    statuses = {scenario: ("under_attack" if by_scenario[scenario]["level"] > 0 else "secure")
                for scenario in SCENARIOS}
    active = "multi" if all(by_scenario[s]["level"] > 0 for s in SCENARIOS) else (
        "power" if by_scenario["POWER"]["level"] > 0 else
        "water" if by_scenario["WATER"]["level"] > 0 else None)
    highest = max((row["level"] for row in rows), default=0)
    conn.execute(
        """UPDATE scenario_state SET power_status=?,water_status=?,active_attack=?,severity=?,
           updated_at=CURRENT_TIMESTAMP WHERE session_id=?""",
        (statuses["POWER"], statuses["WATER"], active,
         (None, "LOW", "LOW", "MEDIUM", "HIGH", "CRITICAL", "CRITICAL")[highest], session_id),
    )


def _bump_version(conn, session_id):
    conn.execute(
        """INSERT OR IGNORE INTO app_metadata(key,value) VALUES ('authority_revision','0')"""
    )
    revision = int(conn.execute(
        "SELECT value FROM app_metadata WHERE key='authority_revision'").fetchone()["value"]) + 1
    conn.execute("UPDATE app_metadata SET value=?,updated_at=CURRENT_TIMESTAMP WHERE key='authority_revision'",
                 (str(revision),))
    return revision


def _finish_receipt(conn, event, request_hash, outcome, reason, version, epoch, target_level):
    receipt_order = _bump_version(conn, event["sessionId"])
    conn.execute(
        """INSERT INTO incident_event_receipts
           (event_id,request_hash,session_id,scenario,action,level,event_time,received_order,
            source,actor_id,metadata,origin,outcome,outcome_reason,applied_version,epoch)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (event["eventId"], request_hash, event["sessionId"], event["scenario"], event["action"],
         event["level"], event["eventTime"], receipt_order, event["source"], event["actorId"],
         json.dumps(event["metadata"], ensure_ascii=False), event["origin"], outcome, reason, version, epoch),
    )
    _write_incident_history(conn, event, target_level, outcome, reason, version, epoch)
    _audit_in_transaction(conn, event, outcome, reason, version, epoch)
    accepted = outcome in ("applied", "duplicate")
    return {
        "ok": outcome not in ("rejected_lock", "rejected_session", "rejected_conflict"),
        "accepted": accepted, "duplicate": outcome == "duplicate",
        "outcome": outcome, "error": None if accepted else reason,
        "reason": reason, "eventId": event["eventId"], "version": version,
    }


def ingest(payload, *, actor=None, default_origin="mock", now=None):
    """所有入口共用的严格校验、授权与原子仲裁入口。

    actor 为 CMS 已登录用户的 dict；内部 simulator/TLR 调用须由已鉴权适配器
    给出 authenticated=True。返回 rejected_lock 表示锁内拒绝，客户端不得重放为攻击。
    """
    event = normalize_event(payload, default_origin=default_origin)
    if actor is not None:
        required_role = SOURCE_ROLES[event["source"]]
        if required_role is not None and actor.get("role") != required_role and actor.get("role") != "dreemar_admin":
            raise IncidentAuthorizationError("event source does not match authenticated CMS role")
        if event["actorId"] is not None and event["actorId"] != actor.get("id") and actor.get("role") != "dreemar_admin":
            raise IncidentAuthorizationError("actorId does not match authenticated CMS user")
        event["actorId"] = actor.get("id")
    elif event["source"] in ("red", "blue", "teacher", "rogue"):
        raise IncidentAuthorizationError("human incident sources require an authenticated CMS actor")
    request_hash = event_hash(event)
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        session = conn.execute("SELECT * FROM sessions WHERE id=?", (event["sessionId"],)).fetchone()
        if not session:
            raise IncidentSessionError("session not found")
        epoch = _epoch(conn, event["sessionId"])
        _ensure_scenarios(conn, event["sessionId"], epoch)
        existing = conn.execute("SELECT * FROM incident_event_receipts WHERE event_id=?", (event["eventId"],)).fetchone()
        if existing:
            if existing["request_hash"] != request_hash:
                reason = "EventIdConflict: eventId was already used for a different payload"
                _audit_in_transaction(conn, event, "rejected_conflict", reason,
                                      existing["applied_version"], epoch)
                conn.commit()
                return {"ok": False, "accepted": False, "duplicate": False,
                        "outcome": "rejected_conflict", "error": "EventIdConflict",
                        "reason": reason, "eventId": event["eventId"],
                        "snapshot": _snapshot_in_transaction(conn, event["sessionId"])}
            duplicate = {
                "ok": True, "accepted": True, "duplicate": True,
                "outcome": "duplicate", "error": None, "eventId": event["eventId"],
                "version": existing["applied_version"],
                "snapshot": _snapshot_in_transaction(conn, event["sessionId"]),
            }
            conn.commit()
            return duplicate
        state = conn.execute(
            "SELECT * FROM authoritative_scenarios WHERE session_id=? AND scenario=? AND epoch=?",
            (event["sessionId"], event["scenario"], epoch),
        ).fetchone()
        version = state["version"]
        action = event["action"]
        session_status = session["status"]
        teacher = event["source"] == "teacher" and event["actorId"] is not None
        reason = "authoritative event applied"
        outcome = "applied"
        target_level = state["level"]
        override = conn.execute(
            """SELECT * FROM teacher_overrides WHERE session_id=? AND scenario=? AND epoch=? AND active=1""",
            (event["sessionId"], event["scenario"], epoch),
        ).fetchone()
        # 优先级：终态/暂停 > 教师显式控制 > 持续教师锁 > 顺序 > 普通攻防。
        # 系统 CLEAR 用于结束后的最终清屏；蓝方/TLR 不得越过教师锁。
        if (event["source"] == "system" and action == "CLEAR"
                and override and session_status in ("ended", "paused")):
            pass  # 教师锁本身不阻止会话结束时的系统清屏。
        elif session_status in ("ended", "waiting") and not (
                event["source"] == "system" and action in ("CLEAR", "PAUSE")):
            outcome, reason = "rejected_session", f"session is {session_status}"
        elif session_status == "paused" and action not in ("PAUSE", "RELEASE_OVERRIDE") and not teacher:
            outcome, reason = "rejected_session", "ScenarioPaused"
        if (override and outcome == "applied" and not teacher
                and not (event["source"] == "system" and action == "CLEAR")):
            outcome, reason = "rejected_lock", "TeacherLocked: event is rejected, never queued"
        elif event["epoch"] is not None and event["epoch"] != epoch:
            outcome, reason = "ignored_stale", "StaleEpoch"
        elif ((state["last_event_time"] and event["eventTime"] < state["last_event_time"])
              or (event["sequence"] is not None and event["sequence"] <= (state["last_sequence"] or 0))) and not teacher:
            outcome, reason = "ignored_stale", "NonMonotonicSequence"
        elif action == "RELEASE_OVERRIDE":
            if not teacher:
                outcome, reason = "rejected_lock", "only an authorised teacher can release an override"
            elif not override:
                outcome, reason = "ignored_level", "no active teacher override"
            else:
                conn.execute(
                    """UPDATE teacher_overrides SET active=0,released_at=?,released_by=?
                       WHERE session_id=? AND scenario=? AND epoch=? AND active=1""",
                    (iso_utc(now or utc_now()), event["actorId"], event["sessionId"], event["scenario"], epoch),
                )
                if override["override_kind"] == "pause" and session_status == "paused":
                    conn.execute("UPDATE sessions SET status='active' WHERE id=?", (event["sessionId"],))
                reason = "teacher override released; ordinary new updates are re-enabled"
        elif action == "PAUSE":
            if event["source"] not in ("teacher", "system"):
                outcome, reason = "rejected_session", "pause requires teacher or system authority"
            else:
                conn.execute("UPDATE sessions SET status='paused' WHERE id=?", (event["sessionId"],))
        elif action == "RESET":
            if not teacher:
                outcome, reason = "rejected_session", "reset requires an authorised teacher"
            else:
                target_level = 0
                conn.execute(
                    """UPDATE teacher_overrides SET active=0,released_at=?,released_by=?
                       WHERE session_id=? AND scenario=? AND epoch=? AND active=1""",
                    (iso_utc(now or utc_now()), event["actorId"], event["sessionId"], event["scenario"], epoch),
                )
        else:
            if action in ATTACK_ACTIONS and event["source"] == "blue":
                outcome, reason = "rejected_session", "Blue source cannot escalate an incident"
            elif action in DEFENCE_ACTIONS and event["source"] in ("red", "rogue", "simulator"):
                outcome, reason = "rejected_session", "defence requires Blue, teacher, system or authorised TLR"
            elif action == "CLEAR":
                target_level = 0
            elif action == "DEFEND":
                if event["policy"] == "decrease":
                    target_level = max(0, state["level"] - event["decreaseBy"])
                else:
                    target_level = 0
            elif action == "SET_LEVEL":
                target_level = event["level"]
            if outcome == "applied" and target_level == state["level"] and action not in ("RESET", "PAUSE"):
                if not teacher or action not in LOCKED_LEVEL_ACTIONS or (
                        override and override["level"] == target_level
                        and event["metadata"].get("reason") == override["reason"]):
                    outcome, reason = "ignored_level", "event does not change the authoritative level"
        if outcome == "applied":
            version += 1
            last_sequence = event["sequence"] if event["sequence"] is not None else state["last_sequence"]
            conn.execute(
                """UPDATE authoritative_scenarios SET level=?,version=?,last_event_id=?,last_event_time=?,
                   last_source=?,last_sequence=?,origin=?,updated_at=CURRENT_TIMESTAMP
                   WHERE session_id=? AND scenario=? AND epoch=?""",
                (target_level, version, event["eventId"], event["eventTime"], event["source"],
                 last_sequence, event["origin"], event["sessionId"], event["scenario"], epoch),
            )
            if event["source"] == "system" and action == "CLEAR":
                conn.execute(
                    """UPDATE teacher_overrides SET active=0,released_at=CURRENT_TIMESTAMP,
                       released_by=NULL WHERE session_id=? AND scenario=? AND epoch=? AND active=1""",
                    (event["sessionId"], event["scenario"], epoch))
            if teacher and action in LOCKED_LEVEL_ACTIONS | {"PAUSE"}:
                reason_text = event["metadata"].get("reason")
                if not isinstance(reason_text, str) or not reason_text.strip():
                    raise IncidentValidationError("teacher override requires metadata.reason")
                override_kind = "pause" if action == "PAUSE" else "lock"
                conn.execute(
                    """INSERT INTO teacher_overrides
                       (session_id,scenario,epoch,active,level,reason,actor_id,actor_name,override_kind)
                       VALUES (?,?,?,1,?,?,?,?,?)
                       ON CONFLICT(session_id,scenario,epoch) DO UPDATE SET active=1,level=excluded.level,
                       reason=excluded.reason,actor_id=excluded.actor_id,actor_name=excluded.actor_name,
                       override_kind=excluded.override_kind,created_at=CURRENT_TIMESTAMP,
                       released_at=NULL,released_by=NULL""",
                    (event["sessionId"], event["scenario"], epoch,
                     target_level,
                     reason_text.strip()[:500],
                     event["actorId"], "teacher", override_kind),
                )
                reason = "teacher explicit override latched until release"
        result = _finish_receipt(conn, event, request_hash, outcome, reason, version, epoch, target_level)
        _apply_legacy_projection(conn, event["sessionId"])
        if event["source"] == "system" and action == "CLEAR" and session_status == "ended":
            import news_service
            news_service.stop_epoch(conn, event["sessionId"], epoch, "session ended")
        elif action == "PAUSE":
            import news_service
            news_service.stop_epoch(conn, event["sessionId"], epoch, "session paused")
        result["snapshot"] = _snapshot_in_transaction(conn, event["sessionId"])
        import news_service
        result["newsCue"], result["newsEnqueued"] = news_service.enqueue_from_authority(
            conn, event, state["level"], result["snapshot"])
        # 发送失败不撤销权威状态；待同步与失败原因均可离线验证。
        import tlr_adapter
        tlr_adapter.enqueue_snapshot(conn, result["snapshot"])
        conn.commit()
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def teacher_event(session_id, scenario, action, actor, *, level=None, reason="", event_id=None,
                  origin="manual", event_time=None):
    """教师控制/模拟器复用的 canonical 构造器，不允许绕过 ingest。"""
    if not isinstance(reason, str) or not reason.strip():
        raise IncidentValidationError("an override reason is required")
    payload = {
        "eventId": event_id or f"teacher-{session_id}-{time.time_ns()}",
        "sessionId": session_id, "scenario": scenario, "action": action,
        "level": level, "eventTime": event_time or iso_utc(utc_now()),
        "source": "teacher", "actorId": actor["id"], "origin": origin,
        "metadata": {"reason": reason.strip()},
    }
    return ingest(payload, actor=actor)


def defence_policy():
    policy = db.get_config("defence_deescalation_policy", "clear")
    if policy not in ("clear", "decrease"):
        policy = "clear"
    levels = db.get_config("defence_deescalation_levels", 2)
    try:
        levels = max(1, min(5, int(levels)))
    except (TypeError, ValueError):
        levels = 2
    return policy, levels


def reset_authority(session_id):
    """显式会话复位开启新 epoch；旧输入事件/锁/版本不能复活到新时代。"""
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        epoch = _epoch(conn, session_id)
        import news_service
        news_service.stop_epoch(conn, session_id, epoch, "session reset")
        epoch += 1
        conn.execute("UPDATE sessions SET score_epoch=? WHERE id=?", (epoch, session_id))
        _ensure_scenarios(conn, session_id, epoch)
        _apply_legacy_projection(conn, session_id)
        result = _snapshot_in_transaction(conn, session_id)
        import tlr_adapter
        tlr_adapter.enqueue_snapshot(conn, result, include_zero=True)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return snapshot(session_id)


def replay_results(session_id):
    return [dict(row) for row in db.query(
        """SELECT event_id AS eventId,session_id AS sessionId,scenario,action,level,event_time AS eventTime,
           source,origin,outcome,outcome_reason AS reason,applied_version AS version,received_order AS receivedOrder
           FROM incident_event_receipts WHERE session_id=? ORDER BY received_order""", (session_id,))]
