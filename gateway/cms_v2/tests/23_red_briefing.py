# -*- coding: utf-8 -*-
"""23 — CMS-016 结构化任务简报：六要素、队伍隔离、教职工写入、审计。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
teacher, red, blue = clients["teacher"], clients["red"], clients["blue"]
fails = []

sid = teacher.post("/api/sessions", json={"name": "Brief"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
blue_id = db.get_user_by_username("blue1")["id"]
db.assign_participant(sid, red_id, "red")
db.assign_participant(sid, blue_id, "blue")

brief = {
    "objectives": ["Compromise the power grid"],
    "sectors": ["P1", "P2"],
    "phases": ["recon", "breach", "exfil"],
    "constraints": ["no real systems"],
    "tools": ["network_breach", "data_extraction"],
    "progress": ["recon complete"],
}
# 教师写红队简报
r = teacher.post(f"/api/sessions/{sid}/briefing/red", json=brief)
check(fails, "016 教师写红队简报 200", r.status_code == 200 and r.get_json()["ok"])
check(fails, "016 写审计",
      any(a["action"] == "briefing_update" for a in db.list_audit(500)))

# 红队可读自己的简报且含六要素
r = red.get(f"/api/sessions/{sid}/briefing/red")
body = r.get_json()
check(fails, "016 红队读自己简报 200", r.status_code == 200 and body["ok"])
payload = body["briefing"]["payload"]
check(fails, "016 六要素齐全",
      all(k in payload for k in ("objectives", "sectors", "phases",
                                 "constraints", "tools", "progress")))
check(fails, "016 简报内容正确", payload["objectives"] == brief["objectives"])

# 队伍隔离：红队不能读蓝队简报（蓝队尚未建 -> forbidden 而非越权读）
db.upsert_briefing(sid, "blue", {"objectives": ["defend"]})
r = red.get(f"/api/sessions/{sid}/briefing/blue")
check(fails, "016 红队读蓝队简报被 403", r.status_code == 403)
r = blue.get(f"/api/sessions/{sid}/briefing/blue")
check(fails, "016 蓝队读自己简报 200", r.status_code == 200)

# 学生不能写简报
r = red.post(f"/api/sessions/{sid}/briefing/red", json={"objectives": ["hack"]})
check(fails, "016 学生写简报被 403", r.status_code == 403)

# 更新（upsert）覆盖且保持每会话每队一条
teacher.post(f"/api/sessions/{sid}/briefing/red", json={"objectives": ["new obj"]})
check(fails, "016 upsert 仍只有一条",
      len([b for b in db.query("SELECT * FROM mission_briefings WHERE session_id=?", (sid,))]) == 2)
check(fails, "016 更新内容生效",
      db.get_briefing(sid, "red")["payload"]["objectives"] == ["new obj"])

# 非法队伍
r = teacher.get(f"/api/sessions/{sid}/briefing/green")
check(fails, "016 非法队伍 400", r.status_code == 400)

print(f"\n[23] CMS-016 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
