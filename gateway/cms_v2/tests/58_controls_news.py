# -*- coding: utf-8 -*-
"""58 — CMS-029/036/042/043/045 控制闭环、十条 TV1 映射与持久单队列。"""
import sys
import uuid
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import incident_authority as authority
import tlr_adapter

app, db = bootstrap()
clients = make_clients(app)
teacher, red, rogue = clients["teacher"], clients["red"], clients["rogue"]
fails = []
sid = teacher.post("/api/sessions", json={"name": "Controls and TV1"}).get_json()["session_id"]
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
db.assign_participant(sid, db.get_user_by_username("red1")["id"], "red")
from datetime import datetime, timedelta, timezone
start = datetime.now(timezone.utc).replace(microsecond=0)
for scenario in ("POWER", "WATER"):
    for level in range(1, 6):
        if level > 1:
            teacher.post(f"/api/sessions/{sid}/authority/events", json={
                "scenario": scenario, "action": "RELEASE_OVERRIDE",
                "metadata": {"reason": "advance to next verified cue"}})
        r = teacher.post(f"/api/sessions/{sid}/authority/events", json={
            "eventId": f"cue-{scenario}-{level}", "scenario": scenario,
            "action": "SET_LEVEL", "level": level,
            "eventTime": authority.iso_utc(start + timedelta(seconds=level + (0 if scenario == "POWER" else 10))),
            "metadata": {"reason": "CT news mapping"},
        })
        check(fails, f"029 {scenario} L{level} 教师显式接管", r.status_code == 200 and r.get_json()["accepted"])
        cue = r.get_json()["newsCue"]
        prefix = "P" if scenario == "POWER" else "W"
        check(fails, f"042 {prefix}{level} 映射与单频道", r.status_code == 200
              and cue["channel"] == "TV1" and cue["mediaId"] == f"{prefix}{level}"
              and cue["mediaFile"] == f"{prefix}{level}.mp4"
              and cue["globalLevel"] == level and cue["siteId"] == f"{prefix}{level}")

queue = teacher.get(f"/api/sessions/{sid}/tv1/queue").get_json()["queue"]
check(fails, "043 重叠事故只有一条当前播放", queue["current"]["cueId"] == "tv1-1-0-cue-POWER-1"
      and queue["current"]["status"] == "playing" and queue["pendingCount"] == 10)
check(fails, "043 新闻不阻塞 Level 5 十点位 VFX",
      all(len(state["activeSites"]) == 5 for state in authority.snapshot(sid)["scenarios"].values()))

# 手动优先但不重叠；重复 cueId 幂等。
r = teacher.post(f"/api/sessions/{sid}/tv1/manual", json={"scenario": "WATER", "level": 3, "cueId": "manual-priority-1"})
manual = r.get_json()["cue"]
check(fails, "043 手动优先映射 W3", r.get_json()["ok"] and manual["priority"] == 10 and manual["mediaId"] == "W3")
r = teacher.post(f"/api/sessions/{sid}/tv1/manual", json={"scenario": "WATER", "level": 3, "cueId": "manual-priority-1"})
check(fails, "043 手动重复请求幂等", not r.get_json()["created"]
      and len(db.query("SELECT * FROM tv1_broadcast_queue WHERE cue_id='manual-priority-1'")) == 1)
r = teacher.post(f"/api/sessions/{sid}/tv1/stop", json={"reason": "switch to priority news"})
check(fails, "043 停止后无两条同时 playing", r.get_json()["ok"]
      and db.query("SELECT COUNT(*) n FROM tv1_broadcast_queue WHERE session_id=? AND status='playing'", (sid,), one=True)["n"] == 1)

# Rogue 实际改变状态，但教师紧急清除后不能越过锁。
teacher.post(f"/api/sessions/{sid}/authority/events", json={
    "scenario": "POWER", "action": "RELEASE_OVERRIDE",
    "metadata": {"reason": "allow supervised Rogue control"}})
r = rogue.post(f"/api/sessions/{sid}/authority/events", json={
    "scenario": "POWER", "action": "SET_LEVEL", "level": 1, "metadata": {"reason": "CT036 rogue control"}})
check(fails, "036 Rogue 合法降级的真实闭环", r.status_code == 200 and r.get_json()["accepted"])
r = teacher.post(f"/api/sessions/{sid}/authority/events", json={
    "scenario": "POWER", "action": "CLEAR", "level": 0, "metadata": {"reason": "physical safety"}})
check(fails, "029 教师紧急清除并持续锁定", r.get_json()["accepted"]
      and r.get_json()["snapshot"]["scenarios"]["POWER"]["override"] == "lock")
r = rogue.post(f"/api/sessions/{sid}/authority/events", json={
    "scenario": "POWER", "action": "SET_LEVEL", "level": 5, "metadata": {"reason": "must not override"}})
check(fails, "036 Rogue 升级被教师锁拒绝", r.status_code == 409 and not r.get_json()["accepted"]
      and authority.snapshot(sid)["scenarios"]["POWER"]["level"] == 0
      and r.get_json()["snapshot"]["scenarios"]["POWER"]["overrideDetail"]["level"] == 0)
r = red.post(f"/api/sessions/{sid}/authority/events", json={})
check(fails, "029 学生没有事故覆盖权限", r.status_code == 403)
r = teacher.post(f"/api/sessions/{sid}/authority/events", json={
    "scenario": "POWER", "action": "SET_LEVEL", "level": 3, "metadata": {}})
check(fails, "029 覆盖必须填写原因", r.status_code == 400)
r = teacher.post(f"/api/sessions/{sid}/authority/events", json={
    "scenario": "POWER", "action": "RELEASE_OVERRIDE", "metadata": {"reason": "area safe"}})
check(fails, "054 释放保持安全等级且不复活攻击", r.get_json()["accepted"]
      and r.get_json()["snapshot"]["scenarios"]["POWER"]["level"] == 0)

# UI 和恢复诊断是实际可见入口，不是仅 API 文档。
r = teacher.get(f"/teacher/operations?session_id={sid}")
html = r.get_data(as_text=True)
for label, token in (("事故控制", 'id="authority-control-form"'), ("教师锁", "RELEASE_OVERRIDE"),
                     ("TV1 队列", 'id="tv1-play"'), ("停止", 'id="tv1-stop"'),
                     ("重播", 'id="tv1-replay"'), ("恢复诊断", 'id="sync-retry"'),
                     ("点位映射", "P5 — P5.mp4")):
    check(fails, f"UI {label}", token in html)
check(fails, "045 现场未验收边界明确", "on-site AR acceptance" in html and "physical iPad testing" in html)
shared_js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
check(fails, "045 共享 CMS 绑定必须可供页面脚本使用", "window.CMS = CMS;" in shared_js
      and "window.CMS.sessionId = teachingSessionId;" in html)
r = teacher.get(f"/api/sessions/{sid}/sync")
sync = r.get_json()
check(fails, "051 新会话同步状态接口 200", r.status_code == 200 and sync.get("ok"))
# 明确切换本用例支持的设备直接拉取方式，不依赖开发环境持久配置。
tlr_adapter.reset_test_delivery()
sync = teacher.get(f"/api/sessions/{sid}/sync").get_json()
check(fails, "051 direct_poll 不伪报网关故障", sync.get("health", {}).get("gatewayReachable") is True)

print(f"\n[58] CMS-029/036/042/043/045 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
