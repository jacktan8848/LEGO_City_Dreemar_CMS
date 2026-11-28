# -*- coding: utf-8 -*-
"""19 — CMS-011 三档难度 profile：默认参数、切换应用 profile、切换留痕。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import session_state as sm

app, db = bootstrap()
clients = make_clients(app)
teacher = clients["teacher"]
fails = []

# ── 纯函数层：三档 profile 存在且参数不同 ─────────────────────────
for level in ("easy", "medium", "hard"):
    p = sm.get_difficulty_profile(level)
    check(fails, f"011 profile[{level}] 含完整参数",
          all(k in p for k in ("tick_interval_seconds", "max_simultaneous_targets",
                               "tools_per_team", "security_strength", "recovery_speed",
                               "hint_budget", "default_severity")))
check(fails, "011 难度越高工具越少",
      sm.DIFFICULTY_PROFILES["easy"]["tools_per_team"]
      > sm.DIFFICULTY_PROFILES["hard"]["tools_per_team"])
check(fails, "011 难度越高同时靶标越多",
      sm.DIFFICULTY_PROFILES["hard"]["max_simultaneous_targets"]
      > sm.DIFFICULTY_PROFILES["easy"]["max_simultaneous_targets"])
check(fails, "011 与既有 tick 间隔一致(easy=10/medium=5/hard=3)",
      (sm.DIFFICULTY_PROFILES["easy"]["tick_interval_seconds"] == 10
       and sm.DIFFICULTY_PROFILES["medium"]["tick_interval_seconds"] == 5
       and sm.DIFFICULTY_PROFILES["hard"]["tick_interval_seconds"] == 3))

# ── 创建会话时按难度应用 profile 默认值 ───────────────────────────
r = teacher.post("/api/sessions", json={"name": "Hard Drill", "difficulty": "hard"})
sid = r.get_json()["session_id"]
sess = db.get_session(sid)
hp = sm.DIFFICULTY_PROFILES["hard"]
check(fails, "011 hard 会话默认同时靶标", sess["max_simultaneous_targets"] == hp["max_simultaneous_targets"])
check(fails, "011 hard 会话默认工具数", sess["tools_per_team"] == hp["tools_per_team"])
check(fails, "011 hard 会话默认安防强度", sess["security_strength"] == hp["security_strength"])
check(fails, "011 hard 会话默认提示预算", sess["hint_budget"] == hp["hint_budget"])

# easy 档对照
sid_e = teacher.post("/api/sessions", json={"name": "Easy Drill", "difficulty": "easy"}).get_json()["session_id"]
ep = sm.DIFFICULTY_PROFILES["easy"]
check(fails, "011 easy 会话默认工具数", db.get_session(sid_e)["tools_per_team"] == ep["tools_per_team"])

# ── 会中切换难度并 apply_profile，参数随之变化且留痕 ─────────────
r = teacher.post(f"/api/sessions/{sid}/difficulty",
                 json={"difficulty": "easy", "apply_profile": True})
check(fails, "011 切换难度 200", r.status_code == 200 and r.get_json()["applied"] is not None)
sess = db.get_session(sid)
check(fails, "011 切换后难度=easy", sess["difficulty"] == "easy")
check(fails, "011 profile 参数已应用",
      sess["tools_per_team"] == ep["tools_per_team"]
      and sess["security_strength"] == ep["security_strength"])
check(fails, "011 难度切换写审计",
      any(a["action"] == "difficulty_change" for a in db.list_audit(500)))

# 不带 apply_profile：仅改难度，不动参数
sid_m = teacher.post("/api/sessions", json={"name": "M", "difficulty": "medium"}).get_json()["session_id"]
before_tools = db.get_session(sid_m)["tools_per_team"]
teacher.post(f"/api/sessions/{sid_m}/difficulty", json={"difficulty": "hard"})
check(fails, "011 不应用 profile 时工具数不变",
      db.get_session(sid_m)["tools_per_team"] == before_tools)
check(fails, "011 非法难度拒绝", not teacher.post(
    f"/api/sessions/{sid_m}/difficulty", json={"difficulty": "insane"}).get_json()["ok"])

print(f"\n[19] CMS-011 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
