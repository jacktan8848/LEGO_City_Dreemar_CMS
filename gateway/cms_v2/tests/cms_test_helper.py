# -*- coding: utf-8 -*-
"""批次2+ 测试共享工具：隔离临时库 + Flask test_client + 登录助手。"""
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import database as db
import app as appmod


def bootstrap():
    """初始化隔离临时库与测试客户端，返回 (app, db, helpers)。"""
    db.DB_PATH = Path(tempfile.mkdtemp()) / "cms_b2_test.db"
    db.init_db()
    app = appmod.app
    app.config["TESTING"] = True
    return app, db


def make_clients(app):
    """创建五角色账号并返回 {role: logged_in_test_client}。"""
    db.create_user("t1", "demo1234", "teacher", "Teacher")
    db.create_user("red1", "demo1234", "red_team", "Red")
    db.create_user("blue1", "demo1234", "blue_team", "Blue")
    db.create_user("rogue1", "demo1234", "rogue_admin", "Rogue")
    clients = {}
    creds = {
        "admin": ("admin", "dreemar2026"),
        "teacher": ("t1", "demo1234"),
        "red": ("red1", "demo1234"),
        "blue": ("blue1", "demo1234"),
        "rogue": ("rogue1", "demo1234"),
    }
    for key, (u, p) in creds.items():
        c = app.test_client()
        c.post("/login", data={"username": u, "password": p})
        clients[key] = c
    return clients


def check(fails, name, cond):
    print(("[ok] " if cond else "[FAIL] ") + name)
    if not cond:
        fails.append(name)
    return cond
