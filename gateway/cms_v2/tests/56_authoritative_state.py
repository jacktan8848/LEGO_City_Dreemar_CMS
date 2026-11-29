# -*- coding: utf-8 -*-
"""56 — CMS-044/053/054 权威状态、1D.2 累积矩阵、幂等顺序与教师锁定。"""
import sys
import uuid
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod
import incident_authority as authority

app, db = bootstrap()
clients = make_clients(app)
teacher, red, blue = clients["teacher"], clients["red"], clients["blue"]
teacher_actor = dict(db.get_user_by_username("t1"))
fails = []


def event(scenario, action, level, source="simulator", origin="mock", event_id=None):
    return {"eventId": event_id or str(uuid.uuid4()), "sessionId": sid,
            "scenario": scenario, "action": action, "level": level,
            "eventTime": authority.iso_utc(authority.utc_now()),
            "source": source, "origin": origin, "authenticated": True}


sid = teacher.post("/api/sessions", json={"name": "Authority matrix", "tools_per_team": 11}).get_json()["session_id"]
db.assign_participant(sid, db.get_user_by_username("red1")["id"], "red")
db.assign_participant(sid, db.get_user_by_username("blue1")["id"], "blue")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})

# ── 044 / 1D.2：全局等级 n 激活 1..n，局部强度 n-i+1 ──
expected = {0: [0, 0, 0, 0, 0], 1: [1, 0, 0, 0, 0],
            2: [2, 1, 0, 0, 0], 3: [3, 2, 1, 0, 0],
            4: [4, 3, 2, 1, 0], 5: [5, 4, 3, 2, 1]}
for scenario in ("POWER", "WATER"):
    prefix = "P" if scenario == "POWER" else "W"
    for level in range(6):
        result = authority.ingest(event(scenario, "SET_LEVEL" if level else "CLEAR", level))
        snap = result["snapshot"]
        check(fails, f"044 {scenario} L{level} 1D.2 累积强度",
              [snap["scenarios"][scenario]["sites"][f"{prefix}{i}"]["intensity"] for i in range(1, 6)] == expected[level])
        check(fails, f"044 {scenario} L{level} 活跃点位集合",
              [s["siteId"] for s in snap["scenarios"][scenario]["activeSites"]] == [f"{prefix}{i}" for i in range(1, level + 1)])
    other = "WATER" if scenario == "POWER" else "POWER"
    check(fails, f"044 {scenario} 独立等级不串扰",
          snap["scenarios"][other]["level"] == (5 if other == "POWER" else 0))

# ── 053：相同 eventId/payload 可重试且只应用一次；同 ID 不同内容为冲突 ──
snapshot = authority.snapshot(sid)
version = snapshot["scenarios"]["POWER"]["version"]
dedup = event("POWER", "SET_LEVEL", 4, source="tlr", origin="live", event_id="TLR-DEDUP-001")
first = authority.ingest(dedup)
second = authority.ingest(dedup)
check(fails, "053 完全相同事件幂等重放",
      first["accepted"] and second["accepted"] and second["duplicate"]
      and second["snapshot"]["scenarios"]["POWER"]["version"] == first["snapshot"]["scenarios"]["POWER"]["version"])
receipts = db.query("SELECT received_order FROM incident_event_receipts WHERE event_id='TLR-DEDUP-001'")
check(fails, "053 重复事件仅一张接收凭据", len(receipts) == 1)
conflict = dict(dedup, level=5)
r = authority.ingest(conflict)
check(fails, "053 同 eventId 不同载荷拒绝", not r["accepted"] and r["error"] == "EventIdConflict")

# ── 053：序号与 epoch 防乱序；后续更低等级可显式更新，不采用过期事件 ──
old_epoch = authority.snapshot(sid)["epoch"]
authority.reset_authority(sid)
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
current = authority.snapshot(sid)["scenarios"]["POWER"]
stale = event("POWER", "SET_LEVEL", 5)
stale.update(sequence=(current["lastSequence"] or 0) + 1, epoch=old_epoch)
r = authority.ingest(stale)
check(fails, "053 旧 epoch 拒绝", not r["accepted"] and r["error"] == "StaleEpoch")
old_seq = event("POWER", "SET_LEVEL", 5)
old_seq.update(sequence=(current["lastSequence"] or 0) + 1, epoch=current["epoch"])
first_seq = authority.ingest(old_seq)
replayed_seq = dict(old_seq, eventId=str(uuid.uuid4()))
r = authority.ingest(replayed_seq)
check(fails, "053 非递增 sequence 拒绝", not r["accepted"] and r["error"] == "NonMonotonicSequence")

# ── 054：教师锁定绝对优先；锁定期间攻击不排队，不解锁复活 ──
prelock = event("POWER", "SET_LEVEL", 4)
prelock["sequence"] = 2
prelock_result = authority.ingest(prelock)
lock = authority.teacher_event(sid, "POWER", "CLEAR", teacher_actor,
                              level=0, reason="physical safety check")
