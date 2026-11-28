# -*- coding: utf-8 -*-
"""21 — CMS-014 攻击频率/强度/突发条件参数 + 五 AR 点位固定约束。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cms_test_helper import bootstrap, make_clients, check
import session_state as sm

app, db = bootstrap()
clients = make_clients(app)
teacher = clients["teacher"]
fails = []

sid = teacher.post("/api/sessions", json={"name": "Params"}).get_json()["session_id"]

# 会中更新扩展参数
r = teacher.post(f"/api/sessions/{sid}/params", json={
    "attack_frequency": "high", "attack_strength": "high",
    "complication_trigger": "network_outage", "scenario_type": "MIXED",
    "planned_red": 6, "planned_blue": 4,
})
check(fails, "14 参数更新 200", r.status_code == 200 and r.get_json()["ok"])
sess = db.get_session(sid)
check(fails, "14 攻击频率 high", sess["attack_frequency"] == "high")
check(fails, "14 攻击强度 high", sess["attack_strength"] == "high")
check(fails, "14 突发条件 network_outage", sess["complication_trigger"] == "network_outage")
check(fails, "14 场景类型 MIXED", sess["scenario_type"] == "MIXED")
check(fails, "14 计划人数更新", sess["planned_red"] == 6 and sess["planned_blue"] == 4)

# 非法枚举拒绝
r = teacher.post(f"/api/sessions/{sid}/params", json={"attack_frequency": "extreme"})
check(fails, "14 非法频率拒绝", r.status_code == 200 and not r.get_json()["ok"])
r = teacher.post(f"/api/sessions/{sid}/params", json={"complication_trigger": "alien"})
check(fails, "14 非法突发条件拒绝", not r.get_json()["ok"])
r = teacher.post(f"/api/sessions/{sid}/params", json={"scenario_type": "MOON"})
check(fails, "14 非法场景类型拒绝", not r.get_json()["ok"])

# 突发条件目录至少 4 种（合同 CMS-034/014）
check(fails, "14 突发条件>=4种", len(sm.COMPLICATION_TRIGGERS) >= 4)
check(fails, "14 含 storm/network/traffic/emergency",
      {"storm", "network_outage", "traffic", "emergency"} <= set(sm.COMPLICATION_TRIGGERS))

# 五个 AR 攻击点位为固定 10 点位常量，不随同时靶标上限(1-3)变化
check(fails, "14 AR 点位固定为 10 个(W1-5,P1-5)", len(sm.AR_SITE_IDS) == 10)
check(fails, "14 AR 点位含 W1..W5/P1..P5",
      set(sm.AR_SITE_IDS) == {f"W{i}" for i in range(1, 6)} | {f"P{i}" for i in range(1, 6)})
# 同时靶标上限可调（1-3），但不影响点位常量
teacher.post(f"/api/sessions/{sid}/params", json={"max_simultaneous_targets": 1})
check(fails, "14 靶标上限可降为1，AR点位仍10个",
      db.get_session(sid)["max_simultaneous_targets"] == 1 and len(sm.AR_SITE_IDS) == 10)

# 枚举完整性
check(fails, "14 频率三档", set(sm.FREQUENCY_LEVELS) == {"low", "medium", "high"})
check(fails, "14 强度三档", set(sm.STRENGTH_LEVELS) == {"low", "medium", "high"})
check(fails, "14 场景类型三选", set(sm.SCENARIO_TYPES) ==
      {"POWER_STATION_ATTACK", "WATER_ATTACK", "MIXED"})

print(f"\n[21] CMS-014 FAILURES: {len(fails)} {fails}")
sys.exit(1 if fails else 0)
