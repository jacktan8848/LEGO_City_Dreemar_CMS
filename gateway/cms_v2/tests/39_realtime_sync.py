# -*- coding: utf-8 -*-
"""39 — CMS-050 Socket.IO 近实时同步：多浏览器无刷新同步分数/事件/公告/聊天。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
teacher, red, blue = clients["teacher"], clients["red"], clients["blue"]
fails = []

sid = teacher.post("/api/sessions", json={"name": "Realtime"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
blue_id = db.get_user_by_username("blue1")["id"]
db.assign_participant(sid, red_id, "red")
db.assign_participant(sid, blue_id, "blue")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})

# 三个"浏览器"同时接入：red、blue、teacher
sio_red = appmod.socketio.test_client(app, flask_test_client=red)
sio_blue = appmod.socketio.test_client(app, flask_test_client=blue)
sio_t = appmod.socketio.test_client(app, flask_test_client=teacher)
for c in (sio_red, sio_blue, sio_t):
    c.emit("join", {"session_id": sid})
    c.get_received()

def events_of(client, name):
    return [m["args"][0] for m in client.get_received() if m["name"] == name]

# ── 攻击触发分数/事件广播到所有客户端（近实时，无刷新）──────────────
red.post("/api/attack", json={"action": "power_attack", "session_id": sid})
for label, c in (("red", sio_red), ("blue", sio_blue), ("teacher", sio_t)):
    scores = events_of(c, "score_update")
    check(fails, f"050 {label} 收到 score_update", len(scores) >= 1)
# 重新 join 取 attack_fired（各客户端已消费 score_update 后缓冲区还有其余事件）
red.post("/api/attack", json={"action": "water_attack", "session_id": sid})
for label, c in (("red", sio_red), ("blue", sio_blue), ("teacher", sio_t)):
    fired = events_of(c, "attack_fired")
    check(fails, f"050 {label} 收到 attack_fired", len(fired) >= 1)

# ── 公告同步：教师发公告，三个端都收到 ────────────────────────────
teacher.post("/api/announce", json={"text": "sync-check", "severity": "LOW",
                                    "session_id": sid})
for label, c in (("red", sio_red), ("blue", sio_blue), ("teacher", sio_t)):
    anns = events_of(c, "announcement")
    check(fails, f"050 {label} 收到公告同步",
          any(a.get("text") == "sync-check" for a in anns))

# ── 聊天同步：red 发 red 频道，red 与 staff 收到，blue 收不到 ───────
sio_red.emit("chat_message", {"session_id": sid, "channel": "red", "message": "rt-chat"})
red_msgs = [m.get("message") for m in events_of(sio_red, "chat_message")]
t_msgs = [m.get("message") for m in events_of(sio_t, "chat_message")]
blue_msgs = [m.get("message") for m in events_of(sio_blue, "chat_message")]
check(fails, "050 red 频道 red 收到", "rt-chat" in red_msgs)
check(fails, "050 staff 监督收到 red 频道", "rt-chat" in t_msgs)
check(fails, "050 blue 频道隔离收不到 red 私聊", "rt-chat" not in blue_msgs)

# ── 防守计分同步到所有端 ────────────────────────────────────────
blue.post("/api/defence", json={"action": "strengthen_firewall", "session_id": sid})
for label, c in (("red", sio_red), ("blue", sio_blue), ("teacher", sio_t)):
    dep = events_of(c, "defence_deployed")
    check(fails, f"050 {label} 收到 defence_deployed", len(dep) >= 1)

for c in (sio_red, sio_blue, sio_t):
    c.disconnect()
print(f"\n[39] CMS-050 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
