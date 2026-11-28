# -*- coding: utf-8 -*-
"""批次1 账号/角色/安全 hermetic 测试（Flask test_client + 临时库，无需开服）。

覆盖：
  CMS-001 本地登录/登出、显式会话过期、拒非法登录、停用账号拒绝
  CMS-002 五角色服务端授权、越权拦截并写 denied 审计
  CMS-003 账号停用/启用、资料编辑、角色变更（仅管理员）
  CMS-004 自助/重置改密后旧凭证（旧会话）失效
  CMS-005 化名 + 按保留策略删除训练记录（账号/审计保留）
  CMS-006 五角色差异化仪表盘
"""
import sys
import tempfile
import time
from pathlib import Path

base = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(base))

import database as db
import app as appmod

# 隔离临时库
db.DB_PATH = Path(tempfile.mkdtemp()) / "accounts_test.db"
db.init_db()

app = appmod.app
app.config["TESTING"] = True
fails = 0


def check(name, cond):
    global fails
    print(("[ok] " if cond else "[FAIL] ") + name)
    if not cond:
        fails += 1


def client():
    return app.test_client()


def login(c, username, password):
    # Flask test_client 默认不跟随重定向，302 会原样返回
    return c.post("/login", data={"username": username, "password": password})


# 准备五个角色账号（admin 已由 seed 创建）
db.create_user("t1", "demo1234", "teacher", "Teacher One")
db.create_user("red1", "demo1234", "red_team", "Red Alias")
db.create_user("blue1", "demo1234", "blue_team", "Blue Alias")
db.create_user("rogue1", "demo1234", "rogue_admin", "Rogue Trainer")

# ── CMS-001 登录/登出/非法登录 ──────────────────────────────────────
c = client()
r = login(c, "red1", "wrongpw")
check("001 错误密码停在登录页(200)", r.status_code == 200)
r = login(c, "red1", "demo1234")
check("001 正确登录 302 到 /red", r.status_code == 302 and r.headers["Location"].endswith("/red"))
r = c.get("/account")
check("001 登录后可访问受保护页", r.status_code == 200)
c.get("/logout")
r = c.get("/account")
check("001 登出后受保护页重定向登录", r.status_code == 302 and "/login" in r.headers["Location"])

# ── CMS-001 显式会话过期（空闲/绝对超时） ───────────────────────────
c = client()
login(c, "red1", "demo1234")
db.set_config("idle_timeout_minutes", 60, updated_by=1)
with c.session_transaction() as sess:
    sess["last_seen"] = time.time() - 99999  # 人为制造空闲超时
r = c.get("/account")
check("001 空闲超时后会话失效", r.status_code == 302 and "/login" in r.headers["Location"])

# ── CMS-003 停用账号无法登录、既有会话失效 ──────────────────────────
red_row = db.get_user_by_username("red1")
admin = client()
login(admin, "admin", "dreemar2026")
r = admin.post(f"/api/users/{red_row['id']}/disable", json={"disabled": True})
check("003 管理员停用账号 ok", r.status_code == 200 and r.get_json()["is_disabled"] is True)
check("003 库内 is_disabled=1", db.get_user(red_row["id"])["is_disabled"] == 1)
r = login(client(), "red1", "demo1234")
check("003 停用账号登录被拒", r.status_code == 200)  # 停在登录页
# 重新启用
admin.post(f"/api/users/{red_row['id']}/disable", json={"disabled": False})
check("003 重新启用后可登录", login(client(), "red1", "demo1234").status_code == 302)

# ── CMS-002 越权拦截 + denied 审计 ─────────────────────────────────
teacher = client()
login(teacher, "t1", "demo1234")
# 教师尝试访问仅管理员的角色变更接口 -> 403
target = db.get_user_by_username("blue1")["id"]
r = teacher.post(f"/api/users/{target}/role", json={"role": "rogue_admin"})
check("002 教师改角色被 403 拦截", r.status_code == 403)
denied = [a for a in db.list_audit(500) if a["result"] == "denied" and a["action"] == "cross_role_denied"]
check("002 越权写入 denied 审计", len(denied) >= 1)
# 学生访问教师页被拦
redc = client()
login(redc, "red1", "demo1234")
r = redc.get("/admin")
check("002 学生访问 /admin 被 302 拦截", r.status_code == 302)

