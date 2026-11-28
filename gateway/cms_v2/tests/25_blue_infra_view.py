# -*- coding: utf-8 -*-
"""25 — CMS-022 双场景 10 点位基础设施视图（W1-5/P1-5，模拟来源标注 mock）。"""
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
teacher, blue = clients["teacher"], clients["blue"]
fails = []

sid = teacher.post("/api/sessions", json={"name": "Infra"}).get_json()["session_id"]
blue_id = db.get_user_by_username("blue1")["id"]
db.assign_participant(sid, blue_id, "blue")

# 初始：10 点位全部安全、等级 0
r = blue.get(f"/api/sessions/{sid}/infrastructure")
body = r.get_json()
check(fails, "022 视图 200", r.status_code == 200 and body["ok"])
check(fails, "022 固定 10 点位", len(body["sites"]) == 10)
check(fails, "022 点位 ID 正确",
      [s["site"] for s in body["sites"]] == list(db.AR_SITE_IDS))
check(fails, "022 初始全 secure", all(s["status"] == "secure" and s["level"] == 0 for s in body["sites"]))
check(fails, "022 汇总初始", body["summary"]["secure"] == 10 and body["summary"]["compromised"] == 0)

# 注入模拟 canonical 事件（origin=mock，显式标注）
now = time.strftime("%Y-%m-%dT%H:%M:%S")
def ev(site, level, source="red", action="SET_LEVEL"):
    eid = f"evt-{sid}-{site}-{level}-{time.time_ns()}"
    db.record_incident_event(
        event_id=eid, session_id=sid, scenario="POWER_STATION_ATTACK",
        action=action, level=level, event_time=now, source=source,
        actor_id=blue_id, metadata={"site": site}, origin="mock")

ev("P1", 2)   # under_attack
ev("P2", 5)   # compromised
ev("W1", 4)   # compromised
r = blue.get(f"/api/sessions/{sid}/infrastructure")
body = r.get_json()
sites = {s["site"]: s for s in body["sites"]}
check(fails, "022 P1 受攻击等级2", sites["P1"]["level"] == 2 and sites["P1"]["status"] == "under_attack")
check(fails, "022 P2 失陷等级5", sites["P2"]["level"] == 5 and sites["P2"]["status"] == "compromised")
check(fails, "022 W1 失陷等级4", sites["W1"]["status"] == "compromised")
check(fails, "022 其余仍 secure", sites["W5"]["status"] == "secure")
check(fails, "022 汇总: 2失陷1受攻7安全",
      body["summary"]["compromised"] == 2 and body["summary"]["under_attack"] == 1
      and body["summary"]["secure"] == 7)
check(fails, "022 来源标注 mock", body["origin"] == "mock" and sites["P1"]["origin"] == "mock")

# 同点位更高等级覆盖（取最新事件）
ev("P1", 5)
r = blue.get(f"/api/sessions/{sid}/infrastructure")
sites = {s["site"]: s for s in r.get_json()["sites"]}
check(fails, "022 等级更新为最新事件", sites["P1"]["level"] == 5 and sites["P1"]["status"] == "compromised")

# 未登录不可访问
anon = app.test_client()
r = anon.get(f"/api/sessions/{sid}/infrastructure")
check(fails, "022 未登录重定向/拒绝", r.status_code in (302, 401))

print(f"\n[25] CMS-022 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
