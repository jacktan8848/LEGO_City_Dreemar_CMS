# -*- coding: utf-8 -*-
"""22 — CMS-015 会话模板：保存配置快照、列表、从模板新建、删除，不含学生身份。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
teacher = clients["teacher"]
fails = []

# 先建一个带参与者的会话作为对比
sid = teacher.post("/api/sessions", json={
    "name": "Source Session", "difficulty": "hard", "class_identifier": "9C",
    "time_limit_minutes": 45, "attack_frequency": "high",
}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
db.assign_participant(sid, red_id, "red")

# 保存模板（只含配置，不含参与者）
r = teacher.post("/api/templates", json={
    "name": "Hard Drill Template", "difficulty": "hard",
    "class_identifier": "9C", "time_limit_minutes": 45,
    "attack_frequency": "high", "tools_per_team": 5,
})
check(fails, "15 保存模板 200", r.status_code == 200 and r.get_json()["ok"])
tpl_id = r.get_json()["template_id"]

# 列表
r = teacher.get("/api/templates")
tpls = r.get_json()["templates"]
check(fails, "15 模板列表含新模板", any(t["id"] == tpl_id for t in tpls))
tpl = db.get_session_template(tpl_id)
import json as _json
payload = _json.loads(tpl["payload"])
check(fails, "15 快照含配置", payload["difficulty"] == "hard" and payload["time_limit_minutes"] == 45)
check(fails, "15 快照不含参与者字段", "participants" not in payload and "user_id" not in payload)
check(fails, "15 模板无学生身份列", "participant" not in tpl.keys())

# 从模板实例化新会话
r = teacher.post(f"/api/templates/{tpl_id}/instantiate", json={"name": "From Template"})
check(fails, "15 实例化 200", r.status_code == 200 and r.get_json()["ok"])
new_sid = r.get_json()["session_id"]
new_sess = db.get_session(new_sid)
check(fails, "15 新会话继承难度", new_sess["difficulty"] == "hard")
check(fails, "15 新会话继承班级标识", new_sess["class_identifier"] == "9C")
check(fails, "15 新会话继承时长", new_sess["time_limit_minutes"] == 45)
check(fails, "15 新会话无任何参与者", len(db.list_participants(new_sid)) == 0)
check(fails, "15 新会话是全新身份", new_sid != sid)
check(fails, "15 源会话参与者不受影响", len(db.list_participants(sid)) == 1)
check(fails, "15 实例化写审计",
      any(a["action"] == "template_instantiate" for a in db.list_audit(500)))

# 未命名模板拒绝
r = teacher.post("/api/templates", json={"name": "  "})
check(fails, "15 空名模板拒绝", not r.get_json()["ok"])

# 删除模板
r = teacher.delete(f"/api/templates/{tpl_id}")
check(fails, "15 删除模板 200", r.status_code == 200 and r.get_json()["ok"])
check(fails, "15 模板已删除", db.get_session_template(tpl_id) is None)
r = teacher.delete(f"/api/templates/99999")
check(fails, "15 删除不存在模板 404", r.status_code == 404)

print(f"\n[22] CMS-015 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
