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

print(f"\n[23] 批次2 UI FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