check(fails, "054 教师紧急清除并锁定", lock["accepted"] and lock["snapshot"]["scenarios"]["POWER"]["override"] == "lock")
locked_attack = event("POWER", "SET_LEVEL", 5)
r = authority.ingest(locked_attack)
check(fails, "054 锁定期攻击拒绝", not r["accepted"] and str(r["error"]).startswith("TeacherLocked"))
check(fails, "054 锁定期攻击不进入可重放队列", db.query(
    "SELECT outcome FROM incident_event_receipts WHERE event_id=?",
    (locked_attack["eventId"],), one=True)["outcome"] == "rejected_lock")
unlock = authority.teacher_event(sid, "POWER", "RELEASE_OVERRIDE", teacher_actor,
                                reason="area safe")
check(fails, "054 解锁保持紧急清除且恢复普通更新", unlock["snapshot"]["scenarios"]["POWER"]["level"] == 0)
pause = authority.teacher_event(sid, "POWER", "PAUSE", teacher_actor, reason="briefing")
r = authority.ingest(event("POWER", "SET_LEVEL", 5))
check(fails, "054 暂停期间新攻击拒绝", not r["accepted"] and r["error"] == "ScenarioPaused")
resume = authority.teacher_event(sid, "POWER", "RELEASE_OVERRIDE", teacher_actor,
                                reason="briefing complete")
check(fails, "054 恢复后无排队攻击复活", resume["snapshot"]["scenarios"]["POWER"]["level"] == 0
      and resume["snapshot"]["sessionStatus"] == "active")
check(fails, "054 教师覆盖事件独立可审计",
      len(db.query("SELECT * FROM teacher_overrides WHERE session_id=?", (sid,))) >= 1)

# ── 真实 HTTP 攻击/防守均进入同一权威状态机 ──
for scenario in authority.SCENARIOS:
    authority.teacher_event(sid, scenario, "SET_LEVEL", teacher_actor, level=2, reason="HTTP baseline")
    authority.teacher_event(sid, scenario, "RELEASE_OVERRIDE", teacher_actor, reason="HTTP baseline ready")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
appmod.rt(sid)["cooldowns"].clear()
before = authority.snapshot(sid)
r = red.post("/api/attack", json={"action": "water_attack", "session_id": sid})
after = authority.snapshot(sid)
check(fails, "044 既有 water_attack 推进独立 WATER",
      r.get_json()["ok"] and after["scenarios"]["WATER"]["level"] == before["scenarios"]["WATER"]["level"] + 1)
appmod.rt(sid)["cooldowns"].clear()
r = red.post("/api/attack", json={"action": "multi_attack", "session_id": sid})
check(fails, "044 multi_attack 同时推进双场景",
      r.get_json()["ok"] and len(r.get_json()["authorityResults"]) == 2)
before_water = authority.snapshot(sid)["scenarios"]["WATER"]["level"]
db.set_config("defence_deescalation_policy", "decrease", value_type="str", is_secret=False)
r = blue.post("/api/defence", json={"action": "restore_backup", "session_id": sid})
check(fails, "044 既有防守按 1D.3 明确降级",
      r.get_json()["ok"] and authority.snapshot(sid)["scenarios"]["WATER"]["level"] == max(0, before_water - 2))

# ── 071/051/052：持久快照恢复、出箱失败可重试、显式复位新纪元 ──
sync_snapshot = authority.ingest(event("POWER", "SET_LEVEL", 2))["snapshot"]
import tlr_adapter
conn = db.connect()
try:
    outbox_id = tlr_adapter.enqueue_snapshot(conn, sync_snapshot)[0]
    conn.commit()
finally:
    conn.close()
with patch("gateway_client.fire_power_attack", return_value=False), \
     patch("gateway_client.fire_water_attack", return_value=False), \
     patch("gateway_client.fire_clear", return_value=False):
    results = tlr_adapter.deliver_snapshot(sync_snapshot)
check(fails, "051 网关闭连不伪报送达",
      any(not r["delivered"] and str(r["error"]).startswith("LegacyGatewayUnavailable") for r in results))
check(fails, "052 失败出箱可重试", db.query(
    "SELECT attempt_count, last_error FROM sync_outbox WHERE id=?", (outbox_id,), one=True)["attempt_count"] == 1)
check(fails, "071 重连读取同一完整权威快照",
      tlr_adapter.snapshot_for_recovery(sid)["scenarios"]["POWER"]["sites"]["P1"]["intensity"] > 0)
old_epoch = authority.snapshot(sid)["epoch"]
r = teacher.post(f"/api/sessions/{sid}/reset")
new_snapshot = authority.snapshot(sid)
check(fails, "071 显式复位新 epoch 双场景清零",
      r.get_json()["ok"] and new_snapshot["epoch"] == old_epoch + 1
      and all(s["level"] == 0 and s["override"] is None for s in new_snapshot["scenarios"].values()))
stale["eventId"] = str(uuid.uuid4()); stale["epoch"] = old_epoch
stale["eventTime"] = authority.iso_utc(authority.utc_now())
r = authority.ingest(stale)
check(fails, "071 上一 epoch 攻击不能复活", not r["accepted"] and r["error"] == "StaleEpoch")
check(fails, "071 复位保留接收审计", len(db.query("SELECT * FROM incident_event_receipts WHERE session_id=?", (sid,))) > 10)

print(f"\n[56] CMS-044/053/054/071 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
