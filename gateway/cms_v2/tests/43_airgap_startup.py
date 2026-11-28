# -*- coding: utf-8 -*-
"""43 — CMS-060 气隙自托管：依赖可导入、本地资产就位、数据库可离线初始化、无云依赖。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

BASE = Path(__file__).resolve().parent.parent
fails = []

# ── 依赖可离线导入（气隙核心栈）──────────────────────────────────
try:
    import flask, flask_socketio, flask_bcrypt, simple_websocket, requests  # noqa
    check(fails, "060 核心依赖可导入(气隙)", True)
except ImportError as e:
    check(fails, f"060 缺失依赖 {e.name}", False)

# ── 本地前端资产（无 CDN）：socket.io 客户端必须本地存在 ────────────
check(fails, "060 本地 socket.io 客户端(无 CDN)",
      (BASE / "static" / "socketio.min.js").exists())

# ── 模板引用均为本地资源，不引用 http(s) 外链脚本/样式 ─────────────
external_refs = []
for tpl in (BASE / "templates").rglob("*.html"):
    text = tpl.read_text(encoding="utf-8")
    for line in text.splitlines():
        low = line.lower()
        if ("<script" in low or "<link" in low) and "http" in low \
                and "cdn" in low or "cdn." in low:
            external_refs.append((tpl.name, line.strip()[:60]))
check(fails, "060 模板无 CDN 外链(气隙)", len(external_refs) == 0)

# ── 数据库可在临时目录离线初始化（全新、无网络）─────────────────────
import database as db
import tempfile
db.DB_PATH = Path(tempfile.mkdtemp()) / "airgap.db"
db.init_db()
check(fails, "060 全新库离线初始化成功",
      db.get_user_by_username("admin") is not None)

# ── 五角色账号可离线创建并登录（无外部认证）────────────────────────
app, _db = bootstrap()
clients = make_clients(app)
teacher = clients["teacher"]
sid = teacher.post("/api/sessions", json={"name": "Airgap"}).get_json()["session_id"]
check(fails, "060 离线创建会话成功", bool(sid))

# ── 配置驱动（映射/端口/时区/保留均入库，非硬编码外部服务）──────────
cfg_keys = {c["key"] for c in db.list_config()}
check(fails, "060 配置含时区/保留等(自托管配置)",
      "local_timezone" in cfg_keys and "retention_days" in cfg_keys)

print(f"\n[43] CMS-060 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
