# -*- coding: utf-8 -*-
"""批次0 地基验证（隔离临时库，不污染开发 cms.db）。

覆盖：版本化迁移、新表/新列、向后兼容、审计哈希链、配置类型转换、
canonical 事件幂等、重复迁移稳定性。对应 CMS-061/062/063/046 地基。
"""
import sys
import tempfile
import time as _t
from pathlib import Path

base = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(base))

import database as db
import migrations

# 用临时库做 hermetic 测试（connect() 每次读取 DB_PATH，可安全覆盖）
_tmp = Path(tempfile.mkdtemp()) / "foundation_test.db"
db.DB_PATH = _tmp
print("[temp db]", _tmp)

# 1. 全新库跑迁移
db.init_db()

conn = db.connect()
# 2. 迁移版本登记
vers = [r["version"] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")]
print("applied migrations:", vers)
assert vers == [v for v, _n, _s in migrations._STEPS], vers

# 3. 新表存在
tables = {r["name"] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")}
expect = {"app_config", "score_rules", "incident_events", "session_templates",
          "mission_briefings", "bulletin_fields", "scheduled_instructions",
          "data_retention_log", "schema_migrations"}
print("new tables present:", sorted(expect & tables) == sorted(expect), "| missing:", expect - tables)
assert expect <= tables

# 4. 既有 8 表仍在（全新库由 SCHEMA + 迁移共同建立）
legacy = {"users", "sessions", "session_participants", "events", "chat_messages",
          "scenario_state", "placement_files", "audit_log"}
print("legacy tables intact:", legacy <= tables)
assert legacy <= tables
conn.close()

# 5. 管理员播种 + 新列
admin = db.get_user_by_username("admin")
print("seeded admin:", admin is not None)
conn = db.connect()
ucols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
print("users.is_disabled:", "is_disabled" in ucols)
assert "is_disabled" in ucols
print("users.session_token (m005):", "session_token" in ucols)
assert "session_token" in ucols and "updated_at" in ucols
acols = {r["name"] for r in conn.execute("PRAGMA table_info(audit_log)")}
print("audit hash cols:", {"prev_hash", "row_hash", "ip", "result", "session_id"} <= acols)
assert {"prev_hash", "row_hash", "ip", "result", "session_id"} <= acols

# 6. 默认配置与计分规则
print("config keys:", [r["key"] for r in conn.execute("SELECT key FROM app_config ORDER BY key")])
print("score_rules count:", conn.execute("SELECT COUNT(*) n FROM score_rules").fetchone()["n"])
assert conn.execute("SELECT COUNT(*) n FROM score_rules").fetchone()["n"] >= 7
conn.close()

# 7. 审计哈希链：写两条再校验，并验证防篡改检测
db.write_audit(admin["id"], "admin", "test_action", "demo", 1, {"k": "v"})
db.write_audit(admin["id"], "admin", "test_action2", "demo", 2, result="allowed")
ok, broken = db.verify_audit_chain()
print("audit chain verify:", ok, "broken_id:", broken)
assert ok and broken is None

# 人为篡改一条 detail，链校验必须能发现
db.execute("UPDATE audit_log SET detail='tampered' WHERE id=(SELECT MIN(id) FROM audit_log)")
ok2, broken2 = db.verify_audit_chain()
print("tamper detection:", not ok2, "broken_id:", broken2)
assert not ok2 and broken2 is not None

# 8. 幂等：再跑一次 init_db 不应报错、版本不重复
db.init_db()
conn = db.connect()
v2 = [r["version"] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")]
print("re-run migrations stable:", v2 == vers, v2)
assert v2 == vers
conn.close()

# 9. 配置读写类型转换
db.set_config("patch_duration_seconds", 45, updated_by=admin["id"])
v_int = db.get_config("patch_duration_seconds")
print("config int roundtrip:", v_int, type(v_int).__name__)
assert v_int == 45 and isinstance(v_int, int)
db.set_config("flag_test", True, updated_by=admin["id"])
assert db.get_config("flag_test") is True
print("config bool roundtrip:", db.get_config("flag_test"))
# 密项不回显明文
db.set_config("secret_test", "topsecret", updated_by=admin["id"], value_type="secret", is_secret=1)
listed = {c["key"]: c["value"] for c in db.list_config(include_secrets=False)}
print("secret masked in listing:", listed.get("secret_test") == "********")
assert listed.get("secret_test") == "********"

# 10. canonical 事件幂等（通过已鉴权模拟源进入权威服务）
import incident_authority as authority
sid = db.create_session("Canonical foundation", admin["id"])
db.set_session_status(sid, "active")
eid = "evt-test-001"
event_time = authority.iso_utc(authority.utc_now())
r1 = db.record_incident_event(event_id=eid, session_id=sid, scenario="WATER_ATTACK",
                              action="SET_LEVEL", level=2, event_time=event_time,
                              source="simulator", actor_id=admin["id"], origin="mock")
r2 = db.record_incident_event(event_id=eid, session_id=sid, scenario="WATER_ATTACK",
                              action="SET_LEVEL", level=2, event_time=event_time,
                              source="simulator", actor_id=admin["id"], origin="mock")
print("incident idempotent:", r1[0] == r2[0], "duplicate flag on 2nd:", r2[1])
assert r1[0] == r2[0] and r2[1] is True

print("\n[OK] 批次0 地基迁移全部验证通过")
