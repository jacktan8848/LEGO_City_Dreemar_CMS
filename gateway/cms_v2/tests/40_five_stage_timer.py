# -*- coding: utf-8 -*-
"""40 — CMS-055 可选五段计时：默认关闭、按进度升档、不覆盖蓝方有效清除。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import app as appmod
import five_stage

app, db = bootstrap()
clients = make_clients(app)
teacher, red, blue = clients["teacher"], clients["red"], clients["blue"]
fails = []

red_id = db.get_user_by_username("red1")["id"]
blue_id = db.get_user_by_username("blue1")["id"]

# ── 纯函数：target_stage 按时间占比升档（五段阈值）─────────────────
check(fails, "055 进度 0% → stage 1", five_stage.target_stage(0, 100) == 1)
check(fails, "055 进度 25% → stage 2", five_stage.target_stage(25, 100) == 2)
check(fails, "055 进度 45% → stage 3", five_stage.target_stage(45, 100) == 3)
check(fails, "055 进度 65% → stage 4", five_stage.target_stage(65, 100) == 4)
check(fails, "055 进度 90% → stage 5", five_stage.target_stage(90, 100) == 5)
check(fails, "055 无计划时长 → stage 1(安全默认)",
      five_stage.target_stage(50, 0) == 1)
# 超出 100% 截断到 stage 5
check(fails, "055 进度>100% 截断 stage 5", five_stage.target_stage(200, 100) == 5)

# ── 不覆盖蓝方有效清除：无活跃攻击时 stage 封顶（喘息上限）──────────
sess = {"id": 1}
cleared_state = {"active_attack": None}
active_state = {"active_attack": "power"}
# 高进度（应到 5）但已被蓝方清除 → 封顶 ≤3，不越权复活攻击
check(fails, "055 蓝方已清除时 stage 封顶(≤3)",
      five_stage.effective_stage(sess, cleared_state, 95, 100) <= 3)
# 仍有活跃攻击 → 正常升档到 5
check(fails, "055 活跃攻击时正常升到 stage 5",
      five_stage.effective_stage(sess, active_state, 95, 100) == 5)

# ── 端点：默认关闭，开启后返回 stage，写审计 ──────────────────────
sid = teacher.post("/api/sessions",
                   json={"name": "FiveStage", "time_limit_minutes": 10}
                   ).get_json()["session_id"]
db.assign_participant(sid, red_id, "red")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})

r = teacher.get(f"/api/sessions/{sid}/five_stage").get_json()
check(fails, "055 默认关闭(enabled=False)", r["enabled"] is False and r["stage"] is None)

# 开启
r = teacher.post(f"/api/sessions/{sid}/five_stage", json={"enabled": True}).get_json()
check(fails, "055 开启后 enabled=True", r["enabled"] is True)
check(fails, "055 开启写审计",
      any(a["action"] == "five_stage_toggle" for a in db.list_audit(1000)))
# 刚开始（elapsed≈0）→ stage 1
check(fails, "055 开启后返回当前 stage", isinstance(r["stage"], int) and r["stage"] >= 1)
# 关闭后 stage 回到 None
r = teacher.post(f"/api/sessions/{sid}/five_stage", json={"enabled": False}).get_json()
check(fails, "055 关闭后 stage=None", r["enabled"] is False and r["stage"] is None)
# 学生无权开关
check(fails, "055 学生开关被 403",
      red.post(f"/api/sessions/{sid}/five_stage",
               json={"enabled": True}).status_code == 403)

print(f"\n[40] CMS-055 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
