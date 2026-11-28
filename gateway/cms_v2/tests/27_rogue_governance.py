# -*- coding: utf-8 -*-
"""27 — CMS-033 Rogue 独立授权、防提权、教师监督（动作全程审计）。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
teacher, rogue, admin, red = (clients["teacher"], clients["rogue"],
                              clients["admin"], clients["red"])
fails = []

sid = teacher.post("/api/sessions", json={"name": "RogueGov"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
db.assign_participant(sid, red_id, "red")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})

# ── 防提权：Rogue 不能创建/停用/改角色账号 ────────────────────────
r = rogue.post("/api/users", json={"username": "x", "password": "abcd", "role": "dreemar_admin"})
check(fails, "033 Rogue 创建账号被拒(403/重定向)", r.status_code in (403, 302))
target = db.get_user_by_username("red1")["id"]
r = rogue.post(f"/api/users/{target}/role", json={"role": "dreemar_admin"})
check(fails, "033 Rogue 改角色被 403", r.status_code == 403)
r = rogue.post(f"/api/users/{target}/disable", json={"disabled": True})
check(fails, "033 Rogue 停用账号被拒", r.status_code in (403, 302))
# 角色仍未变
check(fails, "033 red1 角色未被篡改", db.get_user(target)["role"] == "red_team")
# Rogue 不能改系统配置/保留策略
r = rogue.post("/api/admin/retention", json={"retention_days": 1})
check(fails, "033 Rogue 不能改保留策略", r.status_code in (403, 302))

# ── Rogue 授权范围内的动作可用（独立角色）────────────────────────
r = rogue.post("/api/rogue/nudge", json={"team": "red", "direction": "support",
                                         "session_id": sid})
check(fails, "033 Rogue 授权 nudge 可用", r.status_code == 200 and r.get_json()["ok"])
r = rogue.post("/api/rogue/severity", json={"direction": "up", "session_id": sid})
check(fails, "033 Rogue 授权 severity 可用", r.status_code == 200)

# ── 教师监督：Rogue 动作全部进审计/事件，可追溯 ──────────────────
audit = db.list_audit(1000)
rogue_auditable = [a for a in audit if a["actor_name"] == "rogue1"]
check(fails, "033 Rogue 动作可在审计追溯", len(rogue_auditable) >= 1)
# Rogue 动作也落事件流（教师仪表盘可见）
ev_actions = {e["action"] for e in db.list_events(sid)}
check(fails, "033 Rogue severity 落事件流", any("severity" in a for a in ev_actions))

# ── 教师可查看 Rogue 的并发症动作（监督）────────────────────────
r = rogue.post("/api/complication", json={"kind": "storm_warning", "session_id": sid})
check(fails, "033 Rogue 并发症可用", r.status_code == 200 and r.get_json()["ok"])
check(fails, "033 并发症落事件供教师查看",
      any(e["action"] == "complication_storm_warning" for e in db.list_events(sid)))

# ── Rogue 不能结束/复位别人的会话控制之外的越权（仍受角色装饰器约束）──
r = rogue.post(f"/api/sessions/{sid}/reset")
check(fails, "033 Rogue 无复位权限(装饰器拦截)", r.status_code in (403, 302))

print(f"\n[27] CMS-033 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
