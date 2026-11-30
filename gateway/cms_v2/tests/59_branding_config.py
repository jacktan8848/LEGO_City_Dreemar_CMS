# -*- coding: utf-8 -*-
"""59 — CMS-063 软件标题可配置：默认 Techtroplois、页面标题渲染、管理员改写即生效。

背景：客户 2026-11-30 要求把 CMS 软件标题改为 Techtroplois。本测试锁定：
  1. m015 迁移播种了 app_title 默认值；
  2. 页面的 <title> 与可见软件名位置使用该配置；
  3. 管理员通过 /api/admin/config 改写后立即生效（不必改代码重新部署）；
  4. 改写写审计日志；
  5. 除软件名外，页面文案（Red Team / Blue Team 等）保持原样不被改动。

注意：本测试只覆盖「软件标题」，不涉及 Red Team → Attackers 的改名需求。
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

BASE = Path(__file__).resolve().parent.parent
app, db = bootstrap()
clients = make_clients(app)
admin, teacher = clients["admin"], clients["teacher"]
fails = []

# ── 默认配置已播种 ──────────────────────────────────────────────────
check(fails, "059 app_title 默认 Techtroplois",
      db.get_config("app_title") == "Techtroplois")

# ── 登录页：软件名出现在标题和 logo 上 ──────────────────────────────
html = admin.get("/login").get_data(as_text=True)
check(fails, "059 登录页标题含 Techtroplois", "Techtroplois" in html)
check(fails, "059 登录页 logo 是软件名",
      re.search(r'<div class="login-logo">\s*Techtroplois\s*</div>', html) is not None)

# ── 各角色页面标题 ──────────────────────────────────────────────────
# 原本就带软件名的页面 → 换成新软件名
software_named = {
    teacher: ["/teacher/sessions", "/teacher/users",
              "/teacher/operations", "/teacher/placements"],
    admin: ["/admin", "/admin/operations", "/account"],
}
for client, paths in software_named.items():
    for path in paths:
        r = client.get(path)
        body = r.get_data(as_text=True)
        m = re.search(r"<title>(.*?)</title>", body, re.S)
        title = m.group(1).strip() if m else ""
        check(fails, f"059 {path} 标题含 Techtroplois",
              r.status_code == 200 and "Techtroplois" in title)

# 原本不含软件名的角色页标题 → 保持原样（只改软件名，不动角色标签）
untouched = {
    teacher: ("/teacher", "Teacher — Live Session Dashboard"),
    clients["red"]: ("/red", "Red Team Workspace — Attack Tasks"),
    clients["blue"]: ("/blue", "Blue Team Workspace — Defence Tasks"),
    clients["rogue"]: ("/rogue", "Scenario Controller — Console"),
}
for client, (path, expected) in untouched.items():
    r = client.get(path)
    body = r.get_data(as_text=True)
    m = re.search(r"<title>(.*?)</title>", body, re.S)
    title = m.group(1).strip() if m else ""
    check(fails, f"059 {path} 角色页标题保持原样", title == expected)

# ── 导航品牌区显示软件名 ────────────────────────────────────────────
body = teacher.get("/teacher").get_data(as_text=True)
check(fails, "059 导航品牌区显示软件名",
      re.search(r'<div class="brand">\s*Techtroplois', body) is not None)

# ── 管理员改写标题后立即生效 ────────────────────────────────────────
r = admin.post("/api/admin/config",
               json={"key": "app_title", "value": "Renamed Console", "is_secret": False})
check(fails, "059 管理员可改写 app_title", r.status_code == 200 and r.get_json().get("ok"))
body = admin.get("/login").get_data(as_text=True)
check(fails, "059 改写后登录页立即生效", "Renamed Console" in body)
body = teacher.get("/teacher").get_data(as_text=True)
check(fails, "059 改写后教师页立即生效", "Renamed Console" in body)

# ── 改写写审计 ──────────────────────────────────────────────────────
audits = [a for a in db.list_audit(1000) if a["action"] == "config_update"]
check(fails, "059 标题改写写审计",
      any("app_title" in (a["detail"] or "") for a in audits))

# ── 改回默认值 ──────────────────────────────────────────────────────
admin.post("/api/admin/config",
           json={"key": "app_title", "value": "Techtroplois", "is_secret": False})
body = admin.get("/login").get_data(as_text=True)
check(fails, "059 可改回 Techtroplois", "Techtroplois" in body)

# ── 除软件名外，页面文案未被改动 ────────────────────────────────────
red_html = clients["red"].get("/red").get_data(as_text=True)
check(fails, "059 Red Team 文案未被改动",
      "Red Team" in red_html and "Attackers" not in red_html)
blue_html = clients["blue"].get("/blue").get_data(as_text=True)
check(fails, "059 Blue Team 文案未被改动",
      "Blue Team" in blue_html and "Cyber Team" not in blue_html)
check(fails, "059 登录页副标题保持原文",
      "CYBER WAR GAMES · CLASSROOM CONSOLE" in admin.get("/login").get_data(as_text=True))

# ── 源码无硬编码旧软件名 ────────────────────────────────────────────
hardcoded = []
for template in (BASE / "templates").rglob("*.html"):
    text = template.read_text(encoding="utf-8")
    if "Lego City Training" in text:
        hardcoded.append(template.name)
check(fails, "059 模板无硬编码旧软件名", not hardcoded)

print(f"\n[59] CMS-063 软件标题 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
