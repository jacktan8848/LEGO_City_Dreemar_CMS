# -*- coding: utf-8 -*-
"""46 — CMS-063 统一服务配置：密项脱敏不回显、类型转换、写审计、管理员专属。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
admin, teacher, red = clients["admin"], clients["teacher"], clients["red"]
fails = []

# ── 读取配置：非密项明文、密项脱敏 ────────────────────────────────
admin.post("/api/admin/config", json={"key": "tlr_api_token", "value": "super-secret-token",
                                      "is_secret": True})
admin.post("/api/admin/config", json={"key": "local_timezone", "value": "Australia/Melbourne"})

r = admin.get("/api/admin/config")
cfg = {c["key"]: c for c in r.get_json()["config"]}
check(fails, "063 配置可读", r.status_code == 200 and "local_timezone" in cfg)
check(fails, "063 非密项明文回显",
      cfg["local_timezone"]["value"] == "Australia/Melbourne")
# 密项不回显明文
check(fails, "063 密项脱敏不回显明文",
      cfg["tlr_api_token"]["value"] == "********")
check(fails, "063 密项值未泄露",
      "super-secret-token" not in r.get_data(as_text=True))
# 数据库内部仍可保存密文（不暴露给接口），此处只验证接口脱敏
check(fails, "063 密项 is_secret 标记", cfg["tlr_api_token"]["is_secret"] == 1)

# ── 写配置写审计（密项审计也不记明文）─────────────────────────────
audit = [a for a in db.list_audit(1000) if a["action"] == "config_update"]
check(fails, "063 配置变更写审计", len(audit) >= 2)
secret_audits = [a for a in audit if "tlr_api_token" in (a["detail"] or "")]
check(fails, "063 密项审计不记明文",
      all("super-secret-token" not in (a["detail"] or "") for a in secret_audits))

# ── 类型转换：int/bool 正确解析 ─────────────────────────────────
admin.post("/api/admin/config", json={"key": "idle_timeout_minutes", "value": 45})
check(fails, "063 int 配置类型转换",
      db.get_config("idle_timeout_minutes") == 45)
admin.post("/api/admin/config", json={"key": "five_stage_timer_enabled", "value": True})
check(fails, "063 bool 配置类型转换",
      db.get_config("five_stage_timer_enabled") in (True, 1))
admin.post("/api/admin/config", json={"key": "five_stage_timer_enabled", "value": False})

# ── 权限：仅管理员可写配置，教师/学生读也受限 ─────────────────────
check(fails, "063 教师写配置被 403",
      teacher.post("/api/admin/config", json={"key": "x", "value": 1}).status_code == 403)
check(fails, "063 学生读配置被 403",
      red.get("/api/admin/config").status_code == 403)
# 缺 key 校验
check(fails, "063 缺 key 被 400",
      admin.post("/api/admin/config", json={"value": 1}).status_code == 400)

print(f"\n[46] CMS-063 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
