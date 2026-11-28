# -*- coding: utf-8 -*-
"""53 — CMS-066/CT20：真实 HTTP 服务、13 个隔离浏览器身份与 Socket.IO 演练。

运行：CMS_PORT=5053 py -3.11 tests/browser_rehearsal_53.py
脚本在独立临时数据库启动实际监听端口，绝不连接或改写开发 cms.db。
每个身份有独立 requests.Session 和 Socket.IO 客户端，不使用 Flask test_client
冒充并发浏览器；CT15 的实时分数/公告/聊天同步也在此处同步验证。

退出码 0 仅表示本机 5红+5蓝+教师+Rogue+Admin 的模拟课堂通过。学校现场、
实体 iPad 与完整 WCAG 人工审核仍需单独留证，不会被本测试代替。
"""
import argparse
import json
import os
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import requests
import socketio

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0, str(BASE))
import database as db
import app as appmod


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=5053)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    temp = Path(tempfile.mkdtemp(prefix="cms_ct20_"))
    db.DB_PATH = temp / "cms.db"
    db.init_db()
    app = appmod.app
    app.config["TESTING"] = True
    # 本演练验证业务而非真实外部网关，使用清晰标记的本地模拟响应。
    from unittest.mock import patch
    gateway_patch = patch("gateway_client._request", return_value=True)
    gateway_patch.start()
    thread = threading.Thread(
        target=appmod.socketio.run,
        kwargs={"app": app, "host": "127.0.0.1", "port": args.port, "debug": False,
                "use_reloader": False, "log_output": False, "allow_unsafe_werkzeug": True},
        daemon=True,
    )
    thread.start()
    base = f"http://127.0.0.1:{args.port}"
    deadline = time.time() + 20
    while True:
        try:
            if requests.get(base + "/login", timeout=1).status_code == 200:
                break
        except requests.RequestException:
            pass
        if time.time() > deadline or not thread.is_alive():
            raise RuntimeError("real CMS test server did not start")
        time.sleep(0.1)

    import subprocess
    result = {
        "schema": 1, "mode": "local real HTTP/Socket.IO simulated classroom",
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=BASE, text=True).strip(),
        "test_ids": ["CT20", "CT15"], "db_path": str(temp / "cms.db"),
        "started_at": datetime.now(timezone.utc).isoformat(), "failures": [],
    }
    try:
        identities = [("admin", "dreemar2026", "admin")]
        for team in ("red", "blue"):
            for index in range(1, 6):
                name = f"ct20_{team}_{index}"
                db.create_user(name, "ct20-local-only", f"{team}_team", name)
                identities.append((name, "ct20-local-only", team))
        for name, role in (("ct20_teacher", "teacher"), ("ct20_rogue", "rogue_admin")):
            db.create_user(name, "ct20-local-only", role, name)
            identities.append((name, "ct20-local-only", "staff"))

        sessions = {}
        sockets = {}
        socket_events = {}
        lock = threading.Lock()
        barrier = threading.Barrier(len(identities))

        def sign_on(username, password, team):
            http = requests.Session()
            response = http.post(base + "/login", data={"username": username, "password": password}, timeout=10)
            assert response.status_code == 200 and "/login" not in response.url, (username, response.url)
            sio = socketio.Client(reconnection=True, request_timeout=10, http_session=http)
            events = []
            sio.on("*", lambda event, *payload: events.append({"event": event, "data": payload,
                                                                "time": time.monotonic()}))
            sio.connect(base, transports=["polling"], wait_timeout=10)
            with lock:
                sessions[username] = http
                sockets[username] = sio
                socket_events[username] = events
            barrier.wait(timeout=30)
            return username, team

        with ThreadPoolExecutor(max_workers=len(identities)) as pool:
            list(pool.map(lambda args: sign_on(*args), identities))

        teacher = sessions["ct20_teacher"]
        response = teacher.post(base + "/api/sessions", json={
            "name": "CT20 real browser identity rehearsal", "tools_per_team": 11,
            "time_limit_minutes": 30,
        }, timeout=10)
        sid = response.json()["session_id"]
        result["session_id"] = sid
        for team in ("red", "blue"):
            for index in range(1, 6):
                name = f"ct20_{team}_{index}"
                uid = db.get_user_by_username(name)["id"]
                teacher.post(base + f"/api/sessions/{sid}/assign", json={"user_id": uid, "team": team}, timeout=10)
        teacher.post(base + f"/api/sessions/{sid}/status", json={"status": "active"}, timeout=10)

        def connect_session(item):
            username, sio = item
            sio.emit("join", {"session_id": sid})
            return username

        with ThreadPoolExecutor(max_workers=13) as pool:
            list(pool.map(connect_session, sockets.items()))
        time.sleep(1)

        result["identity_counts"] = {"students": 10, "teacher": 1, "rogue_admin": 1, "dreemar_admin": 1}
        result["synchronisation"] = {}
        deadline = time.time() + 10
        while time.time() < deadline:
            roster = teacher.get(base + f"/api/sessions/{sid}/oversight", timeout=10).json()["roster"]
            if sum(1 for row in roster if row["online"]) == 10:
                break
            time.sleep(0.1)
        result["synchronisation"]["ten_online"] = sum(1 for row in roster if row["online"]) == 10

        red_actions = ["power_attack", "network_breach", "system_overload", "traffic_attack", "data_extraction"]
        blue_actions = ["strengthen_firewall", "monitor_traffic", "lock_down_access", "increase_security", "protect_assets"]

        def student_action(index_team):
            index, team = index_team
            username = f"ct20_{team}_{index}"
            http = sessions[username]
            for _round in range(args.rounds):
                if team == "red":
                    path = "/api/attack"; action = red_actions[index - 1]
                else:
                    path = "/api/defence"; action = blue_actions[index - 1]
                response = http.post(base + path, json={"action": action, "session_id": sid}, timeout=10)
                body = response.json()
                if response.status_code == 200 and not body.get("ok") and "cooldown" in body.get("error", ""):
                    wait = int("".join(c for c in body["error"] if c.isdigit()) or "10")
                    time.sleep(wait + 0.2)
                    response = http.post(base + path, json={"action": action, "session_id": sid}, timeout=10)
                    body = response.json()
                assert response.status_code == 200 and body["ok"], (username, body)
                channel = team
                sockets[username].emit("chat_message", {
                    "session_id": sid, "channel": channel,
                    "message": f"{username} completed training action",
                })
            return username

        started = time.monotonic()
        with ThreadPoolExecutor(max_workers=10) as pool:
            list(pool.map(student_action, [(i, team) for team in ("red", "blue") for i in range(1, 6)]))
        result["synchronisation"]["ten_student_actions_seconds"] = round(time.monotonic() - started, 3)

        def staff_check(role):
            username = {"teacher": "ct20_teacher", "rogue_admin": "ct20_rogue", "admin": "admin"}[role]
            paths = [f"/api/sessions/{sid}/oversight", f"/api/sessions/{sid}/battle_overview",
                     f"/api/sessions/{sid}/chat_history"]
            for path in paths:
                response = sessions[username].get(base + path, timeout=10)
                assert response.status_code == 200 and response.json()["ok"], (username, path, response.status_code)
            return role

        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(staff_check, ["teacher", "rogue_admin", "admin"]))
        result["synchronisation"]["three_staff_concurrent_queries"] = True

        marker = f"CT20-{time.time_ns()}"
        response = teacher.post(base + "/api/hint", json={
            "session_id": sid, "team": "red", "message": marker,
        }, timeout=10)
        assert response.json()["ok"]
        state = teacher.get(base + f"/api/state/{sid}", timeout=10).json()["state"]
        deadline = time.time() + 10
        while time.time() < deadline:
            all_red_chat = all(any(e["event"] == "chat_message" and any(marker in str(p) for p in e["data"])
                                   for e in socket_events[f"ct20_red_{i}"]) for i in range(1, 6))
            all_scores = all(any(e["event"] == "score_update" and e["data"] and
                                 e["data"][0].get("red_score") == state["red_score"]
                                 for e in socket_events[f"ct20_{team}_{i}"])
                             for team in ("red", "blue") for i in range(1, 6))
            if all_red_chat and all_scores:
                break
            time.sleep(0.1)
        result["synchronisation"]["realtime_red_private_hint"] = all_red_chat
        result["synchronisation"]["no_blue_private_hint"] = all(
            not any(marker in str(e) for e in socket_events[f"ct20_blue_{i}"]) for i in range(1, 6))
        result["synchronisation"]["all_students_received_score_without_reload"] = all_scores

        # 重连验证身份与 Socket.IO 状态恢复；不重复 POST 攻击。
        sockets["ct20_red_1"].disconnect()
        time.sleep(1.5)
        # 以相同登录 Cookie 创建新的浏览器传输，验证恢复而非重放攻击。
        old_events = socket_events["ct20_red_1"]
        reconnected = socketio.Client(reconnection=True, request_timeout=10,
                                      http_session=sessions["ct20_red_1"])
        reconnected.on("*", lambda event, *payload: old_events.append(
            {"event": event, "data": payload, "time": time.monotonic()}))
        reconnected.connect(base, transports=["polling"], wait_timeout=15)
        sockets["ct20_red_1"] = reconnected
        reconnected.emit("join", {"session_id": sid})
        after = sessions["ct20_red_1"].get(base + f"/api/state/{sid}", timeout=10).json()["state"]
        result["synchronisation"]["reconnect_state_matches"] = after == state

        result["roster_count"] = len(teacher.get(base + f"/api/sessions/{sid}/oversight", timeout=10).json()["roster"])
        result["audit_chain_valid"] = db.verify_audit_chain()[0]
        result["event_count"] = len(db.list_events(sid))
        result["pass"] = (result["synchronisation"].get("ten_online")
                          and result["synchronisation"].get("three_staff_concurrent_queries")
                          and all(v for k, v in result["synchronisation"].items()
                                  if isinstance(v, bool))
                          and result["roster_count"] == 10 and result["audit_chain_valid"])
    except Exception as exc:
        result["pass"] = False
        result["failures"].append(f"{type(exc).__name__}: {exc}")
    finally:
        result["ended_at"] = datetime.now(timezone.utc).isoformat()
        for sio in sockets.values():
            try:
                sio.disconnect()
            except Exception:
                pass
        gateway_patch.stop()
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(output + "\n", encoding="utf-8")
    print(output)
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(run())
