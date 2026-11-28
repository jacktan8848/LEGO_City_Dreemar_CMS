# -*- coding: utf-8 -*-
"""35 — CMS-040 全局公告倒计时预警：阈值触发一次、非阈值不触发、reset 后可重触发。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
teacher, red = clients["teacher"], clients["red"]
fails = []

sid = teacher.post("/api/sessions",
                   json={"name": "Countdown", "time_limit_minutes": 10}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
db.assign_participant(sid, red_id, "red")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
sess = db.get_session(sid)

sio_red = appmod.socketio.test_client(app, flask_test_client=red)
sio_red.emit("join", {"session_id": sid})
sio_red.get_received()

def announcements():
    return [m["args"][0]["text"] for m in sio_red.get_received()
            if m["name"] == "announcement"]

def warn_events():
    return [e for e in db.list_events(sid)
            if e["action"] == "countdown_warning"]

# ── 阈值（默认 60s）：remaining=120 不触发 ────────────────────────
fired = appmod.evaluate_countdown_warning(sess, 120)
check(fails, "040 高于阈值不预警", fired is False and not warn_events())

# ── 进入阈值（remaining=59）触发一次 ─────────────────────────────
fired = appmod.evaluate_countdown_warning(sess, 59)
check(fails, "040 进入阈值触发预警", fired is True)
check(fails, "040 预警落 countdown_warning 事件", len(warn_events()) == 1)
texts = announcements()
check(fails, "040 预警推送到全局(含剩余秒数)",
      any("59 seconds" in t for t in texts))

# ── 同会话再次进入阈值不再重复（单次性）──────────────────────────
fired2 = appmod.evaluate_countdown_warning(sess, 30)
check(fails, "040 二次进入阈值不重复预警", fired2 is False)
check(fails, "040 事件仍只有 1 条", len(warn_events()) == 1)
announcements()  # 清空

# ── remaining=0 不触发预警（由到期规则接管）──────────────────────
check(fails, "040 remaining=0 不触发倒计时预警",
      appmod.evaluate_countdown_warning(sess, 0) is False)

# ── 阈值可配置：改为 100 后 reset 清除标记，重新触发 ─────────────
db.set_config("countdown_warning_seconds", 100, updated_by=red_id)
teacher.post(f"/api/sessions/{sid}/reset")  # reset 清除 _countdown_warned
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
sess = db.get_session(sid)
fired3 = appmod.evaluate_countdown_warning(sess, 90)
check(fails, "040 reset+自定义阈值后可重新预警", fired3 is True)
check(fails, "040 重新预警产生新事件", len(warn_events()) == 2)

sio_red.disconnect()
print(f"\n[35] CMS-040 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
