# -*- coding: utf-8 -*-
"""15 — CMS-007 会话创建扩展字段：班级标识/场景类型/计划人数/隔离。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
teacher = clients["teacher"]
fails = []

# 带完整扩展字段创建会话
payload = {
    "name": "Class 7B Cyber Drill", "difficulty": "hard",
    "class_identifier": "7B-2026", "scenario_type": "POWER_STATION_ATTACK",
    "planned_red": 5, "planned_blue": 5, "expiry_rule": "freeze",
    "attack_frequency": "high", "attack_strength": "medium",
    "complication_trigger": "storm", "time_limit_minutes": 30,
}
r = teacher.post("/api/sessions", json=payload)
check(fails, "007 创建会话 200", r.status_code == 200 and r.get_json()["ok"])
sid = r.get_json()["session_id"]
sess = db.get_session(sid)
check(fails, "007 班级标识落库", sess["class_identifier"] == "7B-2026")
check(fails, "007 场景类型落库", sess["scenario_type"] == "POWER_STATION_ATTACK")
check(fails, "007 计划红队人数", sess["planned_red"] == 5)
check(fails, "007 计划蓝队人数", sess["planned_blue"] == 5)
check(fails, "007 过期规则落库", sess["expiry_rule"] == "freeze")
check(fails, "007 攻击频率/强度/突发条件",
      sess["attack_frequency"] == "high" and sess["attack_strength"] == "medium"
      and sess["complication_trigger"] == "storm")
check(fails, "007 新会话默认 waiting", sess["status"] == "waiting")

# 非法枚举被拒
r = teacher.post("/api/sessions", json={"name": "bad", "scenario_type": "NOPE"})
check(fails, "007 非法场景类型拒绝", r.status_code == 200 and not r.get_json()["ok"])
r = teacher.post("/api/sessions", json={"name": "bad2", "expiry_rule": "explode"})
check(fails, "007 非法过期规则拒绝", not r.get_json()["ok"])
r = teacher.post("/api/sessions", json={"name": "bad3", "planned_red": 999})
check(fails, "007 计划人数越界拒绝", not r.get_json()["ok"])

# 两会话数据隔离
s2 = teacher.post("/api/sessions", json={"name": "Second", "class_identifier": "8A"}).get_json()["session_id"]
db.assign_participant(sid, db.get_user_by_username("red1")["id"], "red")
check(fails, "007 参与者仅属会话1",
      len(db.list_participants(sid)) == 1 and len(db.list_participants(s2)) == 0)

print(f"\n[15] CMS-007 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
