# -*- coding: utf-8 -*-
"""32 — CMS-032 新闻标题字段 CRUD、Socket 即时推送、CMS-040 自动广播、越权与审计。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
teacher, rogue, red = clients["teacher"], clients["rogue"], clients["red"]
fails = []

sid = teacher.post("/api/sessions", json={"name": "Bulletin"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
db.assign_participant(sid, red_id, "red")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})

# 学生用 socket 接入，用于验证字段更新推送到仪表盘
sio_red = appmod.socketio.test_client(app, flask_test_client=red)
sio_red.emit("join", {"session_id": sid})
sio_red.get_received()

# ── 创建/更新约定标题字段（不改源码即可编辑）──────────────────────
r = teacher.post("/api/bulletin_fields",
                 json={"field_key": "headline_1", "headline": "Grid upgrade completed"})
check(fails, "032 创建字段成功", r.status_code == 200 and r.get_json()["ok"])
r = teacher.get("/api/bulletin_fields")
fields = {f["field_key"]: f["headline"] for f in r.get_json()["fields"]}
check(fails, "032 字段可列出", fields.get("headline_1") == "Grid upgrade completed")
# 持久化到数据库
check(fails, "032 字段持久化",
      db.get_bulletin_field("headline_1")["headline"] == "Grid upgrade completed")

# 更新同 key（upsert，不新增行）
teacher.post("/api/bulletin_fields",
             json={"field_key": "headline_1", "headline": "Storm approaching coast"})
check(fails, "032 upsert 覆盖且不重复",
      db.get_bulletin_field("headline_1")["headline"] == "Storm approaching coast" and
      len([f for f in db.list_bulletin_fields() if f["field_key"] == "headline_1"]) == 1)

# ── Socket 即时推送到连接的客户端 ───────────────────────────────
received = sio_red.get_received()
push = [m for m in received if m["name"] == "bulletin_field_updated"]
check(fails, "032 字段更新 Socket 推送", len(push) >= 1 and
      push[-1]["args"][0]["headline"] == "Storm approaching coast")

# 写审计
audit = [a for a in db.list_audit(1000) if a["action"] == "bulletin_field_update"]
check(fails, "032 字段更新写审计", len(audit) >= 1)

# ── CMS-040 自动广播：broadcast=true → 全局频道 + 公告事件 ─────────
before_chat = len(db.recent_chat(sid, ["global"]))
r = teacher.post("/api/bulletin_fields",
                 json={"field_key": "headline_2",
                       "headline": "Water main repair tonight", "broadcast": True})
check(fails, "032/040 广播请求成功", r.status_code == 200 and r.get_json()["ok"])
after_chat = db.recent_chat(sid, ["global"])
check(fails, "040 标题自动进全局频道",
      len(after_chat) == before_chat + 1 and
      "Water main repair tonight" in after_chat[-1]["message"])
# 同时落 announcement 事件
check(fails, "040 广播落 announcement 事件",
      any(e["event_type"] == "announcement" and "bulletin_headline_2" in e["action"]
          for e in db.list_events(sid)))
# socket 客户端收到 announcement
evs = [m for m in sio_red.get_received() if m["name"] == "announcement"]
check(fails, "040 公告推送到客户端", len(evs) >= 1)

# ── 输入校验 ─────────────────────────────────────────────────
r = teacher.post("/api/bulletin_fields", json={"field_key": "", "headline": "x"})
check(fails, "032 缺 key 被拒", r.status_code == 200 and not r.get_json()["ok"])
r = teacher.post("/api/bulletin_fields", json={"field_key": "k", "headline": ""})
check(fails, "032 缺 headline 被拒", r.status_code == 200 and not r.get_json()["ok"])

# ── 删除（仅教师/管理员）+ 越权 ────────────────────────────────
r = teacher.delete("/api/bulletin_fields/headline_1")
check(fails, "032 教师可删除字段", r.status_code == 200 and r.get_json()["ok"])
check(fails, "032 删除后查不到", db.get_bulletin_field("headline_1") is None)
r = red.post("/api/bulletin_fields", json={"field_key": "x", "headline": "y"})
check(fails, "032 学生编辑被 403", r.status_code == 403)
r = red.get("/api/bulletin_fields")
check(fails, "032 学生查看被 403", r.status_code == 403)
# rogue 有编辑权但无删除权（删除限定 teacher/admin）
teacher.post("/api/bulletin_fields", json={"field_key": "tmp", "headline": "t"})
r = rogue.delete("/api/bulletin_fields/tmp")
check(fails, "032 rogue 无删除权(403)", r.status_code == 403)
check(fails, "032 rogue 删除被拒后字段仍在",
      db.get_bulletin_field("tmp") is not None)

sio_red.disconnect()
print(f"\n[32] CMS-032/040 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
