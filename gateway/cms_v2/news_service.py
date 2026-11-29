# -*- coding: utf-8 -*-
"""CMS-042/043：十条点位新闻映射与唯一 TV1 持久广播队列。

媒体按 scenario + global level 映射，而不是为累积显示的每个点位重复播报。
例如 POWER L3 -> P3.mp4；P1/P2 的累积 VFX 由权威快照独立并行呈现。
队列请求只描述应播内容；设备 presented/completed 确认不冒称为实物验收。
"""
import json
import time

import database as db

CHANNEL = "TV1"
MEDIA_CATALOG = {
    scenario: {level: {
        "mediaId": f"{prefix}{level}",
        "mediaFile": f"{prefix}{level}.mp4",
        "siteId": f"{prefix}{level}",
        "scenario": scenario,
        "globalLevel": level,
        "headline": f"{'Power' if scenario == 'POWER' else 'Water'} incident — site {prefix}{level}",
        "defaultFieldKey": f"{prefix.lower()}_l{level}",
    } for level in range(1, 6)}
    for scenario, prefix in (("POWER", "P"), ("WATER", "W"))
}


class NewsValidationError(ValueError):
    pass


def catalog():
    result = []
    for scenario in ("POWER", "WATER"):
        for level, item in MEDIA_CATALOG[scenario].items():
            row = dict(item)
            stored = db.query("SELECT headline FROM bulletin_fields WHERE field_key=?",
                              (item["defaultFieldKey"],), one=True)
            if stored:
                row["headline"] = stored["headline"]
            result.append(row)
    return result


def _mapping(scenario, level):
    if scenario not in MEDIA_CATALOG or isinstance(level, bool) or level not in MEDIA_CATALOG[scenario]:
        raise NewsValidationError("scenario and global level must select one of the ten TV1 clips")
    return next(item for item in catalog() if item["scenario"] == scenario and item["globalLevel"] == level)


def _next_sequence(conn, session_id, epoch):
    row = conn.execute(
        "SELECT COALESCE(MAX(sequence),0)+1 AS next FROM tv1_broadcast_queue WHERE session_id=? AND epoch=?",
        (session_id, epoch)).fetchone()
    return row["next"]


def _cue_dict(row):
    if not row:
        return None
    return {
        "cueId": row["cue_id"], "channel": row["channel"], "sessionId": row["session_id"],
        "epoch": row["epoch"], "scenario": row["scenario"], "globalLevel": row["global_level"],
        "siteId": row["site_id"], "mediaId": row["media_id"], "mediaFile": row["media_file"],
        "headline": row["headline"], "eventId": row["event_id"], "source": row["source"],
        "origin": row["origin"], "priority": row["priority"], "sequence": row["sequence"],
        "status": row["status"], "createdAt": row["created_at"], "updatedAt": row["updated_at"],
        "startedAt": row["started_at"], "stoppedAt": row["stopped_at"], "stopReason": row["stop_reason"],
    }


def _select_current(conn, session_id, epoch):
    return conn.execute(
        """SELECT * FROM tv1_broadcast_queue WHERE session_id=? AND epoch=?
           AND status IN ('queued','playing')
           ORDER BY CASE status WHEN 'playing' THEN 0 ELSE 1 END,priority,sequence,id LIMIT 1""",
        (session_id, epoch)).fetchone()


def enqueue(conn, *, session_id, epoch, scenario, level, event_id, source, origin,
            trigger="automatic", actor_id=None, cue_id=None, sequence=None, now=None):
    """同一事务内入队；同一事件/手动 cue ID 重试绝不重复播放。"""
    item = _mapping(scenario, level)
    cue_id = cue_id or f"tv1-{session_id}-{epoch}-{event_id}"
    if not isinstance(cue_id, str) or not 1 <= len(cue_id) <= 160:
        raise NewsValidationError("cueId must contain 1-160 characters")
    existing = conn.execute("SELECT * FROM tv1_broadcast_queue WHERE cue_id=?", (cue_id,)).fetchone()
    if existing:
        return _cue_dict(existing), False
    if trigger not in ("automatic", "manual", "replay"):
        raise NewsValidationError("unsupported news trigger")
    priority = {"manual": 10, "replay": 20, "automatic": 40}[trigger]
    sequence = sequence if sequence is not None else _next_sequence(conn, session_id, epoch)
    conn.execute(
        """INSERT INTO tv1_broadcast_queue
           (cue_id,session_id,epoch,scenario,global_level,site_id,media_id,media_file,headline,
            event_id,source,origin,priority,sequence,status)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'queued')""",
        (cue_id, session_id, epoch, scenario, level, item["siteId"], item["mediaId"],
         item["mediaFile"], item["headline"], event_id, source, origin, priority, sequence),
    )
    return _cue_dict(conn.execute("SELECT * FROM tv1_broadcast_queue WHERE cue_id=?", (cue_id,)).fetchone()), True


def enqueue_from_authority(conn, event, previous_level, snapshot):
    """只有场景全局等级实际上升才自动触发；防守/解锁/重连不重播。"""
    level = snapshot["scenarios"][event["scenario"]]["level"]
    if event["action"] != "SET_LEVEL" or level <= previous_level or level <= 0:
        return None, False
    return enqueue(
        conn, session_id=event["sessionId"], epoch=snapshot["epoch"],
        scenario=event["scenario"], level=level, event_id=event["eventId"],
        source=event["source"], origin=event["origin"], trigger="automatic",
    )


