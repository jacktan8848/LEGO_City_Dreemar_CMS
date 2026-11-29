# -*- coding: utf-8 -*-
"""CMS-069/071：授权 TLR 输入映射、配置矩阵与 Unity 持久同步。

真实主题、schema、凭证尚未由 TLR/校园 IT 提供；本模块只声明协议等价的
本地模拟路径。不得向现有 gateway/tlr_gateway.py 增加路由或修改其事件。
Unity 直连 CMS 快照端点，旧 SampleScene 的四类事件保持兼容且不被重写。
"""
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone

import requests

import database as db
import incident_authority as authority

INPUT_MODES = ("disabled", "mock", "live")
DELIVERY_MODES = ("legacy_http", "direct_poll")
# 现场需书面确认；配置只存非密主题名，不含 broker 密码或生产 token。
TOPIC_MATRIX = {
    "tlr.scenario.state": {"direction": "inbound", "mode": "mock", "schema": "cms.canonical-event.v1"},
    "cms.scenario.snapshot": {"direction": "outbound", "mode": "mock", "schema": "cms.authoritative-snapshot.v1"},
}
SITE_ACCESS_MATRIX = {
    "mock": {"source": "simulator", "requires_secret": True, "status": "local protocol-equivalent"},
    "live": {"source": "tlr", "requires_secret": True, "status": "blocked pending written TLR contract"},
}
SENSITIVE_METADATA_KEYS = {"password", "token", "secret", "authorization", "credential", "api_key", "apikey"}


def delivery_mode():
    import os
    configured = os.environ.get("CMS_UNITY_SYNC_MODE") or db.get_config("unity_sync_mode", "legacy_http")
    return configured if configured in DELIVERY_MODES else "legacy_http"


def input_mode():
    import os
    configured = os.environ.get("CMS_TLR_INPUT_MODE") or db.get_config("tlr_input_mode", "disabled")
    return configured if configured in INPUT_MODES else "disabled"


