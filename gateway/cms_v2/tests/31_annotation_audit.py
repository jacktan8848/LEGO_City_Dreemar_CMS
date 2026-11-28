# -*- coding: utf-8 -*-
"""31 — CMS-031 逐事故批注：落 events.annotation、审计关联 actor+时间戳、越权拒绝。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
teacher, rogue, red = clients["teacher"], clients["rogue"], clients["red"]
fails = []

sid = teacher.post("/api/sessions", json={"name": "Annotate"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
db.assign_participant(sid, red_id, "red")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
red.post("/api/attack", json={"action": "power_attack", "session_id": sid})

# 取刚产生的攻击事件
events = db.list_events(sid)
attack_event = next(e for e in events if e["event_type"] == "attack")
event_id = attack_event["id"]

# ── 教师批注：落库 + 返回 + 审计 ─────────────────────────────────
r = teacher.post(f"/api/events/{event_id}/annotation",
                 json={"annotation": "Red chose a high-impact opening move."})
body = r.get_json()
check(fails, "031 批注成功返回内容",
      r.status_code == 200 and body["ok"] and
      "high-impact" in body["annotation"])
stored = db.get_event(event_id)
check(fails, "031 批注写回 events.annotation",
      stored["annotation"] == "Red chose a high-impact opening move.")
# 审计关联 actor 与时间戳（ts）
audit = [a for a in db.list_audit(1000) if a["action"] == "event_annotate"]
check(fails, "031 批注写 event_annotate 审计", len(audit) >= 1)
check(fails, "031 审计关联事件 id 与 actor",
      audit[0]["entity_id"] == event_id and audit[0]["actor_name"] == "t1" and
      audit[0]["ts"])

# ── 批注可被报告/复盘接口列出 ───────────────────────────────────
r = teacher.get(f"/api/sessions/{sid}/annotations")
anns = r.get_json()["annotations"]
check(fails, "031 批注列表含该事件",
      r.status_code == 200 and any(a["event_id"] == event_id for a in anns))

# ── Rogue 也可批注（监督协作），并可覆盖更新 ─────────────────────
r = rogue.post(f"/api/events/{event_id}/annotation",
               json={"annotation": "Updated note by rogue."})
check(fails, "031 rogue 批注可用", r.status_code == 200 and r.get_json()["ok"])
check(fails, "031 覆盖更新生效",
      db.get_event(event_id)["annotation"] == "Updated note by rogue.")

# ── 输入与边界校验 ─────────────────────────────────────────────
r = teacher.post(f"/api/events/{event_id}/annotation", json={"annotation": "   "})
check(fails, "031 空批注被拒", r.status_code == 200 and not r.get_json()["ok"])
r = teacher.post("/api/events/999999/annotation", json={"annotation": "ghost"})
check(fails, "031 不存在事件 404", r.status_code == 404)

# ── 越权：学生不能批注，且审计留 denied ─────────────────────────
r = red.post(f"/api/events/{event_id}/annotation", json={"annotation": "student note"})
check(fails, "031 学生批注被 403", r.status_code == 403)
check(fails, "031 学生批注未污染数据",
      "student note" not in (db.get_event(event_id)["annotation"] or ""))
denied = [a for a in db.list_audit(1000)
          if a["action"] == "cross_role_denied" and a["result"] == "denied"]
check(fails, "031 越权留 denied 审计", len(denied) >= 1)

# 应用层不提供删除批注入口：批注仍在
check(fails, "031 批注持久保留（无删除入口）",
      db.get_event(event_id)["annotation"] is not None)

print(f"\n[31] CMS-031 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
