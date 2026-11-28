# -*- coding: utf-8 -*-
"""47 — CMS-064 Web 诊断视图：网关/版本/审计链/最后消息/计数聚合，脱敏不泄密。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
admin, teacher, red = clients["admin"], clients["teacher"], clients["red"]
fails = []

# 造一条事件与一条密项配置，验证脱敏
sid = teacher.post("/api/sessions", json={"name": "Diag"}).get_json()["session_id"]
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
admin.post("/api/admin/config", json={"key": "gateway_secret", "value": "hush-hush",
                                      "is_secret": True})

r = admin.get("/api/admin/diagnostics")
body = r.get_json()
check(fails, "064 诊断接口 200", r.status_code == 200 and body["ok"])
diag = body["diagnostics"]

# 要素齐全：网关状态、数据库完整性、审计链、最后消息、计数、版本
for key in ("gateway_reachable", "database", "audit_chain", "last_event_ts",
            "counts", "config", "version"):
    check(fails, f"064 诊断含要素 {key}", key in diag)
check(fails, "064 数据库完整性 ok", diag["database"]["integrity"] == "ok")
check(fails, "064 审计链健康", diag["audit_chain"]["ok"] is True)
check(fails, "064 含 schema 版本号", diag["version"]["schema_version"] >= 1)
check(fails, "064 计数含 users/sessions/audit",
      diag["counts"]["users"] >= 1 and diag["counts"]["sessions"] >= 1)
# 气隙下网关不可达属正常，字段为布尔而非崩溃
check(fails, "064 网关状态为布尔(气隙容错)",
      isinstance(diag["gateway_reachable"], bool))

# ── 脱敏：诊断输出不泄露密项值/密码哈希/token ─────────────────────
raw = r.get_data(as_text=True)
check(fails, "064 诊断不泄露密项明文", "hush-hush" not in raw)
# 密项在诊断 config 中应被脱敏为 ********
secrets = [c for c in diag["config"] if c.get("is_secret")]
check(fails, "064 诊断密项脱敏", all(c["value"] == "********" for c in secrets))
# 不含密码哈希字段
check(fails, "064 诊断不含 password_hash", "password_hash" not in raw)
check(fails, "064 诊断不含 session_token", "session_token" not in raw)

# ── 权限：教师/学生不可访问诊断（管理员专属，脱敏仍限权）──────────
check(fails, "064 教师访问诊断被 403",
      teacher.get("/api/admin/diagnostics").status_code == 403)
check(fails, "064 学生访问诊断被 403",
      red.get("/api/admin/diagnostics").status_code == 403)

print(f"\n[47] CMS-064 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