def redact(value):
    """公开错误/回执只保留必要元数据，不回显认证头或生产凭证。"""
    if isinstance(value, dict):
        return {key: ("[redacted]" if key.lower() in SENSITIVE_METADATA_KEYS else redact(item))
                for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def authorise_viewer(request):
    """Viewer token 可由配置或本机环境提供；禁用公开快照和弱默认值。"""
    import os
    configured = os.environ.get("CMS_UNITY_VIEWER_TOKEN") or db.get_config("unity_viewer_token")
    supplied = request.headers.get("X-CMS-Viewer-Token", "")
    return bool(configured and supplied and hmac.compare_digest(str(configured), str(supplied)))


def configuration_matrix():
    return {
        "inputMode": input_mode(), "deliveryMode": delivery_mode(),
        "topics": TOPIC_MATRIX, "siteAccess": SITE_ACCESS_MATRIX,
        "schema": {
            "required": ["eventId", "sessionId", "scenario", "action", "eventTime", "source"],
            "level": "integer 0-5; never inferred from severity text",
            "authentication": "HMAC-SHA256 over raw JSON body; X-CMS-Timestamp and X-CMS-Signature",
            "replayWindowSeconds": 300,
        },
        "liveStatus": "Not verified: authorised live topics/schema/credentials have not been supplied",
    }


def _authenticate_request(request):
    mode = input_mode()
    if mode == "disabled":
        raise authority.IncidentAuthorizationError("TLR input is disabled")
    secret = db.get_config("tlr_shared_secret")
    if not secret:
        raise authority.IncidentAuthorizationError("authorised adapter secret is not configured")
    timestamp = request.headers.get("X-CMS-Timestamp", "")
    signature = request.headers.get("X-CMS-Signature", "")
    try:
        sent_at = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if sent_at.tzinfo is None:
            raise ValueError("timezone required")
        age = abs((datetime.now(timezone.utc) - sent_at.astimezone(timezone.utc)).total_seconds())
        if age > 300:
            raise ValueError("timestamp expired")
    except (TypeError, ValueError) as exc:
        raise authority.IncidentAuthorizationError("valid X-CMS-Timestamp is required") from exc
    expected = "sha256=" + hmac.new(str(secret).encode("utf-8"), request.get_data(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise authority.IncidentAuthorizationError("invalid adapter signature")


def map_legacy_input(payload):
    """旧事件只作为显式 mock 适配；不假定它就是真实 TLR schema。"""
    if not isinstance(payload, dict):
        raise authority.IncidentValidationError("event payload must be an object")
    if "eventId" in payload and "action" in payload:
        return dict(payload)
    legacy_type = payload.get("type")
    scenario = {"POWER_STATION_ATTACK": "POWER", "WATER_ATTACK": "WATER"}.get(legacy_type)
    if legacy_type == "CLEAR_ALL":
        raise authority.IncidentValidationError("legacy CLEAR_ALL must be expanded to two scenario-scoped events")
    if not scenario:
        raise authority.IncidentValidationError("unsupported legacy scenario")
    severity = str(payload.get("severity", "")).upper()
    # 兼容仅用于已知 LOW..CRITICAL -> 1..4 的模拟映射，不冒充完整 Level。
    level = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}.get(severity)
    if level is None:
        raise authority.IncidentValidationError("legacy severity cannot provide a valid Level")
    return {
        "eventId": payload.get("eventId"), "sessionId": payload.get("sessionId"),
        "scenario": scenario, "action": "SET_LEVEL", "level": level,
        "eventTime": payload.get("ts") or payload.get("eventTime"),
        "source": payload.get("source", "simulator"),
        "metadata": {"legacySeverity": severity, "adapter": "legacy_mock"},
        "origin": "mock", "authenticated": True,
    }


def receive_http(request):
    """Flask 入口使用的鉴权、映射、记录和仲裁流程。"""
    _authenticate_request(request)
    try:
        payload = request.get_json(silent=False)
    except Exception as exc:
        raise authority.IncidentValidationError("request body must be valid JSON") from exc
    mapped = map_legacy_input(payload)
    mapped["source"] = "tlr" if input_mode() == "live" else "simulator"
    mapped["origin"] = "live" if input_mode() == "live" else "mock"
    mapped["authenticated"] = True
    if not isinstance(mapped.get("metadata"), dict):
        raise authority.IncidentValidationError("metadata must be an object")
    mapped["metadata"] = {**redact(mapped["metadata"]), "adapter": "cms_v2_authorised_input"}
    return authority.ingest(mapped)


def enqueue_snapshot(conn, snapshot, *, include_zero=False):
    """同事务保存待发状态；每个场景只保留最新未发送版本。"""
    outbox_ids = []
    for scenario, state in snapshot["scenarios"].items():
        if state["version"] == 0 and not include_zero:
            continue
        conn.execute(
            """UPDATE sync_outbox SET status='superseded'
               WHERE channel='unity' AND session_id=? AND scenario=? AND epoch=?
                 AND status IN ('pending','failed') AND authority_version<?""",
            (snapshot["sessionId"], scenario, snapshot["epoch"], state["version"]),
        )
        conn.execute(
            """INSERT OR IGNORE INTO sync_outbox
               (channel,session_id,scenario,epoch,authority_version,payload)
               VALUES ('unity',?,?,?,?,?)""",
            (snapshot["sessionId"], scenario, snapshot["epoch"], state["version"],
             json.dumps({key: value for key, value in snapshot.items() if key != "newsQueue"},
                        ensure_ascii=False, separators=(",", ":"))),
        )
        row = conn.execute(
            """SELECT id FROM sync_outbox WHERE channel='unity' AND session_id=?
               AND scenario=? AND epoch=? AND authority_version=?""",
            (snapshot["sessionId"], scenario, snapshot["epoch"], state["version"]),
        ).fetchone()
        outbox_ids.append(row["id"])
    return outbox_ids[0] if len(outbox_ids) == 1 else outbox_ids


def deliver_snapshot(snapshot):
    """同步只呈现当前状态；返回的 delivered=False 绝不能冒称 AR 已执行。"""
    rows = db.query(
        """SELECT * FROM sync_outbox WHERE channel='unity' AND session_id=?
           AND status='pending' ORDER BY id""", (snapshot["sessionId"],))
    results = []
    for row in rows:
        results.append(_send(row))
    return results


def _send(row):
    mode = delivery_mode()
    delivered = False
    error = None
    if mode == "direct_poll":
        # 只有 Unity 实际拉取并确认后才可结束出箱；CMS 发布不等于已送达。
        error = "AwaitingUnityPoll"
    else:
        import gateway_client as gw
        import json as jsonlib
        saved = jsonlib.loads(row["payload"])
        scenario = row["scenario"]
        level = saved["scenarios"][scenario]["level"]
        # 暂通过不变的四类旧事件兼容；canonical 快照由 DemoScene 直连获取。
        if level == 0:
            delivered = gw.fire_clear()
        elif scenario == "POWER":
            delivered = gw.fire_power_attack()
        else:
            delivered = gw.fire_water_attack()
        if not delivered:
            error = "LegacyGatewayUnavailable: direct authoritative snapshot remains pending"
    if delivered:
        db.execute(
            """UPDATE sync_outbox SET status='sent',attempt_count=attempt_count+1,
               last_error=NULL,sent_at=CURRENT_TIMESTAMP WHERE id=? AND status='pending'""", (row["id"],))
    else:
        db.execute(
            """UPDATE sync_outbox SET status='pending',attempt_count=attempt_count+1,
               last_error=? WHERE id=?""", (error, row["id"]))
        if mode != "direct_poll":
            db.record_system_error("unity_sync", "SnapshotPending", error, session_id=row["session_id"])
    return {"outboxId": row["id"], "scenario": row["scenario"], "delivered": delivered,
            "mode": mode, "presentationConfirmed": False, "error": error,
            "errorCode": None if delivered else ("AwaitingUnityPoll" if mode == "direct_poll"
                                                 else "LegacyGatewayUnavailable")}


def retry_pending(limit=20):
    rows = db.query(
        "SELECT * FROM sync_outbox WHERE channel='unity' AND status='pending' ORDER BY id LIMIT ?",
        (max(1, min(100, int(limit))),))
    return [_send(row) for row in rows]


def pending_count(session_id=None):
    if session_id is None:
        return db.query("SELECT COUNT(*) n FROM sync_outbox WHERE status='pending'", one=True)["n"]
    return db.query(
        "SELECT COUNT(*) n FROM sync_outbox WHERE status='pending' AND session_id=?", (session_id,), one=True)["n"]


def reset_test_delivery():
    """仅供隔离测试：切换直接快照，不访问生产网关。"""
    db.set_config("unity_sync_mode", "direct_poll", value_type="str", is_secret=False)


def acknowledge_poll(session_id, device_id, epoch, client_versions):
    """设备拉取当前快照后按场景确认版本；历史版本不会被当成最新送达。"""
    if not isinstance(device_id, str) or not 1 <= len(device_id.strip()) <= 96:
        raise authority.IncidentValidationError("deviceId must contain 1-96 characters")
    if not isinstance(client_versions, dict):
        raise authority.IncidentValidationError("clientVersions must be an object")
    current = authority.snapshot(session_id)
    if epoch != current["epoch"]:
        return {"ok": True, "acknowledged": False, "reason": "StaleEpoch",
                "snapshot": current, "presentationConfirmed": False}
    acknowledged = []
    for scenario, state in current["scenarios"].items():
        if client_versions.get(scenario) != state["version"]:
            continue
        row = db.query(
            """SELECT id FROM sync_outbox WHERE channel='unity' AND session_id=?
               AND scenario=? AND epoch=? AND authority_version=? AND status='pending'""",
            (session_id, scenario, epoch, state["version"]), one=True)
        if row:
            db.execute(
                """UPDATE sync_outbox SET status='sent',attempt_count=attempt_count+1,
                   last_error=NULL,sent_at=CURRENT_TIMESTAMP WHERE id=?""", (row["id"],))
            acknowledged.append(scenario)
    return {"ok": True, "acknowledged": acknowledged, "snapshot": current,
            "presentationConfirmed": False}


def outbox_status(session_id):
    return {"pendingSnapshots": pending_count(session_id),
            "items": [dict(row) for row in db.query(
                """SELECT id,scenario,epoch,authority_version AS authorityVersion,
                   status,attempt_count AS attemptCount,last_error AS lastError,
                   created_at AS createdAt,sent_at AS sentAt FROM sync_outbox
                   WHERE channel='unity' AND session_id=? ORDER BY id DESC LIMIT 40""",
                (session_id,))]}


def snapshot_for_recovery(session_id, device_id=None):
    """重连只读取当前完整快照，不重新执行历史攻击或历史新闻。"""
    return authority.snapshot(session_id, device_id=device_id)


def adapter_health(session_id=None):
    """仅报告既有 outbox 的真实投递结果，不把轮询等待或模拟模式当作断线。"""
    status = outbox_status(session_id) if session_id is not None else {"items": []}
    mode = delivery_mode()
    gateway_reachable = mode in ("disabled", "direct_poll")
    if mode == "legacy_push":
        latest = status["items"][0] if status["items"] else None
        gateway_reachable = bool(latest and latest["status"] == "sent")
    return {
        "inputMode": input_mode(), "deliveryMode": mode,
        "pendingSnapshots": pending_count(session_id), "mockLive": "mock" if input_mode() != "live" else "live",
        "liveVerified": False, "gatewayReachable": gateway_reachable,
    }
