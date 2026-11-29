# -*- coding: utf-8 -*-
"""36 — CMS-041 通信历史：授权查询（学生限本队/全局/自己私聊）、投递状态、保留删除留痕。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
teacher, admin, rogue, red, blue = (clients["teacher"], clients["admin"],
                                    clients["rogue"], clients["red"], clients["blue"])
fails = []

sid = teacher.post("/api/sessions", json={"name": "History"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
blue_id = db.get_user_by_username("blue1")["id"]
teacher_id = db.get_user_by_username("t1")["id"]
db.assign_participant(sid, red_id, "red")
db.assign_participant(sid, blue_id, "blue")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})

# 构造跨频道历史：red 队伍、blue 队伍、global、教师私有、red<->teacher 私聊
db.save_chat(sid, red_id, "red", "red msg")
db.save_chat(sid, blue_id, "blue", "blue msg")
db.save_chat(sid, teacher_id, "global", "global msg")
db.save_chat(sid, teacher_id, "teacher_private", "staff only")
db.save_chat(sid, teacher_id, "direct", "dm t->red", recipient_id=red_id)
db.save_chat(sid, teacher_id, "direct", "dm t->blue", recipient_id=blue_id)

# ── 投递状态：默认 delivered，历史接口回显 ───────────────────────
hist_t = teacher.get(f"/api/sessions/{sid}/chat_history").get_json()["messages"]
check(fails, "041 教师历史可见全部频道",
      {m["channel"] for m in hist_t} >= {"red", "blue", "global",
                                         "teacher_private", "direct"})
check(fails, "041 历史回显投递状态",
      all(m["delivery_status"] == "delivered" for m in hist_t))
dm = [m for m in hist_t if m["channel"] == "direct"]
check(fails, "041 私聊历史回显收件人名",
      any(m["recipient_id"] == red_id for m in dm))
check(fails, "041 非本会话学生不能读取历史",
      red.get(f"/api/sessions/{sid + 999}/chat_history").status_code == 404)
other = teacher.post("/api/sessions", json={"name": "Other private session"}).get_json()["session_id"]
db.save_chat(other, teacher_id, "global", "not this student's session")
check(fails, "041 登录但未加入会话的学生禁止读取", red.get(f"/api/sessions/{other}/chat_history").status_code == 403)

# ── 学生历史授权：red 只见 global/red 与自己相关私聊 ─────────────
hist_r = red.get(f"/api/sessions/{sid}/chat_history").get_json()["messages"]
check(fails, "041 red 不见 blue/teacher_private 频道",
      not any(m["channel"] in ("blue", "teacher_private") for m in hist_r))
check(fails, "041 red 见本队 red 频道",
      any(m["message"] == "red msg" for m in hist_r))
# red 只见发给自己的私聊，不见给 blue 的私聊
dm_r = [m["message"] for m in hist_r if m["channel"] == "direct"]
check(fails, "041 red 只见自己私聊不见他人私聊",
      "dm t->red" in dm_r and "dm t->blue" not in dm_r)
# blue 历史不见 red 频道与给 red 的私聊
hist_b = blue.get(f"/api/sessions/{sid}/chat_history").get_json()["messages"]
check(fails, "041 blue 不见 red 频道",
      not any(m["channel"] == "red" for m in hist_b))
dm_b = [m["message"] for m in hist_b if m["channel"] == "direct"]
check(fails, "041 blue 只见自己私聊", "dm t->blue" in dm_b and "dm t->red" not in dm_b)

# ── Rogue（staff）可读全量通信历史（监督）────────────────────────
hist_rg = rogue.get(f"/api/sessions/{sid}/chat_history").get_json()["messages"]
check(fails, "041 rogue 可读全量历史",
      any(m["channel"] == "teacher_private" for m in hist_rg))

# 所有角色入口有当前会话上下文；没有历史按钮的页面也不应初始化报错。
for client, path in ((teacher, f"/teacher?session_id={sid}"), (red, "/red"), (blue, "/blue"),
                     (rogue, f"/rogue?session_id={sid}")):
    page = client.get(path)
    check(fails, f"041 历史上下文 {path}", page.status_code == 200 and
          f'data-session-id="{sid}"'.encode() in page.data)
check(fails, "041 无历史入口安全初始化", "if (!openButton) return;" in Path(
    Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8"))

# ── 保留策略删除：管理员按会话清理，留痕，账号与审计保留 ─────────
r = admin.post("/api/admin/retention", json={"session_id": sid})
check(fails, "041 管理员保留删除成功", r.status_code == 200 and r.get_json()["ok"])
after = teacher.get(f"/api/sessions/{sid}/chat_history").get_json()["messages"]
check(fails, "041 删除后历史为空", len(after) == 0)
# 保留删除动作写入 data_retention_log 与审计
conn = db.connect()
log = conn.execute(
    "SELECT action FROM data_retention_log WHERE action='delete_records'"
).fetchall()
conn.close()
check(fails, "041 保留删除写 data_retention_log", len(log) >= 1)
check(fails, "041 保留删除写审计",
      any(a["action"] == "training_records_delete" for a in db.list_audit(1000)))
conn = db.connect()
check(fails, "041 会话 TV1 队列也随训练记录删除", conn.execute(
    "SELECT COUNT(*) n FROM tv1_broadcast_queue WHERE session_id=?", (sid,)).fetchone()["n"] == 0)
conn.close()
check(fails, "041 未知会话清理拒绝", admin.post("/api/admin/retention", json={"session_id": 999999}).status_code == 400)
# 账号保留（非训练数据）
check(fails, "041 删除保留账号与审计（仅清训练数据）",
      db.get_user(red_id) is not None and
      any(a["action"] == "training_records_delete" for a in db.export_audit()))
# 越权：教师不能执行保留删除（管理员专属）
r = teacher.post("/api/admin/retention", json={"session_id": sid})
check(fails, "041 教师保留删除被 403", r.status_code == 403)

print(f"\n[36] CMS-041 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