def manual(session_id, scenario, level, actor, *, cue_id=None):
    session = db.get_session(session_id)
    if not session:
        raise NewsValidationError("session not found")
    cue_id = cue_id or f"tv1-manual-{session_id}-{session['score_epoch']}-{actor['id']}-{time.time_ns()}"
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cue, created = enqueue(
            conn, session_id=session_id, epoch=session["score_epoch"], scenario=scenario,
            level=level, event_id=None, source=actor["role"], origin="manual",
            trigger="manual", actor_id=actor["id"], cue_id=cue_id,
        )
        db.write_audit(actor["id"], actor["username"], "tv1_manual_enqueue", "tv1", cue_id,
                       {"scenario": scenario, "level": level, "origin": "manual"},
                       session_id=session_id, conn=conn)
        conn.commit()
        return cue, created
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def queue_snapshot(session_id, *, device_id=None, history_limit=20):
    session = db.get_session(session_id)
    if not session:
        raise NewsValidationError("session not found")
    epoch = session["score_epoch"]
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        current = _select_current(conn, session_id, epoch)
        if current and current["status"] == "queued":
            conn.execute(
                "UPDATE tv1_broadcast_queue SET status='playing',started_at=CURRENT_TIMESTAMP,"
                "updated_at=CURRENT_TIMESTAMP WHERE id=? AND status='queued'", (current["id"],))
            current = conn.execute("SELECT * FROM tv1_broadcast_queue WHERE id=?", (current["id"],)).fetchone()
        rows = conn.execute(
            """SELECT * FROM tv1_broadcast_queue WHERE session_id=? AND epoch=?
               ORDER BY priority,sequence,id LIMIT 50""", (session_id, epoch)).fetchall()
        pending = [row for row in rows if row["status"] in ("queued", "playing")]
        history = conn.execute(
            """SELECT * FROM tv1_broadcast_queue WHERE session_id=?
               ORDER BY id DESC LIMIT ?""", (session_id, max(1, min(100, int(history_limit))))).fetchall()
        cue = _cue_dict(current)
        if cue:
            cue["playToken"] = f"{cue['cueId']}:{cue['updatedAt']}"
            if device_id:
                receipts = conn.execute(
                    "SELECT status FROM tv1_delivery_receipts WHERE cue_id=? AND device_id=?",
                    (cue["cueId"], device_id)).fetchall()
                cue["deviceReceipts"] = [row["status"] for row in receipts]
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return {"channel": CHANNEL, "epoch": epoch, "current": cue,
            "pendingCount": len(pending), "history": [_cue_dict(row) for row in history]}


def _authorised_cue(session_id, cue_id):
    row = db.query("SELECT * FROM tv1_broadcast_queue WHERE session_id=? AND cue_id=?",
                   (session_id, cue_id), one=True)
    if not row:
        raise NewsValidationError("news cue not found")
    return row


def acknowledge(session_id, cue_id, device_id, status, epoch):
    row = _authorised_cue(session_id, cue_id)
    if status not in ("presented", "completed"):
        raise NewsValidationError("status must be presented or completed")
    if not isinstance(device_id, str) or not 1 <= len(device_id.strip()) <= 96:
        raise NewsValidationError("deviceId must contain 1-96 characters")
    if epoch != row["epoch"]:
        return {"ok": True, "acknowledged": False, "reason": "StaleEpoch"}
    db.execute(
        """INSERT INTO tv1_delivery_receipts(cue_id,device_id,epoch,status)
           VALUES (?,?,?,?) ON CONFLICT(cue_id,device_id,status)
           DO UPDATE SET updated_at=CURRENT_TIMESTAMP""",
        (cue_id, device_id.strip(), epoch, status),
    )
    if status == "completed" and row["status"] == "playing":
        db.execute("UPDATE tv1_broadcast_queue SET status='stopped',stopped_at=CURRENT_TIMESTAMP,"
                   "updated_at=CURRENT_TIMESTAMP,stop_reason='completed' WHERE cue_id=? AND status='playing'",
                   (cue_id,))
    return {"ok": True, "acknowledged": True, "queue": queue_snapshot(session_id)}


def stop(session_id, actor, reason="teacher stop"):
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        epoch = db.get_session(session_id)["score_epoch"]
        current = _select_current(conn, session_id, epoch)
        if current:
            conn.execute(
                """UPDATE tv1_broadcast_queue SET status='stopped',stopped_at=CURRENT_TIMESTAMP,
                   updated_at=CURRENT_TIMESTAMP,stop_reason=? WHERE id=?""",
                (str(reason)[:200], current["id"]),
            )
        db.write_audit(actor["id"], actor["username"], "tv1_stop", "tv1",
                       current["cue_id"] if current else None,
                       {"reason": reason}, session_id=session_id, conn=conn)
        conn.commit()
        return _cue_dict(current) if current else None
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def replay(session_id, cue_id, actor):
    source = _authorised_cue(session_id, cue_id)
    session = db.get_session(session_id)
    new_id = f"tv1-replay-{session_id}-{session['score_epoch']}-{actor['id']}-{time.time_ns()}"
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cue, created = enqueue(
            conn, session_id=session_id, epoch=session["score_epoch"], scenario=source["scenario"],
            level=source["global_level"], event_id=source["event_id"], source=actor["role"],
            origin="manual", trigger="replay", actor_id=actor["id"], cue_id=new_id,
        )
        db.write_audit(actor["id"], actor["username"], "tv1_replay", "tv1", new_id,
                       {"sourceCueId": cue_id}, session_id=session_id, conn=conn)
        conn.commit()
        return cue
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def stop_epoch(conn, session_id, epoch, reason):
    conn.execute(
        """UPDATE tv1_broadcast_queue SET status='stopped',stopped_at=CURRENT_TIMESTAMP,
           updated_at=CURRENT_TIMESTAMP,stop_reason=? WHERE session_id=? AND epoch=?
           AND status IN ('queued','playing')""", (reason, session_id, epoch))
