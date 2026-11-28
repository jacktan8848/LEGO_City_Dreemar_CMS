# -*- coding: utf-8 -*-
"""24 — CMS-020 模拟攻击目录(overload/traffic/extraction/privilege) + CMS-021 成败/进度。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
red, teacher = clients["red"], clients["teacher"]
fails = []

# ── CMS-020 目录完整性：四类合同要求动作均存在且为沙箱模拟 ─────────
required = {
    "system_overload": "overload",
    "traffic_attack": "traffic",
    "data_extraction": "extraction",
    "escalate_privileges": "privilege",
}
for action, label in required.items():
    check(fails, f"020 含{label}攻击({action})", action in appmod.RED_ATTACKS)
check(fails, "020 攻击目录>=10项", len(appmod.RED_ATTACKS) >= 10)
check(fails, "020 每个动作有分值定义",
      all("score" in spec for spec in appmod.RED_ATTACKS.values()))
# 工具按钮覆盖全部目录动作
button_actions = {b["action"] for b in appmod.RED_TOOL_BUTTONS}
check(fails, "020 按钮覆盖所有攻击动作", set(appmod.RED_ATTACKS) <= button_actions)

# ── 建 active 会话并分配红队（开放全部 11 个工具以覆盖完整目录）──
sid = teacher.post("/api/sessions", json={
    "name": "Attack", "tools_per_team": 11}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
db.assign_participant(sid, red_id, "red")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
st0 = db.get_state(sid)

# ── CMS-020/021 执行四类沙箱攻击（均不触网），验证结果、进度与冷却 ─
for action in required:
    r = red.post("/api/attack", json={"action": action})
    body = r.get_json()
    check(fails, f"020/021 {action} ok", body.get("ok"))
    check(fails, f"020 {action} 沙箱无网关 warning", "warning" not in body)
    # CMS-021 立即重复同动作 -> 冷却拒绝（失败反馈，不加分）
    score_before = db.get_state(sid)["red_score"]
    again = red.post("/api/attack", json={"action": action}).get_json()
    check(fails, f"021 {action} 冷却期重复被拒",
          (not again.get("ok")) and "cooldown" in again.get("error", ""))
    check(fails, f"021 {action} 失败不加分",
          db.get_state(sid)["red_score"] == score_before)
st1 = db.get_state(sid)
check(fails, "021 红队分数累加(任务进度)", st1["red_score"] > st0["red_score"])

# 每次成功尝试都落 events，含动作名（成功记录）
attack_events = [e for e in db.list_events(sid) if e["event_type"] == "attack"]
check(fails, "021 成功尝试均记录事件", len(attack_events) >= 4)
check(fails, "021 事件含具体动作",
      all(e["action"] in appmod.RED_ATTACKS for e in attack_events))

# ── 等候室外不可攻击（回归 CMS-009）──────────────────────────────
sid2 = teacher.post("/api/sessions", json={"name": "Lobby2"}).get_json()["session_id"]
db.assign_participant(sid2, red_id, "red")  # 红队最新会话变成 sid2(waiting)
r = red.post("/api/attack", json={"action": "data_extraction"})
check(fails, "020 waiting 会话攻击被拒", not r.get_json().get("ok"))

print(f"\n[24] CMS-020/021 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
