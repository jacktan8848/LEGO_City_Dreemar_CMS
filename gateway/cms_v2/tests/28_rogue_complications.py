# -*- coding: utf-8 -*-
"""28 — CMS-034 并发症注入持久化目标可用性（degraded/offline），全程审计、受等候室守卫。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
teacher, rogue, admin, red, blue = (clients["teacher"], clients["rogue"],
                                    clients["admin"], clients["red"], clients["blue"])
fails = []

sid = teacher.post("/api/sessions", json={"name": "Complication"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
db.assign_participant(sid, red_id, "red")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})

# ── degraded 类并发症：状态落库 + 返回值 + 事件 + 审计 ─────────────
r = rogue.post("/api/complication", json={"kind": "storm_warning", "vfx": False})
body = r.get_json()
check(fails, "034 storm_warning 注入成功", r.status_code == 200 and body["ok"])
check(fails, "034 返回可用性=degraded", body["availability"] == "degraded")
check(fails, "034 返回当前并发症", body["active_complication"] == "storm_warning")
st = db.get_state(sid)
check(fails, "034 状态持久化 target_availability=degraded",
      st["target_availability"] == "degraded")
check(fails, "034 状态持久化 active_complication",
      st["active_complication"] == "storm_warning")
check(fails, "034 并发症落事件流",
      any(e["action"] == "complication_storm_warning" for e in db.list_events(sid)))
check(fails, "034 并发症写审计(complication_inject)",
      any(a["action"] == "complication_inject" for a in db.list_audit(1000)))

# traffic_incident 同样 degraded
r = rogue.post("/api/complication", json={"kind": "traffic_incident", "vfx": False})
check(fails, "034 traffic_incident=degraded",
      r.get_json()["availability"] == "degraded" and
      db.get_state(sid)["target_availability"] == "degraded")

# ── offline 类并发症：network_failure / emergency_event ────────────
r = rogue.post("/api/complication", json={"kind": "network_failure", "vfx": False})
check(fails, "034 network_failure=offline 且持久化",
      r.get_json()["availability"] == "offline" and
      db.get_state(sid)["target_availability"] == "offline" and
      db.get_state(sid)["active_complication"] == "network_failure")

r = rogue.post("/api/complication", json={"kind": "emergency_event", "vfx": False})
check(fails, "034 emergency_event=offline",
      r.get_json()["availability"] == "offline" and
      db.get_state(sid)["active_complication"] == "emergency_event")

# power_fluctuation（带 vfx 关闭，避免依赖网关特效）仍可持久化
r = rogue.post("/api/complication", json={"kind": "power_fluctuation", "vfx": False})
check(fails, "034 power_fluctuation=degraded",
      r.status_code == 200 and r.get_json()["availability"] == "degraded")

# ── 未知并发症被拒，不污染状态 ────────────────────────────────────
before = db.get_state(sid)["active_complication"]
r = rogue.post("/api/complication", json={"kind": "earthquake", "vfx": False})
check(fails, "034 未知并发症被拒", r.status_code == 200 and not r.get_json()["ok"])
check(fails, "034 拒绝后状态不变", db.get_state(sid)["active_complication"] == before)

# ── 角色限制：红/蓝队不能注入并发症 ──────────────────────────────
r = red.post("/api/complication", json={"kind": "storm_warning", "vfx": False})
check(fails, "034 红队注入被拒(403/302)", r.status_code in (403, 302))
r = blue.post("/api/complication", json={"kind": "storm_warning", "vfx": False})
check(fails, "034 蓝队注入被拒(403/302)", r.status_code in (403, 302))

# ── 等候室守卫：复位回 waiting 后玩法动作被 409 ──────────────────
teacher.post(f"/api/sessions/{sid}/reset")
r = rogue.post("/api/complication", json={"kind": "storm_warning", "vfx": False})
check(fails, "034 waiting 会话并发症被 409", r.status_code == 409)
check(fails, "034 拦截写 lobby_action_denied 审计",
      any(a["action"] == "lobby_action_denied" for a in db.list_audit(1000)))

print(f"\n[28] CMS-034 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
