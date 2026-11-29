# -*- coding: utf-8 -*-
"""42 — CMS-058 本地导出：CSV(UTF-8 BOM) + 打印 HTML(PDF 兜底)、权限与审计。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod

app, db = bootstrap()
clients = make_clients(app)
teacher, red = clients["teacher"], clients["red"]
fails = []

sid = teacher.post("/api/sessions", json={"name": "Export"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
db.assign_participant(sid, red_id, "red")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})
red.post("/api/attack", json={"action": "network_breach", "session_id": sid})
db.record_incident_event(
    event_id="exp-1", session_id=sid, scenario="WATER_ATTACK",
    action="SET_LEVEL", level=2, event_time=appmod.authority.iso_utc(appmod.authority.utc_now()),
    source="simulator", actor_id=red_id, metadata={"site": "W1"}, origin="mock")

# ── CSV 导出：内容类型、附件文件名、UTF-8 BOM、含概要/时间线/建议 ────
r = teacher.get(f"/report/{sid}/export.csv")
check(fails, "058 CSV 导出 200", r.status_code == 200)
check(fails, "058 CSV Content-Type", "text/csv" in r.headers["Content-Type"])
check(fails, "058 CSV 附件文件名", f"report_{sid}.csv" in r.headers.get("Content-Disposition", ""))
text = r.get_data(as_text=True)
check(fails, "058 CSV 含 UTF-8 BOM", r.data[:3] == b"\xef\xbb\xbf")
check(fails, "058 CSV 含概要 Outcome", "Outcome" in text)
check(fails, "058 CSV 含时间线 event_id", "exp-1" in text)
check(fails, "058 CSV 含分数标签", "CMS learning score" in text)
check(fails, "058 CSV 含规则建议区", "Rule-based suggestions" in text)
check(fails, "058 CSV 导出写审计",
      any(a["action"] == "report_export_csv" for a in db.list_audit(1000)))

# ── 打印 HTML 导出（PDF 兜底）：可打印样式 + 关键区块 ──────────────
r = teacher.get(f"/report/{sid}/export.html")
html = r.get_data(as_text=True)
check(fails, "058 HTML 导出 200 且 text/html",
      r.status_code == 200 and "text/html" in r.headers["Content-Type"])
check(fails, "058 HTML 含打印样式 @media print", "@media print" in html)
check(fails, "058 HTML 含报告标题", "CMS Battle Report" in html)
check(fails, "058 HTML 含时间线表格", "Canonical Event Timeline" in html)
check(fails, "058 HTML 含响应时间表", "Blue Response Times" in html)
check(fails, "058 HTML 导出写审计",
      any(a["action"] == "report_export_print" for a in db.list_audit(1000)))

# ── 权限：参与学生可导出自己的会话，无关人员受限 ──────────────────
check(fails, "058 参与学生可导出 CSV",
      red.get(f"/report/{sid}/export.csv").status_code == 200)
db.create_user("nobody", "demo1234", "blue_team", "N")
nb = app.test_client()
nb.post("/login", data={"username": "nobody", "password": "demo1234"})
check(fails, "058 非参与学生导出被 403",
      nb.get(f"/report/{sid}/export.csv").status_code == 403)
check(fails, "058 非参与学生导出 HTML 被 403",
      nb.get(f"/report/{sid}/export.html").status_code == 403)
# 未登录被重定向到登录页（302）
anon = app.test_client()
check(fails, "058 未登录导出被重定向",
      anon.get(f"/report/{sid}/export.csv").status_code in (302, 401))

# 不存在会话 404
check(fails, "058 不存在会话 404",
      teacher.get("/report/999999/export.csv").status_code == 404)

print(f"\n[42] CMS-058 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
