# -*- coding: utf-8 -*-
"""33 — CMS-037/038 红蓝私有频道服务端隔离、越权读频道拒绝、换队撤旧房间订阅。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
teacher, red, blue = clients["teacher"], clients["red"], clients["blue"]
fails = []

sid = teacher.post("/api/sessions", json={"name": "Isolation"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
blue_id = db.get_user_by_username("blue1")["id"]
db.assign_participant(sid, red_id, "red")
db.assign_participant(sid, blue_id, "blue")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})

sio_red = appmod.socketio.test_client(app, flask_test_client=red)
sio_blue = appmod.socketio.test_client(app, flask_test_client=blue)
sio_red.emit("join", {"session_id": sid})
sio_blue.emit("join", {"session_id": sid})
sio_red.get_received(); sio_blue.get_received()  # 清空上线广播

def chat_messages(client):
    return [m["args"][0].get("message") for m in client.get_received()
            if m["name"] == "chat_message"]

# ── 红队私有：red 发 red 频道，red 收到、blue 收不到 ────────────────
sio_red.emit("chat_message", {"session_id": sid, "channel": "red",
                              "message": "red-secret"})
check(fails, "037 red 私有消息 red 自己收到", "red-secret" in chat_messages(sio_red))
check(fails, "037 red 私有消息 blue 收不到(隔离)",
      "red-secret" not in chat_messages(sio_blue))
# 落库仅在 red 频道
check(fails, "037 red 消息落 red 频道",
      any(c["message"] == "red-secret" and c["channel"] == "red"
          for c in db.recent_chat(sid, ["red"])))

# ── 蓝队私有：blue 发 blue 频道，blue 收到、red 收不到 ──────────────
sio_blue.emit("chat_message", {"session_id": sid, "channel": "blue",
                               "message": "blue-secret"})
check(fails, "038 blue 私有消息 blue 收到", "blue-secret" in chat_messages(sio_blue))
check(fails, "038 blue 私有消息 red 收不到(隔离)",
      "blue-secret" not in chat_messages(sio_red))

# ── 全局频道：双方都收到 ────────────────────────────────────────
sio_red.emit("chat_message", {"session_id": sid, "channel": "global",
                              "message": "global-broadcast"})
check(fails, "037/038 全局消息 red 收到", "global-broadcast" in chat_messages(sio_red))
check(fails, "037/038 全局消息 blue 收到", "global-broadcast" in chat_messages(sio_blue))

# ── 越权：red 试图发 blue 频道，服务端直接拦截不广播 ───────────────
sio_red.emit("chat_message", {"session_id": sid, "channel": "blue",
                              "message": "red-sneaking"})
check(fails, "038 red 越权发 blue 被拦截",
      "red-sneaking" not in chat_messages(sio_blue))
check(fails, "038 越权消息不落库",
      not any(c["message"] == "red-sneaking" for c in db.recent_chat(sid, ["blue"])))
# red 也不能进 teacher_private
sio_red.emit("chat_message", {"session_id": sid, "channel": "teacher_private",
                              "message": "student-staff"})
check(fails, "037 学生不能发教师私有频道",
      not any(c["message"] == "student-staff"
              for c in db.recent_chat(sid, ["teacher_private"])))

# ── 历史读取隔离：red 的 HTTP 历史不含 blue 频道 ─────────────────
hist_red = red.get(f"/api/sessions/{sid}/chat_history").get_json()["messages"]
check(fails, "038 red 历史只见 global/red",
      all(m["channel"] in ("global", "red", "direct") for m in hist_red) and
      not any(m["channel"] == "blue" for m in hist_red))
hist_blue = blue.get(f"/api/sessions/{sid}/chat_history").get_json()["messages"]
check(fails, "037 blue 历史不见 red 频道",
      not any(m["channel"] == "red" for m in hist_blue))
# 教职工历史可见全部频道
hist_t = teacher.get(f"/api/sessions/{sid}/chat_history").get_json()["messages"]
check(fails, "037/038 教师历史可见 red+blue 全部频道",
      any(m["channel"] == "red" for m in hist_t) and
      any(m["channel"] == "blue" for m in hist_t))

# ── 换队撤订阅：red1 改派到 blue，重新 join 后离开 red 房间 ─────────
teacher.post(f"/api/sessions/{sid}/assign",
             json={"user_id": red_id, "team": "blue"})
sio_red.emit("join", {"session_id": sid})  # on_join 先 leave red 再 join blue
sio_red.get_received()
# 现在 blue 房间消息 red1 能收到
sio_blue.emit("chat_message", {"session_id": sid, "channel": "blue",
                               "message": "after-reassign-blue"})
check(fails, "010/038 换队后 red1 收到 blue 频道",
      "after-reassign-blue" in chat_messages(sio_red))
# red 房间新消息 red1 不再收到
sio_blue.emit("chat_message", {"session_id": sid, "channel": "red",
                               "message": "red-only-now"})
check(fails, "010/037 换队后 red1 已撤出 red 房间",
      "red-only-now" not in chat_messages(sio_red))

sio_red.disconnect(); sio_blue.disconnect()
print(f"\n[33] CMS-037/038 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
