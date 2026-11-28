# -*- coding: utf-8 -*-
"""验证在'旧库副本'上的升级迁移路径：保留既有数据，仅增量加表/列。"""
import shutil
import sys
import tempfile
from pathlib import Path

base = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(base))
import database as db
import migrations

dev_db = base / "cms.db"
if not dev_db.exists():
    print("[skip] 无开发库 cms.db，升级路径无需验证（全新安装已由 11 号测试覆盖）")
    sys.exit(0)

# 复制旧库到临时位置，在副本上迁移，零风险
tmp = Path(tempfile.mkdtemp()) / "upgrade_test.db"
shutil.copy2(dev_db, tmp)
db.DB_PATH = tmp

c0 = db.connect()
before = {
    "users": c0.execute("SELECT COUNT(*) n FROM users").fetchone()["n"],
    "sessions": c0.execute("SELECT COUNT(*) n FROM sessions").fetchone()["n"],
    "events": c0.execute("SELECT COUNT(*) n FROM events").fetchone()["n"],
    "chat": c0.execute("SELECT COUNT(*) n FROM chat_messages").fetchone()["n"],
}
has_mig_table = bool(c0.execute(
    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone())
c0.close()
print("迁移前数据:", before, "| 已有迁移表:", has_mig_table)

db.init_db()  # 在旧库副本上执行升级

c1 = db.connect()
after = {
    "users": c1.execute("SELECT COUNT(*) n FROM users").fetchone()["n"],
    "sessions": c1.execute("SELECT COUNT(*) n FROM sessions").fetchone()["n"],
    "events": c1.execute("SELECT COUNT(*) n FROM events").fetchone()["n"],
    "chat": c1.execute("SELECT COUNT(*) n FROM chat_messages").fetchone()["n"],
}
vers = [r["version"] for r in c1.execute("SELECT version FROM schema_migrations ORDER BY version")]
new_tables = {r["name"] for r in c1.execute(
    "SELECT name FROM sqlite_master WHERE type='table'")}
c1.close()
print("迁移后数据:", after, "| 版本:", vers)

assert before == after, f"数据丢失! {before} -> {after}"
assert vers == [v for v, _n, _s in migrations._STEPS], vers
assert {"app_config", "score_rules", "incident_events", "session_templates"} <= new_tables

# 升级后审计链仍可校验
ok, broken = db.verify_audit_chain()
print("升级后审计链校验:", ok, broken)
assert ok
print("\n[OK] 升级迁移保留全部既有数据，新表/列就位")
