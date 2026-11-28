# -*- coding: utf-8 -*-
"""17 — CMS-009 等候室守卫：waiting/paused/ended 禁玩法，仅 active 可玩。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
teacher, red, blue, rogue = clients["teacher"], clients["red"], clients["blue"], clients["rogue"]
fails = []

sid = teacher.post("/api/sessions", json={"name": "Lobby"}).get_json()["session_id"]
# 分配红蓝队员
red_id = db.get_user_by_username("red1")["id"]
blue_id = db.get_user_by_username("blue1")["id"]
db.assign_participant(sid, red_id, "red")
db.assign_participant(sid, blue_id, "blue")

# ── waiting 状态：玩法动作全部被拒 ─────────────────────────────────
check(fails, "009 初始 waiting", db.get_session(sid)["status"] == "waiting")
r = red.post("/api/attack", json={"action": "power_attack"})
check(fails, "009 waiting 红队攻击被拒", r.status_code == 200 and not r.get_json()["ok"])
r = blue.post("/api/defence", json={"action": "firewall_harden"})
check(fails, "009 waiting 蓝队防守被拒", r.status_code == 200 and not r.get_json()["ok"])
# 公告/提示走 _guard_lobby -> 409（在触网前拦截）
r = teacher.post("/api/hint", json={"team": "red", "message": "x", "session_id": sid})
check(fails, "009 waiting 提示返回 409", r.status_code == 409)
r = rogue.post("/api/rogue/nudge", json={"team": "red", "direction": "support"})
check(fails, "009 waiting Rogue nudge 返回 409", r.status_code == 409)
check(fails, "009 拦截写 denied 审计",
      any(a["action"] == "lobby_action_denied" and a["result"] == "denied"
          for a in db.list_audit(500)))

# ── 等候室轮询接口 ─────────────────────────────────────────────────
r = red.get(f"/api/sessions/{sid}/lobby")
body = r.get_json()
check(fails, "009 lobby 接口返回 waiting/can_play=False",
      r.status_code == 200 and body["status"] == "waiting" and body["can_play"] is False)
check(fails, "009 lobby 返回参与者名单", len(body["participants"]) == 2)

# ── 激活后：hint 放行（纯库不触网），攻击进入正常业务校验 ─────────
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
r = red.get(f"/api/sessions/{sid}/lobby")
check(fails, "009 active 后 can_play=True", r.get_json()["can_play"] is True)
r = teacher.post("/api/hint", json={"team": "red", "message": "watch the grid", "session_id": sid})
check(fails, "009 active 提示放行", r.status_code == 200 and r.get_json()["ok"])

# ── 暂停后再次拦截 ─────────────────────────────────────────────────
teacher.post(f"/api/sessions/{sid}/status", json={"status": "paused"})
r = red.post("/api/attack", json={"action": "power_attack"})
check(fails, "009 paused 攻击再次被拒", not r.get_json()["ok"])

print(f"\n[17] CMS-009 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
