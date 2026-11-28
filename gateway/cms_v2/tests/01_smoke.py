# -*- coding: utf-8 -*-
import os
import requests

BASE = os.environ.get("CMS_TEST_BASE", "http://127.0.0.1:5001")
s = requests.Session()

# 1. 根路径应 302 到登录页
r = s.get(BASE + "/", allow_redirects=False)
print("GET /            ->", r.status_code, r.headers.get("Location"))
assert r.status_code == 302 and "/login" in r.headers.get("Location", "")

# 2. 登录页可打开
r = s.get(BASE + "/login")
print("GET /login       ->", r.status_code)
assert r.status_code == 200

# 3. 未登录访问教师页应被拦到登录页
r = s.get(BASE + "/teacher", allow_redirects=False)
print("GET /teacher(匿名)->", r.status_code, r.headers.get("Location"))
assert r.status_code == 302 and "/login" in r.headers.get("Location", "")

# 4. 错误密码应停在登录页（200，非 302）
r = s.post(BASE + "/login", data={"username": "admin", "password": "wrong"}, allow_redirects=False)
print("POST /login 错密 ->", r.status_code)
assert r.status_code == 200

# 5. 正确密码登录 admin，应 302 到 /admin
r = s.post(BASE + "/login", data={"username": "admin", "password": "dreemar2026"}, allow_redirects=False)
print("POST /login admin->", r.status_code, r.headers.get("Location"))
assert r.status_code == 302 and r.headers.get("Location", "").endswith("/admin")

# 6. 登录后可打开 admin 面板
r = s.get(BASE + "/admin")
print("GET /admin       ->", r.status_code, "长度", len(r.text))
assert r.status_code == 200

# 7. 角色隔离：admin 访问 /red 应被 302 拦回
r = s.get(BASE + "/red", allow_redirects=False)
print("GET /red(admin)  ->", r.status_code, r.headers.get("Location"))
assert r.status_code == 302

# 8. 静态资源本地可达（无 CDN 检查）
r = s.get(BASE + "/static/socketio.min.js")
print("GET socketio.min ->", r.status_code, len(r.content), "bytes")
assert r.status_code == 200 and len(r.content) > 10000

print("\n全部冒烟断言通过")
