# -*- coding: utf-8 -*-
"""26 — CMS-023 防守十项目录 + CMS-024 补丁时长可配置 + CMS-026 防守反馈。"""
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
teacher, blue = clients["teacher"], clients["blue"]
fails = []

# ── CMS-023 防守目录补足十项（含流量监测/关键资产保护）────────────
required_defences = [
    "strengthen_firewall", "monitor_traffic", "patch_vulnerability",
    "lock_down_access", "increase_security", "protect_assets",
    "isolate_system", "restore_backup", "recover_infra", "emergency_response",
]
check(fails, "023 防守动作正好 10 项", len(appmod.BLUE_DEFENCES) == 10)
for d in required_defences:
    check(fails, f"023 含防守动作 {d}", d in appmod.BLUE_DEFENCES)
button_actions = {b["action"] for b in appmod.BLUE_TOOL_BUTTONS}
check(fails, "023 按钮覆盖全部 10 项", set(required_defences) <= button_actions)
check(fails, "023 含流量监测", "monitor_traffic" in appmod.BLUE_DEFENCES)
check(fails, "023 含关键资产保护", "protect_assets" in appmod.BLUE_DEFENCES)
check(fails, "023 每项有分值定义",
      all("blue" in spec for spec in appmod.BLUE_DEFENCES.values()))

# ── 建 active 会话，开放全部工具，分配蓝队 ────────────────────────
sid = teacher.post("/api/sessions", json={
    "name": "Defence", "tools_per_team": 11}).get_json()["session_id"]
blue_id = db.get_user_by_username("blue1")["id"]
db.assign_participant(sid, blue_id, "blue")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})

# ── CMS-026 执行多个不触网防守动作，验证成败反馈与计分 ───────────
for action in ("strengthen_firewall", "monitor_traffic", "lock_down_access",
               "increase_security", "protect_assets", "isolate_system"):
    r = blue.post("/api/defence", json={"action": action}).get_json()
    check(fails, f"026 {action} 成功并返回分数",
          r.get("ok") and "blue_score" in r and "red_score" in r)
defence_events = [e for e in db.list_events(sid) if e["event_type"] == "defence"]
check(fails, "026 防守尝试均记录历史", len(defence_events) >= 6)
check(fails, "026 防守反馈包含实际动作、增减分和是否缓解", all(
    key in blue.post("/api/defence", json={"action": "strengthen_firewall"}).get_json()
    for key in ("label", "blue_delta", "red_delta", "mitigation", "patch_seconds")))
r = blue.post("/api/defence", json={"action": "patch_vulnerability"}).get_json()
check(fails, "026 补丁反馈包含时长", r["patch_seconds"] == 30)
check(fails, "026 蓝队分数增长", db.get_state(sid)["blue_score"] > 0)
# 未知防守动作拒绝
r = blue.post("/api/defence", json={"action": "magic_shield"}).get_json()
check(fails, "026 未知防守拒绝", not r.get("ok"))

# ── CMS-024 补丁时长：全局配置 ────────────────────────────────────
db.set_config("patch_duration_seconds", 45, updated_by=1)
sess = db.get_session(sid)
check(fails, "024 全局补丁时长解析=45", appmod.patch_window_seconds(sess) == 45)
blue.post("/api/defence", json={"action": "patch_vulnerability"})
r = appmod.rt(sid)
expected_until = time.time() + 45
check(fails, "024 补丁窗口按全局45s设置", abs(r["patch_until"] - expected_until) < 2)

# 会话级覆盖优先于全局
db.update_session_params(sid, patch_duration_seconds=90)
sess = db.get_session(sid)
check(fails, "024 会话覆盖=90 优先", appmod.patch_window_seconds(sess) == 90)
blue.post("/api/defence", json={"action": "patch_vulnerability"})
r = appmod.rt(sid)
expected_until2 = time.time() + 90
check(fails, "024 补丁窗口按会话90s设置", abs(r["patch_until"] - expected_until2) < 2)

# 兜底：清空配置与覆盖时回到基线 30s
db.set_config("patch_duration_seconds", 30, updated_by=1)
db.update_session_params(sid, patch_duration_seconds=None)
sess = db.get_session(sid)
check(fails, "024 基线兜底 30s", appmod.patch_window_seconds(sess) == 30)

# 补丁拦截红队攻击（同会话；需要红队成员）
red_id = db.get_user_by_username("red1")["id"]
db.assign_participant(sid, red_id, "red")
blue.post("/api/defence", json={"action": "patch_vulnerability"})  # 激活补丁
red = clients["red"]
atk = red.post("/api/attack", json={"action": "power_attack"}).get_json()
check(fails, "024 补丁期间红队攻击被拦截", atk.get("blocked") is True and not atk.get("ok"))
check(fails, "024 拦截写 blocked 事件",
      any(e["event_type"] == "blocked" for e in db.list_events(sid)))

print(f"\n[26] CMS-023/024/026 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
