# -*- coding: utf-8 -*-
"""30 — CMS-027 逐人监督/在线掉线/10人名单、CMS-028 战斗总览、CMS-030 提示计数与越权。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
teacher, rogue, admin, red, blue = (clients["teacher"], clients["rogue"],
                                    clients["admin"], clients["red"], clients["blue"])
fails = []

sid = teacher.post("/api/sessions",
                   json={"name": "Oversight", "hint_budget": 2}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
blue_id = db.get_user_by_username("blue1")["id"]
db.assign_participant(sid, red_id, "red")
db.assign_participant(sid, blue_id, "blue")

# ── CMS-027 10 人名单：再建 8 名学生并分配，凑成 10 名参与人 ──────────
extra_ids = []
for i in range(8):
    uid = db.create_user(f"stu{i}", "demo1234",
                         "red_team" if i % 2 == 0 else "blue_team", f"Stu{i}")
    db.assign_participant(sid, uid, "red" if i % 2 == 0 else "blue")
    extra_ids.append(uid)
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})

r = teacher.get(f"/api/sessions/{sid}/oversight")
body = r.get_json()
check(fails, "027 监督接口 200", r.status_code == 200 and body["ok"])
check(fails, "027 返回 10 人名单", body["total"] == 10)
roster = {row["user_id"]: row for row in body["roster"]}
check(fails, "027 名单含队伍与角色",
      roster[red_id]["team"] == "red" and roster[red_id]["role"] == "red_team")
# 初始无 socket 连接，全员离线
check(fails, "027 初始全员掉线", all(row["online"] is False for row in body["roster"]))

# ── 真实 Socket.IO presence：red1 上线 → online，断开 → 掉线 ─────────
sio_red = appmod.socketio.test_client(app, flask_test_client=red)
sio_red.emit("join", {"session_id": sid})
sio_red.get_received()  # 消费 presence_update 广播
r = teacher.get(f"/api/sessions/{sid}/oversight")
roster = {row["user_id"]: row for row in r.get_json()["roster"]}
check(fails, "027 red1 socket 上线后 online", roster[red_id]["online"] is True)
check(fails, "027 在线计数=1", r.get_json()["online_count"] == 1)
check(fails, "027 blue1 仍掉线", roster[blue_id]["online"] is False)
sio_red.disconnect()
r = teacher.get(f"/api/sessions/{sid}/oversight")
roster = {row["user_id"]: row for row in r.get_json()["roster"]}
check(fails, "027 断开后 red1 掉线", roster[red_id]["online"] is False)

# ── 最近活动：red 攻击后监督名单反映最近动作 ───────────────────────
red.post("/api/attack", json={"action": "power_attack", "session_id": sid})
r = teacher.get(f"/api/sessions/{sid}/oversight")
roster = {row["user_id"]: row for row in r.get_json()["roster"]}
check(fails, "027 反映 red1 最近活动类型",
      roster[red_id]["last_event_type"] == "attack" and roster[red_id]["last_ts"])

# ── CMS-028 战斗总览要素齐全 ──────────────────────────────────────
r = teacher.get(f"/api/sessions/{sid}/battle_overview")
ov = r.get_json()
check(fails, "028 战斗总览 200 且标注 mock",
      r.status_code == 200 and ov["ok"] and ov["origin"] == "mock")
o = ov["overview"]
required = ["status", "stage", "difficulty", "time_remaining_seconds", "red_score",
            "blue_score", "severity", "power_status", "water_status", "sites",
            "threats", "hints_given", "hint_budget", "announcements", "online_count"]
check(fails, "028 总览含全部约定要素", all(k in o for k in required))
check(fails, "028 总览含 10 点位", len(o["sites"]) == 10)
check(fails, "028 威胁聚合三态齐全",
      set(o["threats"]) == {"compromised", "under_attack", "secure"})
# rogue 也可查看监督/总览（独立授权视角）
check(fails, "028 rogue 可查看战斗总览",
      rogue.get(f"/api/sessions/{sid}/battle_overview").status_code == 200)
# 学生无权查看监督视图
check(fails, "027 学生查看监督被 403",
      red.get(f"/api/sessions/{sid}/oversight").status_code == 403)

# ── CMS-030 提示计数回显 + 预算 + 越权 ────────────────────────────
r = teacher.post("/api/hint", json={"team": "red", "message": "check logs",
                                    "session_id": sid})
hb = r.get_json()
check(fails, "030 提示返回已用计数", r.status_code == 200 and hb["hints_used"] == 1)
check(fails, "030 提示返回预算与剩余", hb["hint_budget"] == 2 and hb["remaining"] == 1)
teacher.post("/api/hint", json={"team": "blue", "message": "second", "session_id": sid})
r = teacher.post("/api/hint", json={"team": "red", "message": "third", "session_id": sid})
check(fails, "030 超预算被拒", r.status_code == 200 and not r.get_json()["ok"])
# 学生不能发提示
check(fails, "030 学生发提示被 403",
      red.post("/api/hint", json={"team": "red", "message": "x",
                                  "session_id": sid}).status_code == 403)

print(f"\n[30] CMS-027/028/030 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
