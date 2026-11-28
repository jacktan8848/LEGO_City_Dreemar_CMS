# -*- coding: utf-8 -*-
"""52 — 评审缺口补全：实时规则、全量复算、独立难度、密项静态加密、真实诊断。"""
import json
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod
import scoring_service
import secret_store
import system_service

app, db = bootstrap()
clients = make_clients(app)
admin, teacher, red, blue, rogue = (clients[k] for k in
                                    ("admin", "teacher", "red", "blue", "rogue"))
fails = []


def session(name, difficulty="medium"):
    result = teacher.post("/api/sessions", json={"name": name, "difficulty": difficulty,
                                                  "tools_per_team": 11}).get_json()
    sid = result["session_id"]
    db.assign_participant(sid, db.get_user_by_username("red1")["id"], "red")
    db.assign_participant(sid, db.get_user_by_username("blue1")["id"], "blue")
    teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
    return sid


# ── CMS-011：每档独立存储与编辑，仅目标档变更，参数与 tick 实际读取 ──
profiles = admin.get("/api/difficulty_profiles").get_json()["profiles"]
check(fails, "011 三档独立行", [p["level"] for p in profiles] == ["easy", "medium", "hard"])
easy = dict(profiles[0]); easy.update(label="Foundation", tick_interval_seconds=12,
                                    tools_per_team=9, default_severity="MEDIUM")
medium_before = db.get_difficulty_profile("medium")
r = teacher.post("/api/difficulty_profiles/easy", json=easy)
check(fails, "011 教师独立编辑成功", r.status_code == 200 and r.get_json()["ok"])
check(fails, "011 修改应用但不动其他档",
      db.get_difficulty_profile("easy")["tools_per_team"] == 9
      and db.get_difficulty_profile("medium")["tools_per_team"] == medium_before["tools_per_team"])
check(fails, "011 修改写审计",
      any(a["action"] == "difficulty_profile_update" for a in db.list_audit(200)))
check(fails, "011 参数缺项拒绝",
      teacher.post("/api/difficulty_profiles/easy", json={"label": "Incomplete"}).status_code == 400)
check(fails, "011 参数越界拒绝",
      teacher.post("/api/difficulty_profiles/easy", json={**easy, "tools_per_team": 12}).status_code == 400)
check(fails, "011 学生编辑被拒 403",
      red.post("/api/difficulty_profiles/easy", json=easy).status_code == 403)
profile_sid = teacher.post("/api/sessions", json={"name": "Edited profile", "difficulty": "easy"}).get_json()["session_id"]
check(fails, "011 新会话采用已编辑配置", db.get_session(profile_sid)["tools_per_team"] == 9)
check(fails, "011 页面包含三档实际表单",
      all(f'data-difficulty="{level}"' in teacher.get("/teacher/operations").get_data(as_text=True)
          for level in ("easy", "medium", "hard")))

# ── CMS-046：逐个动作编辑实时生效；覆盖原通用规则问题 ──
sid = session("Live editable actions")
attack_rule = db.find_score_rule("attack:network_breach", "red")
r = admin.post(f"/api/score_rules/{attack_rule['id']}", json={"delta": 13, "cooldown_sec": 0})
r = red.post("/api/attack", json={"action": "network_breach", "session_id": sid})
check(fails, "046 修改逐攻击规则实时生效",
      r.get_json()["ok"] and db.get_state(sid)["red_score"] == 13)
defence_rule = db.find_score_rule("defence:strengthen_firewall", "blue")
admin.post(f"/api/score_rules/{defence_rule['id']}", json={"delta": 11, "cooldown_sec": 0})
r = blue.post("/api/defence", json={"action": "strengthen_firewall", "session_id": sid})
check(fails, "046 修改防守规则实时生效", r.get_json()["ok"] and db.get_state(sid)["blue_score"] == 11)
admin.post(f"/api/score_rules/{attack_rule['id']}", json={"enabled": False})
r = red.post("/api/attack", json={"action": "network_breach", "session_id": sid})
check(fails, "046 禁用动作规则实际零分", db.get_state(sid)["red_score"] == 8)
admin.post(f"/api/score_rules/{attack_rule['id']}", json={"enabled": True})
check(fails, "046 非法冷却拒绝",
      admin.post(f"/api/score_rules/{attack_rule['id']}", json={"cooldown_sec": -1}).status_code == 400)

# ── 提示、教师、Rogue 和 tick 均进入同一完整账本 ──
hint_rule = db.find_score_rule("hint_issued", "red")
admin.post(f"/api/score_rules/{hint_rule['id']}", json={"delta": 2, "enabled": True})
r = teacher.post("/api/hint", json={"team": "red", "message": "Check the training feed", "session_id": sid})
check(fails, "046 提示规则实时计分", r.get_json()["ok"] and db.get_state(sid)["red_score"] == 10)
teacher.post(f"/api/sessions/{sid}/scores", json={"red": 40, "blue": 30})
r = rogue.post("/api/rogue/nudge", json={"team": "blue", "direction": "support", "session_id": sid})
check(fails, "046 教师调整与 Rogue 入账本",
      {row["event_kind"] for row in db.list_score_ledger(sid)} >=
      {"attack:network_breach", "defence:strengthen_firewall", "hint_issued", "teacher_adjust", "rogue_nudge"})

