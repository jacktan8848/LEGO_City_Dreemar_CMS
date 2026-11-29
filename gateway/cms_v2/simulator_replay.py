# -*- coding: utf-8 -*-
"""CMS-070 独立本地模拟器：干净 SQLite 中回放已知事件并输出 JSON 报告。

用法（在 gateway/cms_v2 目录）：
    py -3.11 -B simulator_replay.py --output replay-report.json

此程序不启动网络服务、不调用真实 TLR，也不修改开发数据库。HTTP/HMAC 和
Unity 鉴权路径由 tests/57_adapter_recovery.py 另行验证；此处明确标为 mock。
"""
import argparse
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import database as db
import incident_authority as authority
import tlr_adapter


def run_replay(output=None):
    temp_dir = Path(tempfile.mkdtemp(prefix="cms_simulator_"))
    db.DB_PATH = temp_dir / "simulator.db"
    db.init_db()
    admin = dict(db.get_user_by_username("admin"))
    sid = db.create_session("Isolated authoritative replay", admin["id"])
    db.set_session_status(sid, "active")
    checks = []

    def check(name, condition):
        checks.append({"name": name, "pass": bool(condition)})

    def ingest(scenario, level, event_id, sequence=None):
        payload = {"eventId": event_id, "sessionId": sid, "scenario": scenario,
                   "action": "SET_LEVEL", "level": level, "sequence": sequence,
                   "eventTime": authority.iso_utc(authority.utc_now()),
                   "source": "simulator", "origin": "mock", "authenticated": True,
                   "metadata": {"harness": "simulator_replay"}}
        return payload, authority.ingest(payload)

    expected = {0: [0] * 5, 1: [1, 0, 0, 0, 0], 2: [2, 1, 0, 0, 0],
                3: [3, 2, 1, 0, 0], 4: [4, 3, 2, 1, 0], 5: [5, 4, 3, 2, 1]}
    for scenario in authority.SCENARIOS:
        for level in range(1, 6):
            _, result = ingest(scenario, level, f"replay-{scenario}-{level}", sequence=level)
            check(f"{scenario} Level {level} cumulative matrix",
                  result["snapshot"]["scenarios"][scenario]["localIntensities"] == expected[level])

    dedup_payload, first = ingest("POWER", 4, "replay-deduplicate", sequence=6)
    duplicate = authority.ingest(dedup_payload)
    check("duplicate event applied once", first["accepted"] and duplicate["duplicate"]
          and duplicate["snapshot"]["scenarios"]["POWER"]["version"]
          == first["snapshot"]["scenarios"]["POWER"]["version"])
    _, latest = ingest("POWER", 5, "replay-sequence-7", sequence=7)
    stale_payload = dict(dedup_payload, eventId="replay-stale-sequence")
    stale = authority.ingest(stale_payload)
    check("out-of-order event cannot roll back", not stale["accepted"]
          and stale["error"] == "NonMonotonicSequence"
          and stale["snapshot"]["scenarios"]["POWER"]["level"] == 5)

    teacher_clear = authority.teacher_event(sid, "POWER", "CLEAR", admin,
                                            reason="simulator safety lock")
    blocked_payload = {"eventId": "replay-locked-attack", "sessionId": sid,
                       "scenario": "POWER", "action": "SET_LEVEL", "level": 5, "sequence": 8,
                       "eventTime": authority.iso_utc(authority.utc_now()),
                       "source": "simulator", "origin": "mock", "authenticated": True}
    blocked = authority.ingest(blocked_payload)
    release = authority.teacher_event(sid, "POWER", "RELEASE_OVERRIDE", admin,
                                     reason="simulator safe release")
    check("teacher lock rejects without resurrection", teacher_clear["accepted"]
          and not blocked["accepted"] and release["snapshot"]["scenarios"]["POWER"]["level"] == 0)
    _, defended = ingest("WATER", 5, "replay-before-defence", sequence=8)
    db.set_config("defence_deescalation_policy", "decrease", is_secret=False)
    defended = authority.ingest({
        "eventId": "replay-defence", "sessionId": sid, "scenario": "WATER",
        "action": "DEFEND", "level": 0, "policy": "decrease", "decreaseBy": 2,
        "eventTime": authority.iso_utc(authority.utc_now()), "source": "tlr",
        "origin": "live", "authenticated": True, "metadata": {"harness": "protocol-equivalent"},
    })
    check("approved defence decreases two levels", defended["accepted"]
          and defended["snapshot"]["scenarios"]["WATER"]["level"] == 3)

    # 离线时权威状态仍保存，网关失败不会冒称 Unity 已执行。
    _, offline_snapshot = ingest("WATER", 4, "replay-offline", sequence=9)
    db.set_config("unity_sync_mode", "legacy_http", is_secret=False)
    with patch("gateway_client.fire_water_attack", return_value=False):
        failed = tlr_adapter.retry_pending()
    check("offline persists pending outbox", any(not row["delivered"] for row in failed)
          and tlr_adapter.pending_count(sid) >= 1)
    recovered = tlr_adapter.snapshot_for_recovery(sid)
    check("reconnect reads state without replaying attack",
          recovered["scenarios"]["WATER"]["level"] == 4)
    db.set_config("unity_sync_mode", "direct_poll", is_secret=False)
    ack = tlr_adapter.acknowledge_poll(
        sid, "simulator-ipad", recovered["epoch"],
        {name: state["version"] for name, state in recovered["scenarios"].items()})
    check("poll acknowledgement reconciles current versions",
          set(ack["acknowledged"]) == {"WATER"} and not ack["presentationConfirmed"])

    old_epoch = recovered["epoch"]
    reset = authority.reset_authority(sid)
    db.set_session_status(sid, "waiting")
    reset = authority.snapshot(sid)
    old_payload = dict(dedup_payload, eventId="replay-old-epoch", epoch=old_epoch,
                       eventTime=authority.iso_utc(authority.utc_now()))
    rejected = authority.ingest(old_payload)
    check("reset starts one new epoch", reset["epoch"] == old_epoch + 1
          and all(state["level"] == 0 for state in reset["scenarios"].values()))
    check("old epoch never resurrects", not rejected["accepted"] and rejected["error"] == "StaleEpoch")
    chain_valid, broken_id = db.verify_audit_chain()
    check("replay audit chain valid", chain_valid and broken_id is None)

    report = {"schema": "cms.simulator-replay.v1", "origin": "mock", "liveVerified": False,
              "note": "TLR OFF/defence payload is protocol-equivalent simulation, not observed live traffic.",
              "sessionId": sid, "database": str(db.DB_PATH), "checks": checks,
              "pollAcknowledgement": {"acknowledged": ack["acknowledged"],
                                      "presentationConfirmed": ack["presentationConfirmed"]},
              "pendingAfterPoll": tlr_adapter.pending_count(sid),
              "events": authority.replay_results(sid), "finalSnapshot": reset,
              "outbox": tlr_adapter.outbox_status(sid),
              "passed": all(item["pass"] for item in checks)}
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if output:
        output_path = Path(output).resolve()
        output_path.write_text(text + "\n", encoding="utf-8")
        report["output"] = str(output_path)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", help="Optional JSON report path")
    args = parser.parse_args()
    report = run_replay(args.output)
    print(json.dumps({key: value for key, value in report.items()
                      if key not in ("events", "finalSnapshot")},
                     ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
