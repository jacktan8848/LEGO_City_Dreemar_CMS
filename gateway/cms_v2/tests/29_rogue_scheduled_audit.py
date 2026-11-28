# -*- coding: utf-8 -*-
"""29 — CMS-035 定时指令：调度、到期投递到对应频道、取消、全程审计。"""
import sys
from datetime import datetime, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check

app, db = bootstrap()
clients = make_clients(app)
teacher, rogue, red, blue = (clients["teacher"], clients["rogue"],
                             clients["red"], clients["blue"])
fails = []

sid = teacher.post("/api/sessions", json={"name": "Scheduled"}).get_json()["session_id"]
red_id = db.get_user_by_username("red1")["id"]
blue_id = db.get_user_by_username("blue1")["id"]
db.assign_participant(sid, red_id, "red")
db.assign_participant(sid, blue_id, "blue")
teacher.post(f"/api/sessions/{sid}/status", json={"status": "active"})

rogue_user = db.get_user_by_username("rogue1")


def schedule(team, text, delay):
    return rogue.post(f"/api/sessions/{sid}/instructions",
                      json={"team": team, "text": text, "delay_seconds": delay})


# ── 调度三条指令：red / blue / global ─────────────────────────────
past = (datetime.now() - timedelta(seconds=5)).strftime("%Y-%m-%d %H:%M:%S")
future = (datetime.now() + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")

r = rogue.post(f"/api/sessions/{sid}/instructions",
               json={"team": "red", "text": "RED move now", "run_at": past})
check(fails, "035 调度 red 指令成功", r.status_code == 200 and r.get_json()["ok"])
red_instr = r.get_json()["instruction_id"]

r = rogue.post(f"/api/sessions/{sid}/instructions",
               json={"team": "blue", "text": "BLUE defend P3", "run_at": past})
blue_instr = r.get_json()["instruction_id"]
check(fails, "035 调度 blue 指令成功", r.status_code == 200 and blue_instr)

r = schedule("global", "GLOBAL city alert", -5)
global_instr = r.get_json()["instruction_id"]
check(fails, "035 delay_seconds 相对时间调度成功", r.status_code == 200 and global_instr)

# 未来指令（不应被到期处理）
r = rogue.post(f"/api/sessions/{sid}/instructions",
               json={"team": "red", "text": "LATER instruction", "run_at": future})
later_instr = r.get_json()["instruction_id"]
check(fails, "035 未来指令调度成功", r.status_code == 200 and later_instr)

# 调度全部写审计
sched_audit = [a for a in db.list_audit(1000) if a["action"] == "instruction_schedule"]
check(fails, "035 调度写 instruction_schedule 审计", len(sched_audit) >= 4)

# 列出待发指令
r = rogue.get(f"/api/sessions/{sid}/instructions")
check(fails, "035 列出定时指令", r.status_code == 200 and
      len(r.get_json()["instructions"]) >= 4)

# 非法 team / 空文本被拒
r = rogue.post(f"/api/sessions/{sid}/instructions",
               json={"team": "green", "text": "x", "delay_seconds": 1})
check(fails, "035 非法 team 被拒", r.status_code == 200 and not r.get_json()["ok"])
r = rogue.post(f"/api/sessions/{sid}/instructions",
               json={"team": "red", "text": "  ", "delay_seconds": 1})
check(fails, "035 空文本被拒", r.status_code == 200 and not r.get_json()["ok"])

# ── 到期处理：仅 past 的三条投递，future 保留 ─────────────────────
import app as appmod
processed = appmod.process_due_instructions()
check(fails, "035 到期处理返回 3 条", set([red_instr, blue_instr, global_instr]).issubset(set(processed)))
check(fails, "035 未来指令未被处理", later_instr not in processed)

# 频道隔离：red 消息只在 red 频道，blue 在 blue，global 在 global
red_chat = db.recent_chat(sid, ["red"])
blue_chat = db.recent_chat(sid, ["blue"])
global_chat = db.recent_chat(sid, ["global"])
check(fails, "035 red 指令进 red 频道",
      any("RED move now" in c["message"] for c in red_chat))
check(fails, "035 blue 指令进 blue 频道",
      any("BLUE defend P3" in c["message"] for c in blue_chat))
check(fails, "035 global 指令进 global 频道",
      any("GLOBAL city alert" in c["message"] for c in global_chat))
# 隔离性：red 频道不出现 blue/global 内容
check(fails, "035 频道隔离 red 不含 blue 内容",
      not any("BLUE defend P3" in c["message"] for c in red_chat))
check(fails, "035 频道隔离 red 不含 global 内容",
      not any("GLOBAL city alert" in c["message"] for c in red_chat))
# 投递消息带 [SCHEDULED] 前缀
check(fails, "035 投递消息带 [SCHEDULED] 前缀",
      any(c["message"].startswith("[SCHEDULED]") for c in red_chat))

# 投递写审计 + 指令标记 done
deliv_audit = [a for a in db.list_audit(1000) if a["action"] == "instruction_delivered"]
check(fails, "035 投递写 instruction_delivered 审计", len(deliv_audit) >= 3)
check(fails, "035 已投递指令标记 done",
      db.get_scheduled_instruction(red_instr)["done"] == 1)
# 幂等：再次处理不重复投递
second = appmod.process_due_instructions()
check(fails, "035 重复处理不重复投递(幂等)", red_instr not in second)

# ── 取消未来指令 ─────────────────────────────────────────────────
r = rogue.post(f"/api/instructions/{later_instr}/cancel")
check(fails, "035 取消指令成功", r.status_code == 200 and r.get_json()["ok"])
check(fails, "035 取消写 instruction_cancel 审计",
      any(a["action"] == "instruction_cancel" for a in db.list_audit(1000)))
check(fails, "035 取消后不再到期投递",
      appmod.process_due_instructions().count(later_instr) == 0)

# ── 角色限制：红/蓝队不能调度指令 ────────────────────────────────
r = red.post(f"/api/sessions/{sid}/instructions",
             json={"team": "red", "text": "self", "delay_seconds": 1})
check(fails, "035 红队调度被拒(403/302)", r.status_code in (403, 302))
r = blue.post(f"/api/instructions/{red_instr}/cancel")
check(fails, "035 蓝队取消被拒(403/302)", r.status_code in (403, 302))

print(f"\n[29] CMS-035 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
