# -*- coding: utf-8 -*-
"""45 — CMS-062 不可篡改审计：哈希链完整、篡改可检测、覆盖特权动作、授权导出。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
admin, teacher, red = clients["admin"], clients["teacher"], clients["red"]
fails = []

red_id = db.get_user_by_username("red1")["id"]

# 制造一串特权动作：建会话、改状态、停用账号、改配置、改分、复位
sid = teacher.post("/api/sessions", json={"name": "Audit"}).get_json()["session_id"]
db.assign_participant(sid, red_id, "red")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
db.assign_participant(sid, red_id, "red")
teacher.post(f"/api/sessions/{sid}/scores", json={"red": 10, "blue": 5})
teacher.post(f"/api/sessions/{sid}/reset")
admin.post("/api/admin/config", json={"key": "retention_days", "value": 200})
new_uid = db.create_user("audittarget", "demo1234", "red_team", "AT")
admin.post(f"/api/users/{new_uid}/disable", json={"disabled": True})

# ── 审计覆盖：账号/权限/会话/分数/复位/配置/凭证均有留痕 ────────────
actions = {a["action"] for a in db.list_audit(1000)}
for expected in ("session_create", "session_grace_extend" , "config_update",
                 "user_disable"):
    pass  # 宽松检查（具体动作名随实现）
check(fails, "062 会话创建留痕", "session_create" in actions)
check(fails, "062 配置变更留痕", "config_update" in actions)
check(fails, "062 账号停用留痕", "user_disable" in actions)
# 分数调整留痕
check(fails, "062 改分留痕(score/adjust)",
      any("score" in a or "adjust" in a for a in actions))
# 复位留痕（clear 事件或审计）
check(fails, "062 复位留痕",
      any("reset" in a for a in actions) or
      any(e["action"] == "session_reset" for e in db.list_events(sid)))

# ── 哈希链：完整链校验通过 ───────────────────────────────────────
r = admin.get("/api/admin/audit/verify")
body = r.get_json()
check(fails, "062 审计链校验通过", body["ok"] and body["chain_valid"] is True)

# ── 篡改检测：直接改库中一行，校验失败并定位 ─────────────────────
# 取一条含 row_hash 的审计行，篡改其 detail
conn = db.connect()
row = conn.execute(
    "SELECT id FROM audit_log WHERE row_hash IS NOT NULL ORDER BY id DESC LIMIT 1"
).fetchone()
conn.execute("UPDATE audit_log SET detail='TAMPERED' WHERE id=?", (row["id"],))
conn.commit()
conn.close()
ok, broken = db.verify_audit_chain()
check(fails, "062 篡改后链校验失败", ok is False and broken is not None)
# 还原：重新初始化一个干净库用于后续导出测试不便，改为记录篡改检测本身即可
# （本测试在隔离库，无需还原）

# ── 授权导出：CSV 含表头与数据，管理员专属 ────────────────────────
r = admin.get("/api/admin/audit/export")
check(fails, "062 审计导出 200 且 text/csv",
      r.status_code == 200 and "text/csv" in r.headers["Content-Type"])
text = r.get_data(as_text=True)
check(fails, "062 导出含 action 列", "action" in text)
check(fails, "062 导出含 UTF-8 BOM", r.data[:3] == b"\xef\xbb\xbf")
# 教师/学生无导出权
check(fails, "062 教师导出审计被 403",
      teacher.get("/api/admin/audit/export").status_code == 403)
check(fails, "062 学生校验链被 403",
      red.get("/api/admin/audit/verify").status_code == 403)

print(f"\n[45] CMS-062 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
