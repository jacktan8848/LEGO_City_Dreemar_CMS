# -*- coding: utf-8 -*-
"""25 — CMS-022 十点位视图读取 1D.2 权威状态，不另造独立点位事件。"""
import sys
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

# 合同 1D.2 是场景全局等级驱动点位，不允许 P2 独立升到 5。
import incident_authority as authority
import uuid


def ev(scenario, level):
    authority.ingest({
        "eventId": str(uuid.uuid4()), "sessionId": sid, "scenario": scenario,
        "action": "SET_LEVEL", "level": level,
        "eventTime": authority.iso_utc(authority.utc_now()),
        "source": "simulator", "origin": "mock", "authenticated": True,
    })


teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
ev("POWER", 2)   # P1=2 / P2=1
ev("WATER", 4)   # W1=4 / W2=3 / W3=2 / W4=1
r = blue.get(f"/api/sessions/{sid}/infrastructure")
body = r.get_json()
sites = {s["site"]: s for s in body["sites"]}
check(fails, "022 P1 受攻击等级2", sites["P1"]["level"] == 2 and sites["P1"]["status"] == "under_attack")
check(fails, "022 P2 累积强度1", sites["P2"]["level"] == 1 and sites["P2"]["status"] == "under_attack")
check(fails, "022 W1 失陷等级4", sites["W1"]["status"] == "compromised")
check(fails, "022 其余仍 secure", sites["W5"]["status"] == "secure")
check(fails, "022 汇总: 1失陷5受攻4安全",
      body["summary"]["compromised"] == 1 and body["summary"]["under_attack"] == 5
      and body["summary"]["secure"] == 4)
check(fails, "022 来源标注 mock", body["origin"] == "mock" and sites["P1"]["origin"] == "mock")

# 全局 Level 5 时 P1 强度 5，累积激活五个点位。
ev("POWER", 5)
r = blue.get(f"/api/sessions/{sid}/infrastructure")
sites = {s["site"]: s for s in r.get_json()["sites"]}
check(fails, "022 等级更新为最新事件", sites["P1"]["level"] == 5 and sites["P1"]["status"] == "compromised")

# 未登录不可访问
anon = app.test_client()
r = anon.get(f"/api/sessions/{sid}/infrastructure")
check(fails, "022 未登录重定向/拒绝", r.status_code in (302, 401))

print(f"\n[25] CMS-022 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
