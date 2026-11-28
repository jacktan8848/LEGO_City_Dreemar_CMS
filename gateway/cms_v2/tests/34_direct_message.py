# -*- coding: utf-8 -*-
"""34 — CMS-039 个人级私聊：收件校验、个人房间投递、不进队伍/全局、越权与审计。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
teacher, rogue, red, blue = (clients["teacher"], clients["rogue"],
                             clients["red"], clients["blue"])
fails = []

sid = teacher.post("/api/sessions", json={"name": "DM"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
blue_id = db.get_user_by_username("blue1")["id"]
teacher_id = db.get_user_by_username("t1")["id"]
db.assign_participant(sid, red_id, "red")
db.assign_participant(sid, blue_id, "blue")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})

# 第二个红队学生，验证学生间不可私聊
db.create_user("red2", "demo1234", "red_team", "Red2")
red2_id = db.get_user_by_username("red2")["id"]
db.assign_participant(sid, red2_id, "red")
red2 = app.test_client()
red2.post("/login", data={"username": "red2", "password": "demo1234"})

sio_red = appmod.socketio.test_client(app, flask_test_client=red)
sio_blue = appmod.socketio.test_client(app, flask_test_client=blue)
sio_red.emit("join", {"session_id": sid})
sio_blue.emit("join", {"session_id": sid})
sio_red.get_received(); sio_blue.get_received()

def dms(client):
    return [m["args"][0].get("message") for m in client.get_received()
            if m["name"] == "direct_message"]

# ── 教师 → 红队学生私聊：投递到 red1 个人房间，blue 收不到 ──────────
r = teacher.post(f"/api/sessions/{sid}/direct_message",
                 json={"recipient_id": red_id, "message": "dm-to-red"})
check(fails, "039 教师私聊成功", r.status_code == 200 and r.get_json()["ok"])
check(fails, "039 收件人 red1 收到私聊", "dm-to-red" in dms(sio_red))
check(fails, "039 blue 收不到他人私聊(隔离)", "dm-to-red" not in dms(sio_blue))
# 私聊不落 red/blue/global 频道，仅在 direct
check(fails, "039 私聊不入 red 频道",
      not any(c["message"] == "dm-to-red" for c in db.recent_chat(sid, ["red"])))
check(fails, "039 私聊不入 global 频道",
      not any(c["message"] == "dm-to-red" for c in db.recent_chat(sid, ["global"])))
row = [c for c in db.chat_history(sid) if c["message"] == "dm-to-red"][0]
check(fails, "039 私聊带 recipient_id 与投递状态",
      row["channel"] == "direct" and row["recipient_id"] == red_id and
      row["delivery_status"] == "delivered")
# 写审计
check(fails, "039 私聊写 direct_message 审计",
      any(a["action"] == "direct_message" for a in db.list_audit(1000)))

# ── 学生 → 教师私聊（允许）──────────────────────────────────────
r = red.post(f"/api/sessions/{sid}/direct_message",
             json={"recipient_id": teacher_id, "message": "student-to-teacher"})
check(fails, "039 学生私聊教师成功", r.status_code == 200 and r.get_json()["ok"])

# ── 学生 → 学生私聊（禁止，403）────────────────────────────────
r = red.post(f"/api/sessions/{sid}/direct_message",
             json={"recipient_id": red2_id, "message": "student-to-student"})
check(fails, "039 学生间私聊被 403", r.status_code == 403)
check(fails, "039 学生间私聊未落库",
      not any(c["message"] == "student-to-student"
              for c in db.chat_history(sid, ["direct"])))

# ── 对话线程读取：双方可读，第三人不可读 ────────────────────────
r = red.get(f"/api/sessions/{sid}/direct_messages/{teacher_id}")
thread = r.get_json()["messages"]
check(fails, "039 双方线程含双向消息",
      r.status_code == 200 and
      any(m["message"] == "dm-to-red" for m in thread) and
      any(m["message"] == "student-to-teacher" for m in thread))
# 另一红队学生读 red1<->teacher 线程被拒（非当事人）
r = red2.get(f"/api/sessions/{sid}/direct_messages/{teacher_id}")
check(fails, "039 第三人读他人线程被 403", r.status_code == 403)
# 教师（staff）可监督读取任一线程
r = teacher.get(f"/api/sessions/{sid}/direct_messages/{red_id}")
check(fails, "039 教职工可监督读取线程", r.status_code == 200)

# ── 输入/边界校验 ─────────────────────────────────────────────
r = teacher.post(f"/api/sessions/{sid}/direct_message",
                 json={"recipient_id": red_id, "message": ""})
check(fails, "039 空消息被拒", r.status_code == 200 and not r.get_json()["ok"])
r = teacher.post(f"/api/sessions/{sid}/direct_message",
                 json={"recipient_id": 999999, "message": "ghost"})
check(fails, "039 不存在收件人 404", r.status_code == 404)
# 教师私聊非本会话学生被拒（red2 在会话内，改用未分配的新学生）
db.create_user("outsider", "demo1234", "blue_team", "Out")
out_id = db.get_user_by_username("outsider")["id"]
r = teacher.post(f"/api/sessions/{sid}/direct_message",
                 json={"recipient_id": out_id, "message": "not-in-session"})
check(fails, "039 私聊非本会话成员被 403", r.status_code == 403)

sio_red.disconnect(); sio_blue.disconnect()
print(f"\n[34] CMS-039 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
