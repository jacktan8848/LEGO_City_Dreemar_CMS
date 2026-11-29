# -*- coding: utf-8 -*-
"""57 — CMS-069/070/071 + 051/052 授权输入、回放与恢复对账。"""
import hashlib
import hmac
import json
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import incident_authority as authority
import tlr_adapter

app, db = bootstrap()
clients = make_clients(app)
admin, teacher, red = clients["admin"], clients["teacher"], clients["red"]
fails = []

sid = teacher.post("/api/sessions", json={"name": "Adapter recovery"}).get_json()["session_id"]
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
secret = "isolated-test-only-secret"
admin.post("/api/admin/config", json={"key": "tlr_shared_secret", "value": secret, "is_secret": True})
admin.post("/api/admin/config", json={"key": "unity_viewer_token", "value": "viewer-test-only", "is_secret": True})
admin.post("/api/admin/config", json={"key": "tlr_input_mode", "value": "mock", "is_secret": False})
db.set_config("unity_sync_mode", "direct_poll", is_secret=False)


def signed_event(event_id, level):
    body = json.dumps({
        "type": "POWER_STATION_ATTACK", "eventId": event_id, "sessionId": sid,
        "severity": {1: "LOW", 2: "MEDIUM", 3: "HIGH", 4: "CRITICAL"}[level],
        "ts": authority.iso_utc(authority.utc_now()),
    }, separators=(",", ":")).encode("utf-8")
    return body, {
        "Content-Type": "application/json",
        "X-CMS-Timestamp": authority.iso_utc(authority.utc_now()),
        "X-CMS-Signature": "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest(),
    }


body, headers = signed_event("mock-001", 2)
check(fails, "069 无签名输入拒绝", app.test_client().post("/api/adapters/tlr/events", data=body,
                                                        content_type="application/json").status_code == 403)
bad_headers = dict(headers, **{"X-CMS-Signature": "sha256=" + "0" * 64})
check(fails, "069 错签名拒绝", app.test_client().post("/api/adapters/tlr/events", data=body,
                                                    headers=bad_headers).status_code == 403)
r = app.test_client().post("/api/adapters/tlr/events", data=body, headers=headers)
check(fails, "069 合法 HMAC mock 输入映射为场景 Level", r.status_code == 200
      and r.get_json()["accepted"] and r.get_json()["snapshot"]["scenarios"]["POWER"]["level"] == 2)
r = app.test_client().post("/api/adapters/tlr/events", data=body, headers=headers)
check(fails, "069 同签名请求重放幂等", r.status_code == 200 and r.get_json()["duplicate"])
check(fails, "071 配置矩阵无生产密钥", secret not in teacher.get("/api/adapters/tlr/configuration").get_data(as_text=True))
check(fails, "071 学生不能读取配置矩阵", red.get("/api/adapters/tlr/configuration").status_code == 403)

# 教师模拟器可降级/清除，学生不可写入。
r = red.post(f"/api/sessions/{sid}/simulator/events", json={})
check(fails, "070 学生模拟输入拒绝", r.status_code == 403)
r = teacher.post(f"/api/sessions/{sid}/simulator/events", json={
    "eventId": "manual-mock-001", "scenario": "WATER", "action": "SET_LEVEL", "level": 5,
    "eventTime": authority.iso_utc(authority.utc_now())})
check(fails, "070 教师模拟触发完整累积矩阵", r.status_code == 200
      and r.get_json()["snapshot"]["scenarios"]["WATER"]["localIntensities"] == [5, 4, 3, 2, 1])
r = teacher.get(f"/api/sessions/{sid}/simulator/replay")
check(fails, "070 回放含接收顺序与来源结果", r.status_code == 200
      and len(r.get_json()["results"]) == 2
      and all("receivedOrder" in row and "origin" in row for row in r.get_json()["results"]))

# Unity 必须鉴权，拉取不会生成新事件，也不能伪报特效已显示。
check(fails, "071 Unity 快照禁止匿名访问", app.test_client().get(f"/api/unity/sessions/{sid}/snapshot").status_code == 403)
viewer = {"X-CMS-Viewer-Token": "viewer-test-only"}
receipt_count = len(authority.replay_results(sid))
r = app.test_client().get(f"/api/unity/sessions/{sid}/snapshot", headers=viewer)
snap = r.get_json()
check(fails, "071 Unity 获取完整独立双场景", r.status_code == 200
      and snap["scenarios"]["POWER"]["level"] == 2 and snap["scenarios"]["WATER"]["level"] == 5)
check(fails, "051 重连不重复执行攻击", len(authority.replay_results(sid)) == receipt_count)
r = app.test_client().post(f"/api/unity/sessions/{sid}/snapshot", headers=viewer, json={
    "deviceId": "ipad-test-a", "epoch": snap["epoch"],
    "clientVersions": {name: state["version"] for name, state in snap["scenarios"].items()}})
check(fails, "051 设备版本确认完成出箱", r.status_code == 200
      and set(r.get_json()["acknowledged"]) == {"POWER", "WATER"}
      and not r.get_json()["presentationConfirmed"])
check(fails, "052 对账后当前版本无待发送项", tlr_adapter.pending_count(sid) == 0)

# 网关不可用时保留待发项，恢复后只送最新场景版本。
r = teacher.post(f"/api/sessions/{sid}/simulator/events", json={
    "eventId": "manual-mock-002", "scenario": "POWER", "action": "SET_LEVEL", "level": 4,
    "eventTime": authority.iso_utc(authority.utc_now())})
db.set_config("unity_sync_mode", "legacy_http", is_secret=False)
with patch("gateway_client.fire_power_attack", return_value=False):
    results = tlr_adapter.retry_pending()
check(fails, "052 网关断线保存待发状态", any(not row["delivered"] for row in results)
      and tlr_adapter.pending_count(sid) >= 1)
with patch("gateway_client.fire_power_attack", return_value=True) as send:
    results = tlr_adapter.retry_pending()
check(fails, "052 恢复只发送当前待发送版本", send.call_count == 1
      and all(row["delivered"] for row in results) and tlr_adapter.pending_count(sid) == 0)

print(f"\n[57] CMS-069/070/071/051/052 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
