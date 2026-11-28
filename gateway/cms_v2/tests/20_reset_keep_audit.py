# -*- coding: utf-8 -*-
"""20 — CMS-013 复位只清运行态，保留历史事件、审计、参与者、报告字段。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
teacher = clients["teacher"]
fails = []

sid = teacher.post("/api/sessions", json={"name": "KeepAudit"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
db.assign_participant(sid, red_id, "red")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
db.adjust_scores(sid, red_delta=40, blue_delta=10)
db.log_event(sid, red_id, "attack", "power_attack")
db.set_report_notes(sid, "trainer narrative", "improvement plan")
audit_before = len(db.export_audit())
events_before = len(db.list_events(sid))
parts_before = len(db.list_participants(sid))

r = teacher.post(f"/api/sessions/{sid}/reset")
check(fails, "13 复位成功", r.status_code == 200)
check(fails, "13 分数清零", db.get_state(sid)["red_score"] == 0)
check(fails, "13 回到 waiting", db.get_session(sid)["status"] == "waiting")
# 保留项
check(fails, "13 参与者保留", len(db.list_participants(sid)) == parts_before)
check(fails, "13 历史事件保留(含reset新增)", len(db.list_events(sid)) >= events_before)
check(fails, "13 审计只增不减", len(db.export_audit()) >= audit_before)
check(fails, "13 报告备注保留", db.get_session(sid)["report_notes"] == "trainer narrative")
# 运行态 runtime 被清
import app as appmod
with appmod._runtime_lock:
    check(fails, "13 内存运行态清除", sid not in appmod._runtime)

print(f"\n[20] CMS-013 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