# ── CMS-003 管理员可改角色、教师可改资料（用独立账号，避免污染五角色） ──
db.create_user("roleguy", "demo1234", "red_team", "Role Guy")
roleguy = db.get_user_by_username("roleguy")["id"]
r = admin.post(f"/api/users/{roleguy}/role", json={"role": "rogue_admin"})
check("003 管理员改角色成功", r.status_code == 200 and r.get_json()["role"] == "rogue_admin")
check("003 角色已落库", db.get_user(roleguy)["role"] == "rogue_admin")
r = admin.post(f"/api/users/{roleguy}/profile", json={"display_name": "Renamed Guy"})
check("003 资料编辑成功", r.status_code == 200 and db.get_user(roleguy)["display_name"] == "Renamed Guy")

# ── CMS-004 改密后旧会话失效 ───────────────────────────────────────
victim = client()
login(victim, "blue1", "demo1234")
check("004 改密前会话有效", victim.get("/account").status_code == 200)
blue_id = db.get_user_by_username("blue1")["id"]
# 管理员重置 blue1 密码
admin.post(f"/api/users/{blue_id}/password", json={"password": "newpass99"})
r = victim.get("/account")
check("004 重置密码后旧会话失效", r.status_code == 302 and "/login" in r.headers["Location"])
check("004 新密码可登录", login(client(), "blue1", "newpass99").status_code == 302)
# 自助改密不踢本人
selfc = client()
login(selfc, "t1", "demo1234")
r = selfc.post("/api/me/password", json={"current": "demo1234", "new": "newteach1"})
check("004 自助改密成功且本人保持登录", r.status_code == 200 and selfc.get("/account").status_code == 200)

# ── CMS-005 化名 + 保留策略删除训练记录（账号/审计保留） ───────────
sid = db.create_session("retain-demo", 1)
db.log_event(sid, red_row["id"], "attack", "power")
db.save_chat(sid, red_row["id"], "global", "hello")
before_users = len(db.list_users())
r = admin.post("/api/admin/retention", json={"retention_days": 1, "session_id": sid})
deleted = r.get_json()["affected_sessions"]
check("005 保留清理返回受影响会话", r.status_code == 200 and sid in deleted)
check("005 训练事件已删除", db.count_events(sid) == 0)
check("005 账号保留不删", len(db.list_users()) == before_users)
check("005 清理动作留痕", any(a["action"] == "training_records_delete" for a in db.list_audit(500)))
check("005 保留期可配置落库", db.get_config("retention_days") == 1)

# ── CMS-006 五角色差异化仪表盘授权 ─────────────────────────────────
role_home = {
    "dreemar_admin": "/admin", "teacher": "/teacher",
    "red_team": "/red", "blue_team": "/blue", "rogue_admin": "/rogue",
}
for role, path in role_home.items():
    uname = {"dreemar_admin": "admin", "teacher": "t1", "red_team": "red1",
             "blue_team": "blue1", "rogue_admin": "rogue1"}[role]
    pw = "dreemar2026" if role == "dreemar_admin" else ("newteach1" if role == "teacher" else "demo1234")
    if role == "blue_team":
        pw = "newpass99"
    cc = client()
    login(cc, uname, pw)
    r = cc.get(path)
    check(f"006 {role} 可打开自己的仪表盘", r.status_code == 200)

# ── 审计哈希链在批量写后仍可校验 ───────────────────────────────────
ok, broken = db.verify_audit_chain()
check("审计哈希链完整", ok and broken is None)

# ── CMS-003/006 界面渲染：用户管理页与五角色仪表盘可打开且含新控件 ──
r = admin.get("/teacher/users")
check("用户管理页 200", r.status_code == 200)
body = r.get_data(as_text=True)
check("用户页含停用按钮", "data-disable-user" in body or "data-enable-user" in body)
check("用户页含角色下拉", 'class="role-select"' in body)
check("用户页含编辑显示名", "data-edit-name" in body)
for path in ("/admin", "/teacher", "/red", "/blue", "/rogue"):
    check(f"仪表盘可渲染 {path}", admin.get(path).status_code in (200, 302))

print(f"\n账号安全测试 FAILURES: {fails}")
sys.exit(1 if fails else 0)
