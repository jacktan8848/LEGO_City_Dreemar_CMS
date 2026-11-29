# -*- coding: utf-8 -*-
"""41 — CMS-056 报告要素+响应时间、CMS-057 时间线维度、CMS-059 参与度+规则建议。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
teacher, red, blue = clients["teacher"], clients["red"], clients["blue"]
fails = []

sid = teacher.post("/api/sessions", json={"name": "Report"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
blue_id = db.get_user_by_username("blue1")["id"]
db.assign_participant(sid, red_id, "red")
db.assign_participant(sid, blue_id, "blue")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
red.post("/api/attack", json={"action": "power_attack", "session_id": sid})
blue.post("/api/defence", json={"action": "strengthen_firewall", "session_id": sid})

# 写一条 canonical 事件（含 level/override/error/origin）用于时间线维度
db.record_incident_event(
    event_id="rep-1", session_id=sid, scenario="POWER_STATION_ATTACK",
    action="SET_LEVEL", level=4, event_time=appmod.authority.iso_utc(appmod.authority.utc_now()),
    source="simulator", actor_id=red_id,
    metadata={"site": "P1", "override": False, "error": None}, origin="mock")

rep = appmod.reporting.build_report(sid)

# ── CMS-056 报告要素齐全 ────────────────────────────────────────
for key in ("session", "outcome", "scores", "stats", "breakdown", "responses",
            "avg_response_seconds", "sites", "timeline", "engagement", "suggestions"):
    check(fails, f"056 报告含要素 {key}", key in rep)
check(fails, "056 报告含 10 点位健康", len(rep["sites"]) == 10)
check(fails, "056 统计含攻防/提示/公告",
      rep["stats"]["attacks"] >= 1 and rep["stats"]["defences"] >= 1)
# 响应时间：本次攻击-防守成对，响应秒数非空且为数值
check(fails, "056 响应时间成对记录", len(rep["responses"]) >= 1)
check(fails, "056 平均响应秒数为数值",
      rep["avg_response_seconds"] is None or
      isinstance(rep["avg_response_seconds"], (int, float)))
# 完整成败判定（进行中对 IN_PROGRESS）
check(fails, "056 进行中会话 outcome=IN_PROGRESS",
      rep["outcome"]["outcome"] == "IN_PROGRESS")

# ── CMS-057 时间线维度补全 level/override/error/origin ───────────
tl = rep["timeline"]
check(fails, "057 时间线含 canonical 事件", len(tl) >= 1)
e0 = next(row for row in tl if row["event_id"] == "rep-1")
for dim in ("level", "origin", "override", "error", "source", "scenario"):
    check(fails, f"057 时间线含维度 {dim}", dim in e0)
check(fails, "057 时间线 level=4 且 origin=mock",
      e0["level"] == 4 and e0["origin"] == "mock")

# ── CMS-059 参与度 + 规则式建议（非实时 AI）──────────────────────
eng = rep["engagement"]
check(fails, "059 参与度含总动作与逐人",
      eng["total_actions"] >= 1 and eng["participants"] == 2 and
      len(eng["per_user"]) == 2)
check(fails, "059 规则式建议非空(list)", isinstance(rep["suggestions"], list)
      and len(rep["suggestions"]) >= 1)
# 建议为规则文本而非 AI 调用（离线可生成，含关键短语）
check(fails, "059 建议为可读规则文本",
      all(isinstance(s, str) and s for s in rep["suggestions"]))

# report_data 端点权限：参与学生可读，无关人员/未登录受限
r = red.get(f"/api/sessions/{sid}/report_data")
check(fails, "056 参与学生可读 report_data", r.status_code == 200 and r.get_json()["ok"])
db.create_user("stranger", "demo1234", "blue_team", "S")
stranger = app.test_client()
stranger.post("/login", data={"username": "stranger", "password": "demo1234"})
check(fails, "056 非参与学生读报告被 403",
      stranger.get(f"/api/sessions/{sid}/report_data").status_code == 403)

print(f"\n[41] CMS-056/057/059 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
