# -*- coding: utf-8 -*-
"""44 — CMS-061 备份/恢复：在线一致备份、完整性校验、原子恢复、路径穿越防护、审计。"""
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod
import system_service

app, db = bootstrap()
clients = make_clients(app)
admin, teacher = clients["admin"], clients["teacher"]
fails = []

# 用隔离备份目录，避免污染开发 backups
tmp_backup = Path(tempfile.mkdtemp())
system_service.BACKUP_DIR = tmp_backup

# 造一些数据用于恢复前后比对
sid = teacher.post("/api/sessions", json={"name": "BackupSrc"}).get_json()["session_id"]
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})

# ── 在线一致备份：文件生成 + integrity_check ok ────────────────────
r = admin.post("/api/admin/backup")
body = r.get_json()
check(fails, "061 备份成功", r.status_code == 200 and body["ok"])
check(fails, "061 备份文件存在", Path(body["file"]).exists())
ok, msg = system_service.verify_backup(body["file"])
check(fails, "061 备份完整性校验通过", ok and msg == "ok")
check(fails, "061 备份写审计",
      any(a["action"] == "backup_create" for a in db.list_audit(1000)))
backup_name = body["filename"]

# 备份列表可列出
r = admin.get("/api/admin/backups")
check(fails, "061 备份列表含新备份", backup_name in r.get_json()["backups"])

# ── 修改数据后恢复，验证回滚到备份点 ──────────────────────────────
# 备份后再建一个用户（恢复后应消失）
db.create_user("post_backup", "demo1234", "red_team", "PB")
check(fails, "061 恢复前新用户存在",
      db.get_user_by_username("post_backup") is not None)

r = admin.post("/api/admin/restore", json={"filename": backup_name})
check(fails, "061 恢复成功", r.status_code == 200 and r.get_json()["ok"])
check(fails, "061 恢复写审计",
      any(a["action"] == "backup_restore" for a in db.list_audit(1000)))
# 恢复后：备份前数据仍在，备份后新增的用户消失
check(fails, "061 恢复保留备份前会话数据",
      db.get_session(sid) is not None)
check(fails, "061 恢复移除备份后新增用户",
      db.get_user_by_username("post_backup") is None)

# ── 无效备份文件被拒绝（非 SQLite）────────────────────────────────
bad = tmp_backup / "cms_backup_bad.db"
bad.write_bytes(b"not a sqlite file at all")
ok, msg = system_service.verify_backup(bad)
check(fails, "061 非 SQLite 备份校验失败", not ok)
r = admin.post("/api/admin/restore", json={"filename": "cms_backup_bad.db"})
check(fails, "061 损坏备份恢复被拒", r.status_code == 400)

# ── 路径穿越防护 ────────────────────────────────────────────────
for evil in ("../cms.db", "..\\cms.db", "sub/dir.db", "../../etc/passwd.db"):
    r = admin.post("/api/admin/restore", json={"filename": evil})
    check(fails, f"061 路径穿越被拒 {evil}", r.status_code in (400, 404))

# ── 权限：教师不能备份/恢复（管理员专属）──────────────────────────
check(fails, "061 教师备份被 403", teacher.post("/api/admin/backup").status_code == 403)
check(fails, "061 教师恢复被 403",
      teacher.post("/api/admin/restore", json={"filename": backup_name}).status_code == 403)

print(f"\n[44] CMS-061 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