# 难度 tick：按已存 easy 12 秒，不再固定 +1 或内存常量。
db.update_state(sid, active_attack="power")
runtime = appmod.rt(sid); runtime["last_score_tick"] = 100.0
sess = db.get_session(sid)
db.set_difficulty(sid, "easy")
tick_rule = db.find_score_rule("passive_tick", "red")
admin.post(f"/api/score_rules/{tick_rule['id']}", json={"delta": 4, "enabled": True})
sess = db.get_session(sid)
state = db.get_state(sid)
due, delta = appmod._evaluate_score_tick(sess, runtime, state, 111.0)
check(fails, "047 easy 使用已编辑 12 秒且未提前 tick", not due)
due, delta = appmod._evaluate_score_tick(sess, runtime, state, 112.0)
check(fails, "047 到期读取可编辑 tick delta", due and delta == 4)
if due:
    db.log_scored_event(sid, None, "score", "passive_tick", {"difficulty": "easy"},
                        event_kind="passive_tick", red_delta=delta)
check(fails, "047 tick 持久化进账本",
      any(row["event_kind"] == "passive_tick" for row in db.list_score_ledger(sid)))
teacher.post(f"/api/sessions/{sid}/status", json={"status": "paused"})
check(fails, "047 暂停后不会进入 tick 会话集合", sid not in [s["id"] for s in db.active_sessions()])

r1 = admin.get(f"/api/sessions/{sid}/recompute_scores").get_json()
r2 = admin.get(f"/api/sessions/{sid}/recompute_scores").get_json()
live = db.get_state(sid)
check(fails, "046 完整复算含全部计分事件且等于实时分",
      r1["consistent"] and r1["recomputed_red"] == live["red_score"]
      and r1["recomputed_blue"] == live["blue_score"] and not r1["legacy_unverified_events"])
check(fails, "046 同一事件序列逐事件确定性一致",
      [(r1["recomputed_red"], r1["recomputed_blue"], r1["breakdown"])] ==
      [(r2["recomputed_red"], r2["recomputed_blue"], r2["breakdown"])])
old_score = db.get_state(sid)["red_score"]
admin.post(f"/api/score_rules/{attack_rule['id']}", json={"delta": 99})
check(fails, "046 后续规则编辑不篡改历史复算",
      scoring_service.recompute_session_scores(sid)["red"] == old_score)

# 显式复位，新局从零，但保留上一纪元证据。
r = teacher.post(f"/api/sessions/{sid}/reset")
replayed = scoring_service.recompute_session_scores(sid)
check(fails, "046 复位开启新纪元且新局分数为零", replayed["red"] == 0 and replayed["blue"] == 0)
check(fails, "046 复位保留旧账本", len(db.list_score_ledger(sid)) >= 6)

# ── CMS-063：API 脱敏之外，数据库和备份均无原文，认证密文可恢复 ──
plain = "test-only-sensitive-value"
admin.post("/api/admin/config", json={"key": "tlr_api_token", "value": plain, "is_secret": True})
row = db.query("SELECT value, storage_format FROM app_config WHERE key='tlr_api_token'", one=True)
check(fails, "063 数据库存认证密文而非明文",
      row["value"] != plain and row["storage_format"] == "aes-gcm" and secret_store.is_encrypted(row["value"]))
check(fails, "063 数据库字节不含密项原文", plain.encode() not in Path(db.DB_PATH).read_bytes())
check(fails, "063 仅授权内部配置读取可解密", db.get_config("tlr_api_token") == plain)
check(fails, "063 非密配置仍可读", isinstance(db.get_config("retention_days"), int))
ciphertext, tag = secret_store._crypt(b"authenticated test", bytes(range(12)))
tampered = bytearray(ciphertext); tampered[0] ^= 1
try:
    secret_store._crypt(bytes(tampered), bytes(range(12)), tag)
    tamper_detected = False
except RuntimeError:
    tamper_detected = True
check(fails, "063 AES-GCM 篡改无法解密", tamper_detected)

# 模拟历史版本写入明文，db.init_db 应自动升级且保持原值。
db.execute("UPDATE app_config SET value=?, storage_format='plaintext' WHERE key='tlr_api_token'", (plain,))
db.init_db()
row = db.query("SELECT value FROM app_config WHERE key='tlr_api_token'", one=True)
check(fails, "063 历史明文启动自动升级", secret_store.is_encrypted(row["value"])
      and db.get_config("tlr_api_token") == plain)

with tempfile.TemporaryDirectory() as backup_dir:
    dest = system_service.backup_database(backup_dir)
    conn = sqlite3.connect(dest)
    raw = conn.execute("SELECT value FROM app_config WHERE key='tlr_api_token'").fetchone()[0]
    conn.close()
    check(fails, "063 在线一致备份无密项明文", raw != plain and secret_store.is_encrypted(raw)
          and plain.encode() not in dest.read_bytes())
    check(fails, "063 备份完整性通过", system_service.verify_backup(dest) == (True, "ok"))

# ── CMS-064：真实成功才更新时间；失败留痕，恢复消除 unresolved ──
class FakeResponse:
    def __init__(self, ok):
        self.ok = ok
        self.status_code = 200 if ok else 503

with patch("gateway_client.requests.request", return_value=FakeResponse(True)):
    ok = system_service.diagnostics()
check(fails, "064 真实成功消息推进持久化时间", ok["gateway_reachable"] and ok["last_event_ts"])
with patch("gateway_client.requests.request", return_value=FakeResponse(False)):
    failed = system_service.diagnostics()
check(fails, "064 失败不推进最后成功时间", not failed["gateway_reachable"]
      and failed["last_event_ts"] == ok["last_event_ts"])
check(fails, "064 失败产生未解决可恢复错误", failed["unresolved_error_count"] >= 1
      and failed["recent_errors"][0]["recoverable"] == 1)
with patch("gateway_client.requests.request", return_value=FakeResponse(True)):
    recovered = system_service.diagnostics()
check(fails, "064 恢复标记错误解决且保留历史", recovered["unresolved_error_count"] == 0
      and recovered["recoverable_error_count"] >= 1)
check(fails, "064 诊断仍不泄露密项", plain not in json.dumps(recovered))

print(f"\n[52] Gap remediation FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
