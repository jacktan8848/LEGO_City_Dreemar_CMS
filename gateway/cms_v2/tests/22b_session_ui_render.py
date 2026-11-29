# -*- coding: utf-8 -*-
"""23(批次2 UI) — 会话管理页渲染：扩展字段/复位/模板控件可见，且模板可端到端操作。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
teacher = clients["teacher"]
fails = []

# 建一个会话并选中
sid = teacher.post("/api/sessions", json={
    "name": "UI Session", "class_identifier": "11A", "expiry_rule": "freeze",
}).get_json()["session_id"]
r = teacher.get(f"/teacher/sessions?session_id={sid}")
check(fails, "会话管理页 200", r.status_code == 200)
html = r.get_data(as_text=True)
check(fails, "含班级标识输入", 'id="new-session-class"' in html)
check(fails, "含场景类型选择", 'id="new-session-scenario"' in html)
check(fails, "含计划人数", 'id="new-session-planned-red"' in html)
check(fails, "含过期规则选择", 'id="new-session-expiry"' in html)
check(fails, "创建表单含攻击参数", 'id="new-session-frequency"' in html and 'id="new-session-strength"' in html and 'id="new-session-complication"' in html)
check(fails, "含复位按钮", 'id="reset-session"' in html)
check(fails, "含模板面板", 'id="save-template-form"' in html)

# 模板端到端：保存 -> 列表渲染 -> 实例化
tpl = teacher.post("/api/templates", json={
    "name": "UI Tpl", "difficulty": "easy", "class_identifier": "11A"}).get_json()
check(fails, "模板保存", tpl["ok"])
html2 = teacher.get("/teacher/sessions").get_data(as_text=True)
check(fails, "模板出现在页面", "UI Tpl" in html2 and "data-tpl-use" in html2)
inst = teacher.post(f"/api/templates/{tpl['template_id']}/instantiate",
                    json={"name": "From UI Tpl"}).get_json()
check(fails, "模板实例化", inst["ok"] and inst["session_id"] != sid)

# 用户管理页仍可渲染（批次1 回归）
check(fails, "用户管理页 200", teacher.get("/teacher/users").status_code == 200)

html = teacher.get(f"/teacher/sessions?session_id={sid}").get_data(as_text=True)
check(fails, "参数编辑含时限补丁与难度应用", all(mark in html for mark in (
    'id="param-timelimit"', 'id="param-patch-duration"', 'id="apply-difficulty-profile"')))
r = teacher.post(f"/api/sessions/{sid}/params", json={
    "time_limit_minutes": 25, "patch_duration_seconds": 75,
    "attack_frequency": "high", "attack_strength": "medium",
    "complication_trigger": "storm", "expiry_rule": "freeze"})
check(fails, "参数界面提交的完整字段已落库", r.get_json()["ok"] and
      db.get_session(sid)["patch_duration_seconds"] == 75 and
      db.get_session(sid)["time_limit_minutes"] == 25 and
      db.get_session(sid)["attack_frequency"] == "high")
check(fails, "非法时限和补丁时长拒绝", not teacher.post(
    f"/api/sessions/{sid}/params", json={"time_limit_minutes": 0}).get_json()["ok"]
    and not teacher.post(f"/api/sessions/{sid}/params", json={"patch_duration_seconds": 0}).get_json()["ok"])
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
teacher.post(f"/api/sessions/{sid}/params", json={"time_limit_minutes": 30})
check(fails, "运行中调时限刷新剩余秒数", db.get_session(sid)["time_remaining_seconds"] is not None and
      0 <= db.get_session(sid)["time_remaining_seconds"] <= 1800)
db.update_session_params(sid, security_strength=1, tools_per_team=4)
r = teacher.post(f"/api/sessions/{sid}/difficulty", json={"difficulty": "easy"})
check(fails, "只切难度不隐式套用参数", r.get_json()["ok"] and r.get_json()["applied"] is None and
      db.get_session(sid)["difficulty"] == "easy" and db.get_session(sid)["security_strength"] == 1 and
      db.get_session(sid)["tools_per_team"] == 4)
r = teacher.post(f"/api/sessions/{sid}/difficulty", json={"difficulty": "hard", "apply_profile": True})
profile = db.get_difficulty_profile("hard")
check(fails, "按钮应用所选难度完整参数", r.get_json()["ok"] and
      db.get_session(sid)["security_strength"] == profile["security_strength"] and
      db.get_session(sid)["tools_per_team"] == profile["tools_per_team"] and
      db.get_state(sid)["severity"] == profile["default_severity"])
db.assign_participant(sid, db.get_user_by_username("blue1")["id"], "blue")

for role, path, markers in (
    ("admin", "/admin/operations", ('id="retention-days"', 'id="retention-session"', 'id="retention-result"')),
    ("blue", "/blue", ('id="infra-sites"', 'id="defence-result"', 'loadInfrastructure')),
    ("rogue", "/rogue", ('id="rogue-tv1-clip"', 'id="rogue-tv1-form"', '/tv1/manual')),
    ("teacher", f"/teacher/operations?session_id={sid}", ('id="gateway-outage-warning"', 'authoritative_sites', 'authority-sites')),
):
    html = clients[role].get(path).get_data(as_text=True)
    check(fails, f"{role} 新增 UI 实际渲染", all(marker in html for marker in markers))
    check(fails, f"{role} 通信历史入口与授权导出", 'id="communication-history"' in html and 'id="history-export"' in html)

print(f"\n[23] 批次2 UI FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
