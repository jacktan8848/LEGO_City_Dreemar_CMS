# -*- coding: utf-8 -*-
"""54 — 13 个已认证角色并发混合写入/读取，验证 SQLite 原子性与计分账本。"""
import sys
import tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, check

app, db = bootstrap()
app.config["TESTING"] = True
accounts = {"teacher": ("t54", "pass54word", "teacher"),
            "rogue": ("r54", "pass54word", "rogue_admin")}
for key, (name, password, role) in accounts.items():
    if not db.get_user_by_username(name):
        db.create_user(name, password, role, name)
teacher = app.test_client()
teacher.post("/login", data={"username": "t54", "password": "pass54word"})
rogue = app.test_client()
rogue.post("/login", data={"username": "r54", "password": "pass54word"})
admin = app.test_client()
admin.post("/login", data={"username": "admin", "password": "dreemar2026"})
sid = teacher.post("/api/sessions", json={"name": "13 Concurrent Writes"}).get_json()["session_id"]
requests = []
for color in ("red", "blue"):
    for i in range(1, 6):
        name = f"54_{color}_{i}"
        db.create_user(name, "pass54word", f"{color}_team", name)
        db.assign_participant(sid, db.get_user_by_username(name)["id"], color)
        client = app.test_client()
        client.post("/login", data={"username": name, "password": "pass54word"})
        actions = ["power_attack", "water_attack", "network_breach", "disrupt_comms", "data_extraction"] if color == "red" else ["strengthen_firewall", "isolate_system", "lock_down_access", "increase_security", "monitor_traffic"]
        requests.append((f"{color} {i}", client.post, f"/api/{'attack' if color == 'red' else 'defence'}",
                         {"session_id": sid, "action": actions[i - 1]}))
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
requests.extend([
    ("teacher", teacher.post, "/api/hint", {"session_id": sid, "team": "red", "message": "并发提示"}),
    ("rogue", rogue.post, "/api/rogue/severity", {"session_id": sid, "direction": "up"}),
    ("admin", admin.post, "/api/announce",
     {"text": "13 用户并发读写演练", "severity": "LOW", "session_id": sid}),
])
fails = []
with patch("gateway_client._request", return_value=True):
    with ThreadPoolExecutor(max_workers=13) as executor:
        futures = [executor.submit(call, path, json=payload) for _, call, path, payload in requests]
        responses = [future.result(timeout=30) for future in futures]
    codes = [(request[0], response.status_code, response.get_json()) for request, response in zip(requests, responses)]
    check(fails, "13 个已认证身份请求全部成功且 ok=True", all(200 <= code[1] < 300 and code[2].get("ok") for code in codes))
    if fails:
        print("Responses:", codes)
    rows = db.list_events(sid)
    action_events = [r for r in rows if r["event_type"] in ("attack", "defence")]
    check(fails, "10 个并发攻防事件无丢失", len(action_events) == 10)
    ledger = db.list_score_ledger(sid)
    check(fails, "10 个攻防计分账本完整且权威唯一",
          len([r for r in ledger if r["event_id"] in {e["id"] for e in action_events}]) == 10)
    check(fails, "并发攻防均为数据库持久化事件", all(r["id"] for r in action_events))
    state = db.get_state(sid)
    check(fails, "两阵营分数变化均实际持久化", (state["red_score"], state["blue_score"]) != (50, 50))
    check(fails, "教师启动会话写入成功", db.get_session(sid)["status"] == "active")
    check(fails, "管理员公告写入成功", len([r for r in rows if r["event_type"] == "announcement"]) == 1)
    check(fails, "并发写入后审计链仍有效", db.verify_audit_chain()[0])
    import scoring_service
    check(fails, "账本可重复确定性复算", scoring_service.audit_score_consistency(sid)["consistent"])
    with ThreadPoolExecutor(max_workers=13) as executor:
        clients = [teacher, rogue, admin] + [r[1].__self__ for r in requests[:10]]
        futures = [executor.submit(c.get, f"/api/state/{sid}") for c in clients]
        reads = [f.result(timeout=20) for f in futures]
    check(fails, "13 客户端并发读取一致且均成功",
          all(r.status_code == 200 and r.get_json()["state"]["session_id"] == sid for r in reads))
print(f"\n[54] 13-user mixed writes FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
