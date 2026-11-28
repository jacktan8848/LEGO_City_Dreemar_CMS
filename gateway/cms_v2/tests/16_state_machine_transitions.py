# -*- coding: utf-8 -*-
"""16 — CMS-008 状态机转移白名单/非法转换 409 + CMS-012 过期规则 + CMS-013 复位。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import session_state as sm

app, db = bootstrap()
clients = make_clients(app)
teacher = clients["teacher"]
fails = []

# ── 纯函数层：合法/非法转移表 ──────────────────────────────────────
check(fails, "008 waiting->active 合法", sm.can_transition("waiting", "active"))
check(fails, "008 active->paused 合法", sm.can_transition("active", "paused"))
check(fails, "008 paused->active 合法", sm.can_transition("paused", "active"))
check(fails, "008 active->ended 合法", sm.can_transition("active", "ended"))
check(fails, "008 waiting->paused 非法", not sm.can_transition("waiting", "paused"))
check(fails, "008 ended->active 非法（终态）", not sm.can_transition("ended", "active"))
check(fails, "008 waiting->ended 非法", not sm.can_transition("waiting", "ended"))
try:
    sm.assert_transition("ended", "active"); check(fails, "008 非法转移抛异常", False)
except sm.IllegalTransition:
    check(fails, "008 非法转移抛异常", True)
# 幂等：同状态不报错
sm.assert_transition("active", "active"); check(fails, "008 同状态幂等无异常", True)

# ── HTTP 层：创建会话并走完整状态机 ────────────────────────────────
sid = teacher.post("/api/sessions", json={"name": "SM"}).get_json()["session_id"]
check(fails, "008 初始 waiting", db.get_session(sid)["status"] == "waiting")

# waiting 直接暂停 -> 409
r = teacher.post(f"/api/sessions/{sid}/status", json={"status": "paused"})
check(fails, "008 waiting->paused 返回 409", r.status_code == 409)
check(fails, "008 非法转移写 denied 审计",
      any(a["action"] == "session_transition_denied" and a["result"] == "denied"
          for a in db.list_audit(500)))
check(fails, "008 被拒后状态仍 waiting", db.get_session(sid)["status"] == "waiting")

# 合法路径 waiting -> active -> paused -> active -> ended
for to in ("active", "paused", "active", "ended"):
    r = teacher.post(f"/api/sessions/{sid}/status", json={"status": to})
    check(fails, f"008 合法转移 ->{to} 200", r.status_code == 200)
check(fails, "008 终态 ended", db.get_session(sid)["status"] == "ended")
# ended 再 active -> 409
r = teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
check(fails, "008 ended->active 返回 409", r.status_code == 409)

# ── CMS-013 显式复位：ended -> waiting，清运行态但保留审计/历史 ────
sid2 = teacher.post("/api/sessions", json={"name": "ResetMe", "time_limit_minutes": 10}).get_json()["session_id"]
teacher.post(f"/api/sessions/{sid2}/status", json={"status": "active"})
db.adjust_scores(sid2, red_delta=30, blue_delta=20)
db.log_event(sid2, None, "attack", "power_attack")
r = teacher.post(f"/api/sessions/{sid2}/reset")
check(fails, "013 复位 200", r.status_code == 200 and r.get_json()["status"] == "waiting")
st = db.get_state(sid2)
check(fails, "013 复位后分数归零", st["red_score"] == 0 and st["blue_score"] == 0)
check(fails, "013 复位后水电安全", st["power_status"] == "secure" and st["water_status"] == "secure")
check(fails, "013 复位后倒计时清空", db.get_session(sid2)["time_remaining_seconds"] is None)
# 历史事件保留（reset 本身也记一条），审计保留
check(fails, "013 历史事件保留", db.count_events(sid2) >= 1)
check(fails, "013 复位写审计", any(a["action"] == "session_reset" for a in db.list_audit(500)))

# ── CMS-012 过期规则纯函数 ─────────────────────────────────────────
def fake_sess(rule, remaining=0):
    return {"expiry_rule": rule, "time_limit_minutes": 5, "time_remaining_seconds": remaining}
end = sm.apply_expiry_rule(fake_sess("end"))
freeze = sm.apply_expiry_rule(fake_sess("freeze"))
cont = sm.apply_expiry_rule(fake_sess("continue"))
check(fails, "012 end 规则到期结束", end["action"] == "end" and end["target_status"] == "ended")
check(fails, "012 freeze 规则到期暂停", freeze["action"] == "pause" and freeze["target_status"] == "paused")
check(fails, "012 continue 规则保持 active", cont["action"] == "hold" and cont["target_status"] == "active")
grace = sm.apply_expiry_rule(fake_sess("freeze"), grant_extension=True)
check(fails, "012 freeze 宽限延长", grace["action"] == "extend" and grace["remaining_seconds"] == 300)
check(fails, "012 未到期判断", sm.expiry_due(fake_sess("end", remaining=120)) is False)
check(fails, "012 到期判断", sm.expiry_due(fake_sess("end", remaining=0)) is True)

print(f"\n[16] CMS-008/012/013 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
