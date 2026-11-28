# -*- coding: utf-8 -*-
"""48 — CMS-066 并发稳定：5 红 5 蓝学生 + 3 教职工并发操作，数据一致无错乱。"""
import sys
import threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
teacher = clients["teacher"]
fails = []

sid = teacher.post("/api/sessions",
                   json={"name": "Concurrency", "tools_per_team": 11}
                   ).get_json()["session_id"]

# 5 红 5 蓝学生账号
students = []
for i in range(5):
    for team in ("red", "blue"):
        uname = f"{team}c{i}"
        db.create_user(uname, "demo1234", f"{team}_team", uname)
        uid = db.get_user_by_username(uname)["id"]
        db.assign_participant(sid, uid, team)
        students.append((uname, uid, team))
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
check(fails, "066 10 名学生分配完成", len(db.list_participants(sid)) == 10)

errors = []
action_count = [0]
lock = threading.Lock()


def student_worker(uname, team):
    """每名学生用独立 client 登录并发动作（冷却动作容错不计为错误）。"""
    try:
        c = app.test_client()
        c.post("/login", data={"username": uname, "password": "demo1234"})
        if team == "red":
            # 不同学生用不同攻击动作，规避同动作冷却
            actions = ["network_breach", "disrupt_comms", "system_overload",
                       "data_extraction", "escalate_privileges"]
            act = actions[int(uname[-1])]
            r = c.post("/api/attack", json={"action": act, "session_id": sid})
        else:
            actions = ["strengthen_firewall", "monitor_traffic", "lock_down_access",
                       "increase_security", "protect_assets"]
            act = actions[int(uname[-1])]
            r = c.post("/api/defence", json={"action": act, "session_id": sid})
        body = r.get_json() or {}
        if r.status_code == 200 and body.get("ok"):
            with lock:
                action_count[0] += 1
        # 冷却/限制类拒绝属正常玩法，非并发错误
    except Exception as e:  # 真正的异常才算并发缺陷
        with lock:
            errors.append(f"{uname}: {e}")


threads = [threading.Thread(target=student_worker, args=(u, t)) for u, _id, t in students]
for th in threads:
    th.start()
for th in threads:
    th.join(timeout=30)

check(fails, "066 10 学生并发无异常", len(errors) == 0)
check(fails, "066 并发动作有成功落库", action_count[0] >= 1)

# 3 教职工并发查询监督/总览/历史（读一致性，不报错）
staff_errors = []


def staff_worker(client_key):
    try:
        c = clients[client_key]
        for path in (f"/api/sessions/{sid}/oversight",
                     f"/api/sessions/{sid}/battle_overview",
                     f"/api/sessions/{sid}/chat_history"):
            r = c.get(path)
            if r.status_code != 200:
                staff_errors.append(f"{client_key}{path}={r.status_code}")
    except Exception as e:
        staff_errors.append(f"{client_key}: {e}")


staff_threads = [threading.Thread(target=staff_worker, args=(k,))
                 for k in ("teacher", "admin", "rogue")]
for th in staff_threads:
    th.start()
for th in staff_threads:
    th.join(timeout=30)
check(fails, "066 3 教职工并发读一致无错误", len(staff_errors) == 0)

# 数据一致性：事件/分数为整数，监督名单覆盖 10 人
roster = teacher.get(f"/api/sessions/{sid}/oversight").get_json()["roster"]
check(fails, "066 并发后监督名单仍完整(10人)", len(roster) == 10)
state = db.get_state(sid)
check(fails, "066 并发后分数为有效整数",
      isinstance(state["red_score"], int) and isinstance(state["blue_score"], int))
check(fails, "066 审计链在并发后仍完整",
      db.verify_audit_chain()[0] is True)

print(f"\n[48] CMS-066 FAILURES: {len(fails)} {fails} | 成功动作 {action_count[0]}")
sys.exit(1 if fails else 0)
