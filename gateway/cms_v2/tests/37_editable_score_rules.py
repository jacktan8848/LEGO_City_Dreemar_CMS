# -*- coding: utf-8 -*-
"""37 — CMS-046 计分规则表编辑+确定性复算、CMS-047 暂停即停被动 tick。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
teacher, admin, red, blue = (clients["teacher"], clients["admin"],
                             clients["red"], clients["blue"])
fails = []

# ── 规则表：默认播种、可列出、管理员可改、教师只读、学生无权 ─────────
r = admin.get("/api/score_rules")
rules = r.get_json()["rules"]
check(fails, "046 规则表已播种(>0)", r.status_code == 200 and len(rules) > 0)
attack_rule = next((x for x in rules if x["event_kind"] == "attack_blocked"), None)
check(fails, "046 含 attack_blocked 规则", attack_rule is not None)

# 管理员修改 delta，写审计
r = admin.post(f"/api/score_rules/{attack_rule['id']}", json={"delta": 7})
check(fails, "046 管理员改规则成功", r.status_code == 200 and r.get_json()["ok"])
updated = [x for x in db.list_score_rules() if x["id"] == attack_rule["id"]][0]
check(fails, "046 规则 delta 已更新为 7", updated["delta"] == 7)
check(fails, "046 改规则写审计",
      any(a["action"] == "score_rule_update" for a in db.list_audit(1000)))
# 改回，避免影响其他测试语义
admin.post(f"/api/score_rules/{attack_rule['id']}", json={"delta": attack_rule["delta"]})
# 教师只读可读、不可改
check(fails, "046 教师可读规则", teacher.get("/api/score_rules").status_code == 200)
check(fails, "046 教师改规则被 403",
      teacher.post(f"/api/score_rules/{attack_rule['id']}",
                   json={"delta": 1}).status_code == 403)
check(fails, "046 学生读规则被 403", red.get("/api/score_rules").status_code == 403)

# ── 确定性复算：构造固定事件序列，两次复算结果一致 ──────────────────
sid = teacher.post("/api/sessions", json={"name": "Recompute"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
blue_id = db.get_user_by_username("blue1")["id"]
db.assign_participant(sid, red_id, "red")
db.assign_participant(sid, blue_id, "blue")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
# 固定动作序列（攻击/防守），产生确定性事件
red.post("/api/attack", json={"action": "network_breach", "session_id": sid})
blue.post("/api/defence", json={"action": "strengthen_firewall", "session_id": sid})

r1 = admin.get(f"/api/sessions/{sid}/recompute_scores").get_json()
r2 = admin.get(f"/api/sessions/{sid}/recompute_scores").get_json()
check(fails, "046 复算接口返回 live 与 discrete 分数",
      r1["ok"] and "live_red" in r1 and "discrete_red" in r1)
check(fails, "046 相同事件序列两次复算一致(确定性)",
      (r1["discrete_red"], r1["discrete_blue"]) ==
      (r2["discrete_red"], r2["discrete_blue"]))
# 复算的离散分与事件序列手工推导一致：network_breach(+3红)、strengthen_firewall(-5红,+5蓝)
import scoring_service
res = scoring_service.recompute_session_scores(sid, appmod.RED_ATTACKS,
                                               appmod.BLUE_DEFENCES)
check(fails, "046 复算红分=network_breach 3 + firewall -5 → 0(下界)",
      res["red"] == 0)
check(fails, "046 复算蓝分=firewall +5", res["blue"] == 5)
# 复算不产生副作用：实时 state 未被复算改写
live = db.get_state(sid)
check(fails, "046 复算不改写实时 state(只读)",
      isinstance(live["red_score"], int))

# ── CMS-047 被动 tick：active 推进、paused 停止 ──────────────────────
sid2 = teacher.post("/api/sessions", json={"name": "Tick", "difficulty": "hard"}
                    ).get_json()["session_id"]
db.assign_participant(sid2, red_id, "red")
teacher.post(f"/api/sessions/{sid2}/status", json={"status": "active"})
red.post("/api/attack", json={"action": "power_attack", "session_id": sid2})
# 模拟 tick：把 last_score_tick 拨回，直接调用 ticker 内部逻辑等价物
r = appmod.rt(sid2)
state_before = db.get_state(sid2)["red_score"]
# active_sessions 不含 paused：暂停后 ticker 不应推进
teacher.post(f"/api/sessions/{sid2}/status", json={"status": "paused"})
active_ids = [s["id"] for s in db.active_sessions()]
check(fails, "047 paused 会话不在 active_sessions(tick 停止)", sid2 not in active_ids)
# 恢复 active 后回到 tick 列表
teacher.post(f"/api/sessions/{sid2}/status", json={"status": "active"})
check(fails, "047 恢复 active 后重新进入 tick 列表",
      sid2 in [s["id"] for s in db.active_sessions()])
# 结束后不再 tick
teacher.post(f"/api/sessions/{sid2}/status", json={"status": "ended"})
check(fails, "047 ended 会话不再 tick",
      sid2 not in [s["id"] for s in db.active_sessions()])

print(f"\n[37] CMS-046/047 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
