# -*- coding: utf-8 -*-
"""启动独立验收实例：隔离 SQLite 和本地预置五角色，不修改开发库。

仅供本机测试启动器调用，不是生产部署入口。
"""
import os
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import database as db

DB_PATH = Path(tempfile.mkdtemp(prefix="cms_online_regression_")) / "cms.db"
db.DB_PATH = DB_PATH
db.init_db()
for username, role in (("teacher1", "teacher"), ("red1", "red_team"),
                       ("blue1", "blue_team"), ("rogue1", "rogue_admin")):
    db.create_user(username, "demo1234", role, username)
import app as appmod

if __name__ == "__main__":
    port = int(os.environ.get("CMS_REGRESSION_PORT", "5057"))
    appmod.socketio.start_background_task(appmod.score_ticker)
    appmod.socketio.start_background_task(appmod.timer_ticker)
    appmod.socketio.start_background_task(appmod.instruction_ticker)
    appmod.socketio.start_background_task(appmod.ari_ticker)
    print(f"ISOLATED_REGRESSION_DATABASE={DB_PATH}", flush=True)
    appmod.socketio.run(appmod.app, host="127.0.0.1", port=port, debug=False,
                        use_reloader=False, allow_unsafe_werkzeug=True)
