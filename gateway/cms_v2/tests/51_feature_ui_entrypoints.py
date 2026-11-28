# -*- coding: utf-8 -*-
"""51 — B 类后端功能 UI 入口：角色页面渲染、按钮、数据可见及权限。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
admin, teacher, red, blue, rogue = (clients[k] for k in
                                    ("admin", "teacher", "red", "blue", "rogue"))
fails = []

# 管理员操作台：五组管理入口与脱敏配置实际可见。
admin.post("/api/admin/config", json={"key": "ui_secret", "value": "do-not-display",
                                      "is_secret": True})
admin.post("/api/admin/backup", json={})
r = admin.get("/admin/operations")
html = r.get_data(as_text=True)
check(fails, "管理员操作台 200", r.status_code == 200)
for label, token in (("备份", 'id="create-backup"'), ("恢复", "data-restore") ,
                     ("诊断刷新", 'id="refresh-diagnostics"'),
                     ("配置", 'id="config-form"'),
                     ("审计校验", 'id="verify-audit"'),
                     ("审计导出", "/api/admin/audit/export"),
                     ("ARI 占位", 'id="ari-test-form"')):
    check(fails, f"管理员 UI 含{label}", token in html)
check(fails, "管理员 UI 密项不回显", "do-not-display" not in html)
check(fails, "教师不能进入管理员操作台", teacher.get("/admin/operations").status_code == 302)
check(fails, "红队不能进入管理员操作台", red.get("/admin/operations").status_code == 302)

# 创建会话、加入学生、发布简报与公告字段，供各角色页面验证。
sid = teacher.post("/api/sessions", json={"name": "UI Entrypoints"}).get_json()["session_id"]
for username, team in (("red1", "red"), ("blue1", "blue")):
    db.assign_participant(sid, db.get_user_by_username(username)["id"], team)
teacher.post(f"/api/sessions/{sid}/briefing/red",
             json={"objectives": ["UI visible objective"], "sectors": ["P1"]})
teacher.post(f"/api/sessions/{sid}/briefing/blue",
             json={"objectives": ["UI visible defence"], "sectors": ["W1"]})
teacher.post("/api/bulletin_fields", json={"field_key": "ui_news", "headline": "UI News"})

r = teacher.get(f"/teacher/operations?session_id={sid}")
html = r.get_data(as_text=True)
check(fails, "教师工具页 200", r.status_code == 200)
for label, token in (("监督", 'id="oversight-rows"'), ("战斗总览", 'id="battle-sites"'),
                     ("五段计时", 'id="toggle-five-stage"'),
                     ("定时指令", 'id="instruction-form"'),
                     ("公告字段", 'id="bulletin-form"'),
                     ("计分规则只读", "TEACHER READ ONLY")):
    check(fails, f"教师 UI 含{label}", token in html)
check(fails, "教师页显示已存公告", "UI News" in html)
check(fails, "Rogue 不能进入教师工具页", rogue.get("/teacher/operations").status_code == 302)

# 管理员可在教师工具页编辑计分规则，且导航可到系统操作台。
r = admin.get(f"/teacher/operations?session_id={sid}")
html = r.get_data(as_text=True)
check(fails, "管理员计分规则编辑按钮可见", "data-edit-rule" in html)
check(fails, "管理员导航含操作台", "/admin/operations" in admin.get("/admin").get_data(as_text=True))

# 报告：所有参与角色可导出；教师可复算、批注。
for label, client in (("教师", teacher), ("红队参与者", red), ("蓝队参与者", blue)):
    r = client.get(f"/report/{sid}")
    html = r.get_data(as_text=True)
    check(fails, f"{label}报告页 200", r.status_code == 200)
    check(fails, f"{label}报告含 CSV 导出", f"/report/{sid}/export.csv" in html)
    check(fails, f"{label}报告含打印入口", f"/report/{sid}/export.html" in html)
check(fails, "报告含复算按钮", 'id="recompute-scores"' in teacher.get(f"/report/{sid}").get_data(as_text=True))
check(fails, "报告含事故批注按钮", "data-annotate-event" in teacher.get(f"/report/{sid}").get_data(as_text=True))

# 红/蓝简报与私聊实际出现在工作台；空线程可读以支持首次私聊。
r = red.get("/red")
html = r.get_data(as_text=True)
check(fails, "红队显示结构化简报", "UI visible objective" in html)
check(fails, "红队含私聊控件", 'id="direct-form"' in html and 'id="direct-peer"' in html)
check(fails, "红队不能看到蓝队简报", "UI visible defence" not in html)
check(fails, "蓝队显示结构化简报", "UI visible defence" in blue.get("/blue").get_data(as_text=True))
teacher_id = db.get_user_by_username("t1")["id"]
teacher.post(f"/api/sessions/{sid}/direct_message",
             json={"recipient_id": db.get_user_by_username("red1")["id"], "message": "Private UI message"})
check(fails, "学生可读取与教师的私聊线程",
      red.get(f"/api/sessions/{sid}/direct_messages/{teacher_id}").status_code == 200)

# 会话模板下拉和 Rogue 定时指令面板。
r = teacher.get("/teacher/sessions")
check(fails, "创建会话含模板下拉", 'id="new-session-template"' in r.get_data(as_text=True))
check(fails, "Rogue 含定时指令面板", 'id="rogue-instruction-form"' in rogue.get("/rogue").get_data(as_text=True))

print(f"\n[51] UI ENTRYPOINTS FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
