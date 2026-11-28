# -*- coding: utf-8 -*-
"""18 — CMS-010 会中改派：队伍变更、移除、审计、Socket 刷新事件。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
teacher = clients["teacher"]
fails = []

sid = teacher.post("/api/sessions", json={"name": "Reassign"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]

# 捕获 Socket 推送事件
emitted = []
import app as appmod
orig_emit = appmod.emit_event
def spy(session_id, event, data, channel=None):
    emitted.append((event, data))
appmod.emit_event = spy
try:
    # 初次分配到红队
    r = teacher.post(f"/api/sessions/{sid}/assign", json={"user_id": red_id, "team": "red"})
    check(fails, "010 分配红队 200", r.status_code == 200)
    check(fails, "010 队伍落库 red", db.get_participant(sid, red_id)["team"] == "red")

    # 改派到蓝队
    r = teacher.post(f"/api/sessions/{sid}/assign", json={"user_id": red_id, "team": "blue"})
    check(fails, "010 改派蓝队 200", r.status_code == 200)
    check(fails, "010 队伍更新 blue", db.get_participant(sid, red_id)["team"] == "blue")
    check(fails, "010 推送 team_reassigned 事件",
          any(e[0] == "team_reassigned" and e[1].get("team") == "blue" for e in emitted))
    check(fails, "010 改派写审计(from->to)",
          any(a["action"] == "participant_reassign" for a in db.list_audit(500)))

    # 移除
    r = teacher.post(f"/api/sessions/{sid}/assign", json={"user_id": red_id, "team": "remove"})
    check(fails, "010 移除参与者 200", r.status_code == 200)
    check(fails, "010 参与者已移除", db.get_participant(sid, red_id) is None)
    check(fails, "010 移除写审计",
          any(a["action"] == "participant_remove" for a in db.list_audit(500)))

    # 非法队伍拒绝
    r = teacher.post(f"/api/sessions/{sid}/assign", json={"user_id": red_id, "team": "purple"})
    check(fails, "010 非法队伍拒绝", not r.get_json()["ok"])
finally:
    appmod.emit_event = orig_emit

print(f"\n[18] CMS-010 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
